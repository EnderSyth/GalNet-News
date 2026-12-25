import json
import unittest
from unittest.mock import patch

import frontpage
import server
from newsroom import Newsroom
from test_incidents import signal, shortage
from test_newsroom import sample
from test_territory import change


class MapTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)

    def send(self, stamp, *events, session="a"):
        self.assertTrue(self.desk.observe(dict(sample(stamp, session=session), incidents=list(events))))
        return [a for a in self.desk.edition()["news"] if a["tag"] != "Briefing"]

    def test_owner_is_the_latest_reading(self):
        self.send(5, dict(signal(1, 5), sectorOwner="argon"), dict(signal(2, 5, sector="Void"), sectorOwner="unknown"))
        self.assertEqual(self.desk.owners, {"Reef": "argon"})
        self.send(8, dict(signal(3, 7), sectorOwner="boron"))
        # A late replay cannot undo a newer reading.
        self.desk._note_owner(self.desk.run, dict(signal(4, 6), sectorOwner="argon"))
        self.send(9, dict(signal(5, 9, sector="Void"), sectorOwner="ownerless"))
        self.assertEqual(self.desk.owners, {"Reef": "boron", "Void": "ownerless"})

    def test_owners_recover_from_recorded_events_on_upgrade(self):
        self.send(5, dict(signal(1, 5), sectorOwner="argon"))
        self.desk.db.execute("DELETE FROM sector_owners")
        self.assertEqual(self.desk._load_owners(), {"Reef": "argon"})

    def test_survey_is_silent_and_repeated_pages_do_not_write(self):
        self.send(5)
        page = {"Reef": "boron", "Quiet": "ownerless", "Home": "player", "Outer": "pioneers"}
        self.desk.observe(dict(sample(7), sectorOwners=page))
        self.assertEqual(self.desk.owners, page)
        writes = self.desk.db.total_changes
        self.desk.observe(dict(sample(9), sectorOwners=page))
        self.assertEqual(self.desk.db.total_changes, writes)
        self.desk.observe(dict(sample(11), sectorOwners={"Another": "xenon"}))
        self.assertEqual(self.desk._load_owners(), {**page, "Another": "xenon"})
        self.assertFalse(self.send(300))
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.assertEqual(self.desk.frame["incidentSeq"], 0)

    def test_survey_reloads_replace_previous_save_and_reject_invalid_entries(self):
        self.desk.observe(dict(sample(50), sectorOwners={"Old": "argon", "Home": "player"}))
        page = {"Home": "player", "Reef": "ownerless", "": "split", "Unknown System": "xenon",
                "Noise": [], "Broken": "bad id", "Void": "unknown", "Unknown Sector": "argon"}
        self.desk.observe(dict(sample(10, session="b"), sectorOwners=page))
        self.desk.observe(dict(sample(12, session="b"), sectorOwners=["broken"]))
        self.assertEqual(self.desk.owners, {"Home": "player", "Reef": "ownerless"})

    def test_real_transfer_after_survey_still_reports_once(self):
        self.desk.observe(dict(sample(5), sectorOwners={"Reef": "argon"}))
        transfer = change(1, 8, "argon", "boron")
        for t in (10, 12, 60):
            self.desk.observe(dict(sample(t), sectorOwners={"Reef": "boron"},
                                   controlEvents=True, incidents=[transfer]))
        self.assertEqual(self.desk.owners, {"Reef": "boron"})
        self.assertEqual(self.desk.frame["missedIncidents"], 0)
        reports = [a for a in self.desk.edition()["news"] if a["tag"] == "Territory"]
        self.assertEqual([a["facts"]["current"] for a in reports], ["boron"])

    def test_losses_are_counted_by_owner_and_headline_names_the_side(self):
        self.send(5, *[signal(i, 5, credits=2_000_000, owner="teladi") for i in range(1, 4)],
                  signal(4, 5, credits=1_000_000, owner="argon", other="teladi"))
        report, = self.send(360)
        self.assertEqual(report["facts"]["lossesByOwner"],
                         {"teladi": {"ships": 3, "stations": 0}, "argon": {"ships": 1, "stations": 0}})
        self.assertEqual(report["title"], "Xenon destroys 3 Teladi ships in Reef")

    def test_fight_saved_before_counts_existed_never_shows_partial_counts(self):
        self.send(5, signal(1, 5, credits=6_000_000))
        self.send(60)
        rows = self.desk.db.execute("SELECT rowid, state FROM engagements").fetchall()
        self.assertTrue(rows)
        for rowid, raw in rows:
            state = json.loads(raw)
            state.pop("fallen")
            self.desk.db.execute("UPDATE engagements SET state=? WHERE rowid=?", (json.dumps(state), rowid))
        self.send(62, signal(2, 62, credits=1_000_000, owner="boron"))
        report, = self.send(420)
        self.assertEqual(report["facts"]["ships"], 2)
        self.assertNotIn("lossesByOwner", report["facts"])

    def test_places_count_all_sectors_but_not_briefing_factions(self):
        pool = [dict(time=90, location="Reef", facts=dict(sectors=["Reef", "Void"])),
                dict(time=90, location="GalNet", facts=dict(sectors=dict(argon=3))), dict(time=1, location="Old")]
        self.assertEqual(frontpage.tally(pool, 3650, 1), {"Reef": 1, "Void": 1, "GalNet": 1})

    def test_snapshot_carries_map_data(self):
        self.send(5, dict(signal(1, 5, credits=9_000_000), sectorOwner="argon"))
        self.send(360)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            app.service_actions()
            frame = json.loads(app.body)
        self.assertEqual(frame["owners"], {"Reef": "argon"})
        self.assertEqual(frame["places"]["Reef"], 1)
        self.assertNotIn(frame["news"][0]["id"], [i["id"] for i in frame["wire"]])


if __name__ == "__main__":
    unittest.main()
