import struct
import unittest

import collection
from newsroom import Newsroom
from test_newsroom import sample


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db = self.desk.db
        self.published = self.seq = 0
        self.session = None

    def send(self, t, *messages, session="a", missed=0):
        if session != self.session:
            self.session, self.seq = session, 0
        self.seq += len(messages) + missed
        self.published += 1
        data = sample(t, session=session, published=self.published)
        data["collection"] = dict(available=True, through=self.seq)
        rows = [(t, m) if m is not None else None for m in messages]
        self.assertTrue(self.desk.observe(data, samples=rows))
        return self.desk.frame["collection"]

    def history(self, kind):
        return list(collection.history(self.db, self.desk.run, kind, 0, self.desk.frame["time"]))

    def test_wrapped_torn_foreign_and_future_slots(self):
        buf = bytearray(collection.STRIDE * collection.SLOTS)
        seq = collection.SLOTS+1
        for rev, t, n, tag in [(1, 1, seq, b"a"), (2, 3, seq, b"a"), (2, 1, 1, b"a"), (2, 1, seq, b"b")]:
            collection.HEADER.pack_into(buf, 0, rev, 5, t, n, tag)
            self.assertEqual(list(collection.read(buf, "a", seq-1, seq, 2)), [None])
        collection.HEADER.pack_into(buf, 0, 4, 8, 1, seq, b"a")
        buf[64:72] = b"census|1"
        rows = list(collection.read(buf, "a", 0, seq, 2))
        self.assertEqual(len(rows), collection.SLOTS)
        self.assertEqual(rows[-1], (1, "census|1"))
        struct.pack_into("<I", buf, 4, 99999)
        self.assertEqual(list(collection.read(buf, "a", seq-1, seq, 2)), [None])

    def test_partial_census_gap_and_new_session(self):
        self.send(50, "census|2", "sector|one|1|One", "fleet|argon|s|fight|10")
        self.assertFalse(self.history("fleet"))
        info = self.send(60, "sector|two|0|Two", missed=2)
        self.assertEqual(info["missed"], 2)
        self.assertFalse(self.history("fleet"))
        self.send(70, "census|1", "sector|one|2|One", "fleet|argon|s|fight|10")
        info = self.send(72, "fleet|teladi|xl|auxiliary|1")
        self.assertEqual(info["fleetShips"], 11)
        self.assertEqual(len(self.history("fleet")), 1)
        info = self.send(74, "census|1", "sector|two|0|Two")
        self.assertEqual(info["fleetShips"], 0)
        self.assertEqual(len(self.history("fleet")), 1)
        self.send(80, "census|1", "sector|one|1|One")
        self.send(25, "fleet|argon|s|fight|20", session="b")
        self.assertFalse(self.history("fleet"))

    def test_force_snapshots_never_carry_forward_stale_assignments(self):
        self.send(1, "attack|xenon|beachhead|2|1|1|1|1|Sol", "forces|end")
        self.assertFalse(self.history("forces"))
        self.send(5, "forces|begin", "attack|xenon|prepare_for_invasion|8|60.5|52|80|-1|Sector|North")
        self.send(9, "defend|argon|xenon|4|-1|65|Sector|North", "forces|end")
        data = self.history("forces")[0]["data"]
        self.assertEqual(data["attacks"][0]["sector"], "Sector|North")
        self.assertIsNone(data["attacks"][0]["minimum"])
        self.assertIsNone(data["defences"][0]["strength"])
        self.send(65, "forces|begin", None, "forces|end")
        self.assertEqual(len(self.history("forces")), 1)
        self.send(75, "forces|begin", "forces|end")
        self.assertEqual(self.history("forces")[0]["data"], {"attacks": [], "defences": []})

    def test_a_sweep_says_whether_it_counted_docked_ships(self):
        self.send(50, "census|1", "sector|one|1|One", "fleet|argon|s|fight|10")
        self.send(400, "census|1|docked", "sector|one|1|One", "fleet|argon|s|fight|30")
        new, old = self.history("fleet")
        self.assertEqual([new["data"]["one"].get("docked"), old["data"]["one"].get("docked")], [True, None])

    def test_priority_packets_are_atomic_and_independent_of_a_census(self):
        self.send(10, "census|2", "sector|sol|0|Sol", "priority|sol|2|Sol", "fleet|boron|s|fight|2")
        self.assertFalse(self.db.execute("SELECT 1 FROM invasion_survey").fetchone())
        info = self.send(11, "fleet|argon|m|trade|3")
        self.assertEqual(info["localTime"], 10)
        self.assertFalse(self.history("fleet"))
        info = self.send(12, "sector|reef|0|Reef", "priority|reef|0|Reef")
        self.assertEqual(info["invalid"], 1, "empty galaxy must still fail the normal census check")
        self.assertEqual(self.db.execute("SELECT count(*) FROM invasion_survey").fetchone()[0], 2)
        self.send(13, "priority|sol|1|Sol", None, "fleet|teladi|s|fight|8")
        self.assertEqual(self.db.execute("SELECT count(*) FROM invasion_survey").fetchone()[0], 2)

    def test_normal_sector_can_publish_before_the_whole_census(self):
        frame = sample(30, session="a", published=1)
        frame["plans"] = [dict(faction="boron", sector="Reef", phase="beachhead")]
        frame["collection"] = dict(available=True, through=3)
        packets = ["census|2", "sector|reef|1|Reef", "fleet|boron|m|fight|7"]
        self.desk.observe(frame, samples=[(30, m) for m in packets])
        self.assertFalse(self.history("fleet"))
        self.assertEqual(self.db.execute("SELECT sector FROM invasion_survey").fetchone()[0], "Reef")

    def test_paused_clock_writes_nothing_and_a_missing_header_keeps_the_cursor(self):
        self.send(5, "launch|A|argon|argon|s|1|ship|Sol")
        self.send(15)
        writes = self.db.total_changes
        self.send(15)
        self.assertEqual(self.db.total_changes, writes)
        self.assertTrue(self.desk.observe(sample(24, published=40)))
        self.published = 40
        info = self.send(65, "launch|B|argon|argon|s|1|ship|Sol")
        self.assertEqual((info["through"], info["launches"], info["missed"]), (2, 2, 0))
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def test_all_sizes_without_routine_news_and_no_future_launch_on_reload(self):
        hull = "launch|ABC-{}|argon|teladi|{}|2.5e5|ship_macro|Sol"
        self.send(10, *(hull.format(i, s) for i, s in enumerate(collection.SIZES)))
        self.send(15, hull.format(0, "s"))
        self.assertEqual(len(self.history("ship_launch")), 4)
        self.assertEqual(len(self.desk.edition()["news"]), 1)
        self.desk.remember_save(self.desk.run, "fork", 15)
        self.send(16, hull.format(4, "xl"))
        self.send(17, session="b")
        self.assertFalse(self.history("ship_launch"))
        self.desk.restore_save(self.desk.run, "fork", 15)
        self.send(25, hull.format(5, "m"), session="b")
        self.desk.remember_save(self.desk.run, "fork2", 25)
        self.send(30, session="c")
        self.desk.restore_save(self.desk.run, "fork2", 25)
        self.assertEqual({r["code"] for r in self.history("ship_launch")}, {"ABC-0","ABC-1","ABC-2","ABC-3","ABC-5"})

    def test_invalid_data_and_retention(self):
        info = self.send(5, "census|1", "sector|id|1|Sol", "fleet|argon|s|trade|nan",
                         "launch|A|paranid|argon|xl|1|ship_macro|Sol")
        self.assertEqual(info["invalid"], 1)
        self.assertFalse(self.history("fleet"))
        self.send(6, "census|1", "sector|id|0|Sol")
        self.send(8 * 86400, "census|1", "sector|id|0|Sol", "launch|B|argon|argon|s|2|ship_macro|Sol")
        collection.prune(self.db, self.desk.run)
        for kind in ("ship_launch", "fleet"):
            self.assertEqual(len(self.history(kind)), 1)

    def test_silent_collectors_are_missing_evidence(self):
        info = self.send(20, "census|2", "sector|one|0|One", "sector|two|0|Two")
        self.assertEqual(info["invalid"], 1)
        self.assertFalse(self.history("fleet"))
