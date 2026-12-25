import unittest
import frontpage
from newsroom import Newsroom
from test_incidents import signal
from test_newsroom import sample
from test_territory import change


class EditionTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)

    def send(self, t, *events, session="a"):
        self.desk.observe(dict(sample(t, session=session), watching=True, incidents=list(events)))
        return [s for s in self.desk.edition()["news"] if s["tag"] != "Briefing"]

    def test_ownership_next_minute_and_consequence_first(self):
        self.send(10, change(1, 10, "argon", "boron"))
        item, = self.send(60)
        self.assertEqual(item["tag"], "Territory")
        local = dict(id=22, tag="Shortage", facts={"credits": 999_000_000}, title="Stock",
                     importance="Major", time=60, location="Sol", channels=[])
        loss = dict(local, id=23, tag="Losses", title="Heron", importance="Notable",
                    facts={"credits": 9_232_517})
        self.assertEqual(frontpage.select([local, loss, item], 60, 2, "front", ""), [item, loss])

    def test_save_includes_partial_minute_and_excludes_branch_after_save(self):
        self.send(5, signal(1, 5, credits=4_000_000))
        self.send(60)
        self.send(75, signal(2, 75, credits=2_000_000))
        self.send(80, signal(3, 80, credits=3_000_000))
        self.send(120)
        self.desk.remember_save(self.desk.run, "point", 75)
        self.send(76, signal(1, 76, credits=1_000_000, code="NEXT"), session="b")
        self.desk.restore_save(self.desk.run, "point", 75)
        self.desk.restore_save(self.desk.run, "point", 75)
        item, = self.send(420, session="b")
        self.assertEqual(item["facts"]["credits"], 7_000_000)
        self.assertEqual(item["facts"]["ships"], 3)
        self.assertEqual(item["facts"]["attacker"], "xenon")

    def test_reload_in_lull_keeps_first_wave_and_drops_abandoned_future(self):
        self.send(10, signal(1, 10, credits=6_000_000))
        first, = self.send(360)
        self.desk.remember_save(self.desk.run, "quiet", 360)
        self.send(370, signal(2, 370, credits=7_000_000))
        abandoned, = self.send(420)
        self.assertEqual(abandoned["facts"]["credits"], 13_000_000)
        self.send(365, session="b")
        self.desk.restore_save(self.desk.run, "quiet", 360)
        self.send(380, signal(1, 380, credits=1_000_000, code="NEW"), session="b")
        updated, = self.send(420, session="b")
        self.assertNotEqual(updated["id"], first["id"])
        self.assertEqual(updated["facts"]["topic"], first["facts"]["topic"])
        self.assertEqual(updated["facts"]["credits"], 7_000_000)
        self.assertEqual(updated["facts"]["waves"], 2)

    def test_report_revised_after_the_save_returns_as_it_was(self):
        """A long battle kept its report only until the first reload, because the row had moved on."""
        self.send(10, signal(1, 10, credits=24_000_000))
        saved, = self.send(60)
        self.desk.remember_save(self.desk.run, "mid", 65)
        self.send(70, signal(2, 70, credits=32_000_000))
        later, = self.send(120)
        self.assertEqual((later["id"], later["facts"]["ships"]), (saved["id"], 2))
        for session in "bc":
            self.send(66, session=session)
            self.desk.restore_save(self.desk.run, "mid", 65)
            back, = self.send(67, session=session)
            self.assertEqual(dict(back, id=0), dict(saved, id=0))
        # Both reloads share one copy, and the abandoned report is untouched.
        rows = [r[0] for r in self.desk.db.execute("""SELECT json_extract(original,'$.facts.ships') FROM articles
                                                    WHERE json_extract(original,'$.tag')='Losses'""")]
        self.assertEqual(sorted(rows), [1, 2])
        self.desk.restore_save(self.desk.run, "mid", 65)
        self.assertEqual(self.send(68, session="c"), [back])
        self.send(80, signal(1, 80, credits=33_000_000, code="NEW"), session="c")
        new, = self.send(120, session="c")
        self.assertEqual((new["facts"]["topic"], new["facts"]["ships"]), (saved["facts"]["topic"], 2))
        self.assertEqual(new["facts"]["credits"], 57_000_000)

    def test_save_noticed_after_the_next_revision_keeps_the_earlier_text(self):
        self.send(10, signal(1, 10, credits=24_000_000))
        saved, = self.send(60)
        self.send(70, signal(2, 70, credits=32_000_000))
        self.send(120)
        self.desk.remember_save(self.desk.run, "late", 65)
        self.send(66, session="b")
        self.desk.restore_save(self.desk.run, "late", 65)
        back, = self.send(67, session="b")
        self.assertEqual(dict(back, id=0), dict(saved, id=0))

    def test_older_save_without_texts_rebuilds_the_missing_battle_report(self):
        self.send(10, signal(1, 10, credits=24_000_000), signal(2, 12, credits=100_000, sector="Quiet Corner"))
        saved, = self.send(60)
        self.desk.remember_save(self.desk.run, "old", 65)
        self.send(70, signal(3, 70, credits=32_000_000))
        self.send(120)
        self.desk.db.execute("DELETE FROM saved_reports")
        self.send(66, session="b")
        self.desk.restore_save(self.desk.run, "old", 65)
        back, = self.send(67, session="b")
        self.assertEqual((back["location"], back["time"]), ("Reef", 60))
        self.assertEqual({k: back["facts"][k] for k in ("topic", "ships", "credits")},
                         {k: saved["facts"][k] for k in ("topic", "ships", "credits")})
        # The fight goes on in the same report.
        self.send(80, signal(1, 80, credits=33_000_000, code="NEW"), session="b")
        new, = self.send(120, session="b")
        self.assertEqual((new["id"], new["facts"]["ships"]), (back["id"], 2))

    def test_escalation_updates_same_id(self):
        self.send(3, signal(1, 3, credits=32_000_000))
        article, = self.send(60)
        self.assertTrue(article["facts"]["flash"])
        self.send(70, signal(2, 70, credits=900_000))
        self.assertEqual(self.send(120), [article])
        self.send(130, signal(3, 130, asset="station", credits=11_000_000))
        updated, = self.send(180)
        self.assertEqual(updated["id"], article["id"])
        self.assertEqual(updated["facts"]["stations"], 1)
        final, = self.send(480)
        self.assertEqual(final["id"], article["id"])
        self.assertFalse(final["facts"]["ongoing"])

    def test_class_and_station_override_low_value_and_no_killer_guess(self):
        events = [dict(signal(1, 10, credits=150_000), shipClass="ship_xl", sectorOwner="argon"),
                  signal(2, 10, asset="station", sector="Frontier", other="unknown"),
                  signal(3, 10, asset="station", sector="Open Market", owner="split"),
                  signal(4, 10, sector="Open Market", owner="boron", other="argon")]
        self.send(10, *events)
        page = {i["location"]: i for i in self.send(60)}
        self.assertEqual(page["Reef"]["facts"]["capitals"], 1)
        self.assertEqual(page["Reef"]["importance"], "Major")
        self.assertIn("capital ship", page["Reef"]["title"])
        self.assertEqual(page["Reef"]["facts"]["sectorOwner"], "argon")
        self.assertIsNone(page["Frontier"]["facts"]["attacker"])
        self.assertIn("Xenon destroys Zyarth station", page["Open Market"]["title"])
        self.assertNotIn("destroys 2", page["Open Market"]["title"])

    def test_early_report_forks_on_reload_without_rewriting_parent(self):
        self.send(10, signal(1,10,credits=23_000_000))
        parent, = self.send(60)
        self.desk.remember_save(self.desk.run,"point",60)
        self.send(62,session="b")
        self.desk.restore_save(self.desk.run,"point",60)
        self.send(64,signal(1,64,credits=1_000_000,code="NEW"),session="b")
        final, = self.send(420, session="b")
        self.assertNotEqual(parent["id"],final["id"])
        self.assertEqual(final["facts"]["credits"],24_000_000)
        # A companion restart identifies the same file again after the battle closes.
        self.desk.restore_save(self.desk.run, "point", 60)
        self.assertEqual(self.send(421, session="b"), [final])
        self.send(62,session="c")
        self.desk.restore_save(self.desk.run,"point",60)
        self.assertEqual(self.desk.edition()["news"][1],parent)
