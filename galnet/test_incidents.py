import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from newsroom import Newsroom
from test_newsroom import sample
import rewrite


def signal(n, stamp, kind="loss", credits=0, code=None, sector="Reef", asset="ship", owner="argon", other="xenon"):
    return dict(seq=n, time=stamp, kind=kind, credits=credits, code=code or f"AAA-{n:03d}",
                asset=asset, owner=owner, other=other, sector=sector, name="Test vessel")


def shortage(n, stamp, code, ware="hullparts", sector="Reef", credits=600_000):
    event = signal(n, stamp, "shortage", credits=credits, code=code, asset="station", other=ware, sector=sector)
    return dict(event, name="Hull Parts" if ware == "hullparts" else "Energy Cells")


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)

    def send(self, t, *events):
        self.assertTrue(self.desk.observe(dict(sample(t), incidents=list(events))))
        return [a for a in self.desk.edition()["news"] if a["tag"] != "Briefing"]

    def test_below_ship_threshold_value_still_matters(self):
        low = [signal(i, 10, credits=50_000) for i in range(1, 20)]
        self.assertEqual(self.send(10, *low), [])
        self.assertFalse(self.send(12, signal(21, 12, credits=5_000_000, sector="Frontier Edge")))
        self.assertFalse(self.send(60))
        stories = self.send(360)
        self.assertEqual(len(stories), 1)
        self.assertEqual(stories[0]["facts"]["credits"], 5_000_000)
        self.assertEqual(stories[0]["facts"]["ships"], 1)
        self.assertEqual(stories[0]["location"], "Frontier Edge")
        self.assertIn("5 million Cr", stories[0]["body"])
        self.assertIn("Argon ship", stories[0]["title"])

    def test_cumulative_updates_and_no_double_counting(self):
        a = signal(1, 5, credits=2_000_000)
        b = signal(2, 59, credits=3_500_000, owner="boron")
        self.assertEqual(self.send(5, a), [])
        self.assertFalse(self.send(60, a, b))
        self.send(65, b, dict(b, seq=3), signal(4, 65, credits=400_000))
        self.assertFalse(self.send(360))
        report, = self.send(420)
        self.assertEqual(report["facts"]["credits"], 5_900_000)
        self.assertEqual(report["facts"]["byOwner"], {"argon": 2_400_000, "boron": 3_500_000})
        self.assertEqual(report["facts"]["ships"], 3)
        self.send(450, signal(5, 450, credits=2_000_000))
        self.send(455, signal(6, 455, credits=4_000_000))
        later, = self.send(780)
        self.assertEqual(later["id"], report["id"])
        self.assertEqual(later["facts"]["credits"], 11_900_000)
        self.assertEqual(later["facts"]["ships"], 5)
        self.assertEqual(later["facts"]["waveShips"], 2)
        self.assertEqual(later["facts"]["waveCredits"], 6_000_000)
        self.assertFalse(later["facts"]["ongoing"])

    def test_unpriced_fleet_alert_and_no_per_kill_spam(self):
        self.send(5, *(signal(i, 5) for i in range(1, 20)))
        self.assertFalse(self.send(60))
        self.send(70, signal(20, 70))
        story, = self.send(120)
        self.assertEqual(story["importance"], "Major")
        self.assertEqual(story["facts"]["ships"], 20)
        self.assertTrue(story["facts"]["flash"])
        self.send(130, signal(21, 130))
        self.assertEqual(self.send(180), [story])
        final, = self.send(480)
        self.assertEqual(final["id"], story["id"])
        self.assertEqual(final["facts"]["ships"], 21)

    def test_player_alert_counts_confirmed_unique_enemy_losses_only(self):
        self.send(5, *(signal(i, 5, other="player", owner="khaak") for i in range(1, 5)),
                  signal(5, 5, "hit", other="player"), signal(6, 5, other="player", code="AAA-001"),
                  signal(7, 5, owner="player", other="player"), signal(8, 5, other="player", owner="unknown"))
        self.assertFalse(self.send(60))
        self.send(62, signal(9, 62, other="player", owner="khaak"))
        story, = self.send(120)
        self.assertEqual(story["facts"]["playerKills"], 5)
        self.assertEqual(story["facts"]["killsByFaction"], {"player": 5})
        self.assertIn("An independent operator destroyed five", story["body"])
        self.assertEqual(story["importance"], "Major")

    def test_organization_is_third_person_and_scoped_to_the_loaded_game(self):
        for session, name, subject in (("a", "  Orion   Logistics ", "Orion Logistics"),
                                       ("b", "   ", "An independent operator"),
                                       ("c", None, "An independent operator")):
            events = [signal(i, 10, owner="khaak", other="player") for i in range(1, 6)]
            frame = dict(sample(10, session=session), incidents=events)
            if name is not None:
                frame["playerOrganization"] = name
            self.desk.observe(frame)
            self.desk.observe(dict(frame, time=60, published=1060))
            story, = [a for a in self.desk.edition()["news"] if a["tag"] == "Losses"]
            actor = subject + " forces" if session == "a" else subject
            self.assertIn(actor + " destroyed five", story["body"])
            self.assertEqual(story["body"].count("five"), 1)
            self.assertNotRegex(story["title"] + story["body"], r"(?i)\b(you|your|player)\b|Private ship name")
            self.assertNotIn("player", story["channels"])
            if session == "a":
                self.assertIn("Orion Logistics destroys", story["title"])
                self.assertEqual(story["facts"]["playerOrganization"], subject)
                packet = dict(current=story, earlier=[])
                for bad in ("Your forces destroyed five ships.", "Player destroyed five ships.", "An unnamed fleet won."):
                    with self.assertRaises(ValueError):
                        rewrite.checked(dict(title="Fighting in Reef", body=bad), packet)
                rewrite.checked(dict(title=story["title"], body=story["body"]), packet)

    def test_legacy_report_keeps_original_and_uses_third_person_in_feed(self):
        self.send(10)
        article = dict(tag="Losses", channels=[], time=10, location="Reef",
                       title="Your forces destroy 5 ships", body="Your forces destroyed five ships.",
                       facts=dict(factions=["player", "khaak"]))
        self.desk._store(self.desk.run, article, 10)
        item, = self.send(11)
        self.assertEqual(item["title"], "Independent operator destroys 5 ships")
        self.assertEqual(item["body"], "An independent operator destroyed five ships.")
        raw, = self.desk.db.execute("SELECT original FROM articles WHERE id=?", (item["id"],)).fetchone()
        self.assertEqual(json.loads(raw)["body"], article["body"])

    def test_reopening_same_minute_preserves_original_schedule(self):
        self.send(10, signal(1, 10, credits=6_000_000))
        self.send(337, signal(2, 337, "hit", owner="xenon", other="argon"))
        story, = self.send(360)
        self.assertTrue(story["facts"]["ongoing"])
        self.assertEqual(story["facts"]["lull"], 327)
        for n, t in enumerate(range(530, 1810, 200), 3):
            self.send(t, signal(n, t, credits=100_000))
        self.send(1810, signal(10, 1810, credits=1_000_000))
        update, = self.send(1860)
        self.assertEqual(update["id"], story["id"])
        self.assertEqual(update["facts"]["periodEnd"], 1810)
        self.assertEqual(update["facts"]["periodCredits"], 6_700_000)
        self.assertEqual(update["facts"]["waves"], 2)
        self.assertNotIn("·", update["title"])
        self.assertTrue(any("lull of five minutes" in n for n in update["notes"]))
        self.assertNotIn("lull", update["body"])
        final, = self.send(2160)
        self.assertEqual(final["facts"]["credits"], 7_700_000)

    def test_expired_or_unknown_pairs_stay_separate(self):
        self.send(5, signal(1, 5, credits=6_000_000), signal(2, 5, other="unknown", sector="Sol", credits=6_000_000))
        self.send(360)
        self.send(365, signal(3, 365, sector="Sol", other="unknown", credits=7_000_000))
        self.send(2106, signal(4, 2106, credits=7_000_000))
        articles = self.send(2460)
        self.assertEqual(len(articles), 4)
        self.assertTrue(all(a["facts"]["waves"] == 1 for a in articles))

    def test_upgrade_joins_only_unpublished_wave_with_complete_evidence(self):
        for pruned in (False, True):
            with self.subTest(pruned=pruned), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "desk.db"
                desk = Newsroom(path)
                with closing(desk.db):
                    desk.observe(dict(sample(5), incidents=[signal(1, 5, credits=6_000_000)]))
                    desk.observe(sample(360))
                    original = desk.edition()["news"][0]
                    with desk.db:
                        desk.db.execute("DELETE FROM recent_fights")
                    desk.observe(dict(sample(390), incidents=[signal(2, 390, credits=2_000_000)]))
                    desk.observe(sample(420))
                    with desk.db:
                        desk.db.execute("UPDATE engagements SET state=json_remove(state, '$.waves')")
                        if pruned:
                            desk.db.execute("DELETE FROM events WHERE game_time=5")
                for _ in range(2):
                    desk = Newsroom(path)
                    with closing(desk.db):
                        item, = [a for a in desk.edition()["news"] if a["tag"] == "Losses"]
                        self.assertEqual(item["id"], original["id"])
                        self.assertEqual(item["facts"]["ships"], 1 if pruned else 2)
                        state = json.loads(desk.db.execute("SELECT state FROM engagements").fetchone()[0])
                        self.assertEqual(state["ships"], 1 if pruned else 2)

    def test_station_and_unknown_price(self):
        self.send(2, signal(1, 2, asset="station"), signal(2, 2, asset="station", sector="Other"),
                  signal(3, 2, credits=300_000, sector="Other"))
        items = {a["location"]: a for a in self.send(360)}
        report = items["Reef"]
        self.assertIn("Xenon destroys Argon station", report["title"])
        self.assertTrue(any("No valuation" in n for n in report["notes"]))
        self.assertNotIn("0 Cr", report["title"])
        self.assertEqual(report["facts"]["unpriced"], 1)
        updated = items["Other"]
        self.assertIn("at least 300,000 Cr", updated["body"])
        self.assertEqual(updated["body"].count("station"), 1)

    def test_replay_crosses_quiet_cutoff(self):
        self.send(5, signal(1, 5, credits=6_000_000))
        self.send(308, signal(2, 305, credits=8_000_000, owner="boron"))
        new, old = self.send(660)
        self.assertEqual(old["facts"]["credits"], 6_000_000)
        self.assertEqual(new["facts"]["credits"], 8_000_000)

    def test_nonzero_reading_must_be_recent_and_match_the_owner(self):
        self.desk.loss_credits = 500_000
        self.send(1, signal(1, 1, "hit", 9_000_000))
        self.send(300, signal(2, 300, "hit", 800_000), signal(3, 300, "hit", 2_000_000))
        self.assertFalse(self.send(303, signal(4, 303, code="AAA-001"),
                                   signal(5, 303, code="AAA-002", owner="boron")))
        self.send(305, signal(6, 304, "hit", code="AAA-003"), signal(7, 305, code="AAA-003"))
        updated, = self.send(660)
        self.assertEqual(updated["facts"]["credits"], 2_000_000)
        self.assertEqual(updated["facts"]["unpriced"], 2)
        self.assertIn("estimated to be at least 2 million Cr", updated["body"])

    def test_hit_valuation_and_session_isolation(self):
        self.send(5, signal(1, 5, "hit", 11_000_000))
        self.send(10, signal(2, 10, code="AAA-001"))
        report, = self.send(360)
        self.assertEqual(report["facts"]["credits"], 11_000_000)
        self.desk.observe(dict(sample(12, session="different"), incidents=[signal(1, 12)]))
        self.assertEqual([a["tag"] for a in self.desk.edition()["news"]], ["Briefing"])

    def test_a_dismantled_station_counts_at_its_highest_value_in_the_attack(self):
        def siege(n, t, credits, kind="hit"):
            return signal(n, t, kind, credits, code="STA-001", asset="station")
        self.send(10, siege(1, 10, 90_000_000))  # An earlier attack, before the owner took modules down.
        for n, (t, credits) in enumerate(((600, 15_000_000), (850, 27_000_000), (1100, 4_000_000), (1350, 114_261)), 2):
            self.send(t, siege(n, t, credits))
        self.send(1360, siege(6, 1360, 114_261, "loss"))
        report, = [a for a in self.send(1740) if a["tag"] == "Losses"]
        self.assertEqual(report["facts"]["credits"], 27_000_000)
        self.assertIn("27 million Cr", report["body"])
        self.assertEqual(self.desk.db.execute("SELECT credits FROM war_log").fetchone()[0], 27_000_000)

    def test_battle_requires_distinct_targets_and_expires(self):
        self.assertFalse(self.send(10, *[signal(i, 10, "hit", code="AAA-000") for i in range(1, 12)]))
        self.assertFalse(self.send(150, *[signal(i, 150, "hit") for i in range(12, 16)]))
        self.send(151, signal(16, 151, "hit"))
        self.assertFalse(self.send(180))
        self.send(185, signal(17, 185, "hit"))
        battle, = self.send(540)
        self.assertEqual(battle["tag"], "Battle")
        self.assertEqual(battle["facts"]["peakTargets"], 6)
        self.assertNotIn("destroyed", battle["body"])
        self.assertEqual(len(self.send(720)), 1)

    def test_shortage_same_ware_and_sector_or_sustained(self):
        self.assertFalse(self.send(10, shortage(1, 10, "S1"), shortage(2, 10, "S1"),
                                   shortage(3, 10, "S2", "energycells"), shortage(4, 10, "S3", "energycells", "Void")))
        self.send(15, shortage(5, 15, "S2"))
        report, = self.send(60)
        self.assertEqual(report["facts"]["stations"], 2)
        self.assertEqual(report["tag"], "Shortage")
        self.assertIn("Hull Parts", report["title"])
        self.assertEqual(len(self.send(100, shortage(6, 100, "S1"))), 1)
        self.send(110, shortage(7, 110, "S3", "energycells", "Void", 1_300_000))
        persistent = self.send(120)
        self.assertEqual(persistent[0]["facts"]["stations"], 1)
        self.assertEqual(persistent[0]["location"], "Void")

    def test_replay_after_restart_and_missing_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            frame = dict(sample(20), incidents=[signal(4, 20, credits=6_000_000)])
            for _ in range(2):
                desk = Newsroom(path)
                try:
                    desk.observe(frame)
                    self.assertEqual(desk.edition()["missedIncidents"], 3)
                    self.assertEqual(desk.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
                finally:
                    desk.db.close()
                frame["published"] += 1
            desk = Newsroom(path)
            try:
                desk.observe(sample(360))
                self.assertEqual(desk.edition()["news"][0]["facts"]["credits"], 6_000_000)
            finally:
                desk.db.close()

    def test_reject_invalid_and_stale_inputs(self):
        self.assertFalse(self.send(100, None, {}, signal(1, 100, credits=-1), signal(2, 100, kind="fake"),
                                   signal(3, 10, credits=20_000_000), signal(4, 101, credits=20_000_000)))
        self.assertEqual(self.desk.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    def test_interim_and_final_share_one_article(self):
        # Contacts at exactly 1800 and 3600 belong to the following half hour.
        for n, t in enumerate(range(0, 1800, 200), 1):
            self.assertFalse(self.send(t, signal(n, t, credits=1_000_000)))
        first, = self.send(1800, signal(10, 1800, credits=2_000_000))
        self.assertTrue(first["facts"]["ongoing"])
        self.assertEqual(first["facts"]["periodCredits"], 9_000_000)
        for n, t in enumerate(range(2000, 3600, 200), 11):
            self.assertEqual(self.send(t, signal(n, t, credits=2_000_000)), [first])
        second, = self.send(3600, signal(19, 3600, credits=500_000))
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["facts"]["periodCredits"], 18_000_000)
        self.assertEqual(second["facts"]["credits"], 27_000_000)
        final, = self.send(3900)
        self.assertEqual(final["id"], first["id"])
        self.assertFalse(final["facts"]["ongoing"])
        self.assertEqual(final["facts"]["credits"], 27_500_000)
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM engagements").fetchone()[0], 0)

    def test_active_battle_survives_restart_and_raw_history_pruning(self):
        with tempfile.TemporaryDirectory() as tmp, patch("newsroom.EVENT_LIMIT", 3):
            path = Path(tmp) / "desk.db"
            for i, t in enumerate(range(0, 1800, 200), 1):
                desk = Newsroom(path)
                with closing(desk.db):
                    desk.observe(dict(sample(t), incidents=[signal(i, t, credits=2_000_000)]))
                    desk.observe(sample(t + 60))
                    self.assertEqual(len(desk.edition()["news"]), 1)
            desk = Newsroom(path)
            with closing(desk.db):
                self.assertEqual(desk.db.execute("SELECT count(*) FROM events").fetchone()[0], 3)
                desk.observe(sample(1800))
                report = desk.edition()["news"][0]
                self.assertEqual(report["facts"]["periodCredits"], 18_000_000)
                self.assertEqual(report["facts"]["ships"], 9)
                desk.observe(sample(1801, session="b"))
                self.assertEqual(desk.db.execute("SELECT count(*) FROM engagements").fetchone()[0], 0)

    def test_unlocated_roundup_never_displaces_a_named_battle(self):
        self.send(1, signal(1, 1, credits=200_000_000, sector="Unknown Sector"),
                  signal(2, 1, credits=6_000_000, sector="Bright Promise"))
        stories = self.send(360)
        self.assertEqual({s["location"] for s in stories}, {"Unknown Sector", "Bright Promise"})

    def test_no_separate_battle_post_for_a_qualifying_loss(self):
        self.send(15, *[signal(i, 15, "hit", credits=5_000_000) for i in range(1, 8)])
        self.send(45, signal(8, 45, code="AAA-002"))
        self.assertFalse(self.send(300))
        final, = self.send(360)
        self.assertEqual(final["facts"]["peakTargets"], 7)
        self.assertEqual(final["facts"]["targetCredits"], 35_000_000)
        self.assertEqual(final["facts"]["credits"], 5_000_000)
        self.assertEqual(final["tag"], "Losses")

    def test_ai_cannot_overwrite_a_newer_tally(self):
        self.send(0)
        self.desk.model = "test"
        for n, t in enumerate(range(1, 1800, 200), 1):
            self.send(t, signal(n, t, credits=1_000_000))
        self.send(1860)
        def generator(model, packet):
            self.send(1870, signal(10, 1870, credits=500_000))
            self.send(2220)
            return dict(title="Losses", body="Estimated 9,000,000 Cr")
        self.assertTrue(rewrite.rewrite_one(self.desk.db, "test", generator))
        newest = self.desk.edition()["news"][0]
        self.assertEqual(newest["status"], "pending")
        self.assertIn("9.5 million Cr", newest["body"])
