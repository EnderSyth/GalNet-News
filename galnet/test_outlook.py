"""Only attack orders that lead somewhere are news. The rest stay in the invasion record."""
import json
import unittest

import test_invasions
import threats
from test_invasions import ATTACK, END, PREP, RETREAT, plan
from test_territory import change


class OutlookTests(unittest.TestCase):
    setUp, frame, forces, fleet, lose, report, news = (
        getattr(test_invasions.InvasionTests, name) for name in ("setUp", "frame", "forces", "fleet", "lose", "report", "news"))

    def begin(self, owner="split", **extra):
        self.frame(60, sectorOwners={"Reef": owner}, **extra)

    def attempt(self, start, faction="argon", counts=None, end=(RETREAT, "expired"), **extra):
        self.frame(start, plan(ATTACK, "ready", faction), **extra)
        self.fleet(start + 200, Reef=counts or {f"{faction}/s/fight": 17})
        self.frame(start + 600, plan(*end, faction), **extra)
        self.frame(start + 630, **extra)

    def test_a_fleet_that_only_comes_and_goes_is_not_news_but_stays_on_record(self):
        self.begin("ownerless")
        for i in range(4):
            self.attempt(100 + 1800 * i, "boron")
        self.assertFalse(self.news())
        self.assertEqual([a["outcome"] for a in self.report()["attacks"]], ["withdrew"] * 4)
        self.assertEqual(self.db.execute("SELECT count(*) FROM articles WHERE json_extract(original,'$.tag')='Intel'").fetchone()[0], 4)

    def test_a_fight_makes_the_attempt_news(self):
        self.begin()
        for i in range(5):
            if i == 4:
                self.assertFalse(self.news(), "four ships are stragglers")
            self.lose(150 + i, "argon" if i % 2 else "split", "split" if i % 2 else "argon")
            if i == 3:
                self.frame(100, plan(ATTACK, "ready"))
                self.frame(160, plan(ATTACK))
        self.desk.news_revision += 1
        story, = self.news()
        self.assertEqual(story["facts"]["phase"], ATTACK)

    def test_two_real_fleets_are_news_before_the_first_loss(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready"))
        self.assertFalse(self.news())
        self.assertTrue(self.desk._outlook.waiting, "the next survey can change the verdict")
        self.fleet(200, Reef={"argon/s/fight": 40, "argon/l/fight": 8, "split/m/fight": 31})
        self.frame(210, plan(ATTACK))
        story, = self.news()
        self.assertEqual(story["title"], "Argon sends 48 warships against Zyarth fleet in Reef")
        self.assertIn("At 00:02 a survey counted 48 Argon warships there, against 31 from the Zyarth Patriarchy.", story["body"])
        self.assertEqual(story["importance"], "Major")

    def test_the_fleets_count_even_if_the_attackers_grow_after_the_defenders_are_gone(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready"))
        self.fleet(200, Reef={"argon/s/fight": 16, "split/s/fight": 11})
        self.fleet(500, Reef={"argon/s/fight": 21, "split/s/fight": 1})
        self.frame(530, plan(ATTACK))
        story, = self.news()
        self.assertEqual(story["title"], "Argon sends 16 warships against Zyarth fleet in Reef")
        self.assertIn("16 Argon warships there, against 11 from the Zyarth Patriarchy.", story["body"])

    def test_a_long_expedition_is_judged_by_its_latest_survey(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready", expedition=True))
        self.assertFalse(self.news())
        self.fleet(1100, Reef={"argon/s/fight": 29, "split/s/fight": 21})
        self.frame(1140, plan(ATTACK, expedition=True))
        story, = self.news()
        self.assertEqual(story["title"], "Argon sends 29 warships against Zyarth fleet in Reef")

    def test_a_new_survey_updates_an_attack_that_already_shows(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready"))
        self.fleet(140, Reef={"argon/s/fight": 16, "split/s/fight": 11})
        self.frame(150, plan(ATTACK))
        self.assertIn("16 warships", self.news()[0]["title"])
        self.assertTrue(self.desk._outlook.waiting)
        self.fleet(205, Reef={"argon/s/fight": 43, "split/s/fight": 13})
        self.frame(215, plan(ATTACK))
        self.assertIn("43 warships", self.news()[0]["title"])

    def test_the_page_is_rebuilt_when_the_player_reaches_or_leaves_such_an_attack(self):
        self.begin(assets={"Reef": [1, 0]})
        self.frame(100, plan(ATTACK, "ready"), assets={"Reef": [1, 0]})
        self.assertEqual(len(self.news()), 1)
        before = self.desk.news_revision
        self.frame(105, plan(ATTACK), assets={"Reef": [2, 0]})
        self.assertEqual(self.desk.news_revision, before, "still there")
        self.frame(110, plan(ATTACK), assets={})
        self.assertGreater(self.desk.news_revision, before)
        self.assertFalse(self.news())
        before = self.desk.news_revision
        self.frame(115, plan(ATTACK), assets={"Reef": [1, 0]})
        self.assertGreater(self.desk.news_revision, before)

    def test_an_attack_on_the_player_counts_even_if_the_owner_becomes_known_later(self):
        self.frame(60)
        self.frame(100, plan(ATTACK, "ready"))
        self.assertFalse(self.news())
        self.frame(160, plan(ATTACK), sectorOwners={"Reef": "player"})
        story, = self.news()
        self.assertEqual(story["facts"]["victim"], "player")
        self.frame(700, plan(RETREAT, "expired"))
        self.assertTrue(self.news())

    def test_a_sector_the_player_loses_during_the_attack_still_counts(self):
        self.begin("player")
        self.frame(100, plan(ATTACK, "ready"))
        self.frame(200, plan(ATTACK), incidents=[change(1, 190, "player", "split")])
        self.frame(700, plan(RETREAT, "expired"))
        story, = self.news("Contest")
        self.assertIn(RETREAT, [d["facts"].get("phase") for d in story["dispatches"]])

    def test_warships_without_an_order_to_defend_are_still_counted(self):
        self.begin("ownerless")
        self.frame(100, plan(ATTACK, "ready"))
        for i in range(5):
            self.lose(113 + i, "argon", "xenon")
        self.fleet(180, Reef={"argon/s/fight": 16, "xenon/s/fight": 57})
        self.frame(200, plan(ATTACK))
        body = self.news()[0]["body"]
        self.assertIn("16 Argon warships there, and 57 from the Xenon.", body)
        self.assertNotIn("no fleet to oppose", body)

    def test_losses_that_arrive_late_can_still_make_it_news(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready"))
        self.frame(510, plan(RETREAT, "expired"))
        self.assertFalse(self.news())
        for i in range(5):
            self.lose(470 + i, "argon", "split")
        self.frame(560, plan(RETREAT))
        self.assertTrue(self.news())
        self.assertTrue(self.desk._outlook.waiting)

    def test_a_survey_finished_after_the_retreat_still_counts(self):
        for sector_seen, news in ((170, 1), (195, 0)):
            with self.subTest(sector_seen=sector_seen):
                self.setUp()
                self.begin()
                self.frame(100, plan(ATTACK, "ready"))
                self.frame(185, plan(RETREAT, "expired"))
                self.fleet(sector_seen + 30, Reef={"argon/s/fight": 16, "split/s/fight": 11})
                self.frame(240, plan(RETREAT))
                self.assertEqual(len(self.news()), news)

    def test_only_defenders_that_were_seen_are_named(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready"))
        self.forces(150, dict(phase=ATTACK), defences=[dict(faction="terran")])
        self.fleet(200, Reef={"argon/s/fight": 27, "terran/s/fight": 17})
        self.frame(230, plan(ATTACK))
        story, = self.news()
        self.assertEqual(story["title"], "Argon sends 27 warships against Terran fleet in Reef")
        self.assertIn("against 17 from the Terran Protectorate.", story["body"])
        self.fleet(290, Reef={"argon/s/fight": 28, "terran/s/fight": 17, "split/s/fight": 4})
        self.frame(330, plan(ATTACK))
        self.desk.news_revision += 1
        story, = self.news()
        self.assertEqual(story["title"], "Argon sends 28 warships against Terran and Zyarth fleets in Reef")

    def test_a_construction_ship_from_before_the_attack_is_no_sign(self):
        self.begin()
        self.fleet(170, Reef={"argon/xl/build": 1})
        self.frame(430, plan(ATTACK, "ready"))
        self.fleet(570, Reef={"argon/s/fight": 4, "split/s/fight": 1})
        self.frame(600, plan(ATTACK))
        self.assertFalse(self.news())
        self.frame(640)
        self.assertFalse(self.news())

    def test_a_construction_ship_that_has_left_is_not_in_the_headline(self):
        self.begin()
        self.frame(100, plan(ATTACK, "ready"))
        self.fleet(200, Reef={"argon/s/fight": 4, "argon/xl/build": 1})
        self.fleet(400, Reef={"argon/s/fight": 6})
        self.frame(430, plan(ATTACK))
        story, = self.news()
        self.assertEqual(story["title"], "Argon launches an invasion of Reef")
        self.assertIn("A construction ship was in the sector at 00:02.", story["body"])

    def test_a_lone_raider_facing_a_fleet_is_not(self):
        self.begin()
        self.attempt(100, counts={"argon/s/fight": 3, "split/s/fight": 135})
        self.assertFalse(self.news())

    def test_a_construction_ship_signals_a_claim(self):
        self.begin("ownerless")
        self.attempt(100)
        self.frame(1000, plan(ATTACK, "ready"))
        self.fleet(1100, Reef={"argon/s/fight": 17, "argon/xl/build": 1})
        self.frame(1110, plan(ATTACK))
        story, = self.news()
        self.assertEqual(story["title"], "Argon moves to claim Reef")
        self.assertIn("launched its second assault on the unclaimed sector of Reef", story["body"])
        self.assertIn("with no fleet to oppose them", story["body"])
        self.assertIn("The previous attempt ended in withdrawal.", story["body"])
        # The order can vanish between two readings.
        self.frame(1300)
        story, = self.news()
        self.assertEqual(story["title"], "Argon brings builders into Reef")
        self.assertIn("no withdrawal was reported", story["body"])
        self.assertNotIn("stood down", story["body"])

    def test_a_foothold_counts_the_attempts_before_it(self):
        self.begin()
        for i in range(2):
            self.attempt(100 + 1800 * i)
        self.attempt(3700, end=(END, "claimed"))
        story, = self.news()
        self.assertEqual(story["title"], "Argon gains a foothold in Reef on 3rd attempt")
        self.assertIn("GalNet News recorded two earlier assaults there since 00:01, and all of them ended in withdrawal.", story["body"])

    def takeover(self, *starts, at=4400):
        watch = dict(incidents=[], controlEvents=True)
        self.begin("ownerless", **watch)
        for start in starts:
            self.attempt(start, "boron", **watch)
        self.frame(at + 10, incidents=[change(1, at, "ownerless", "boron")], controlEvents=True)
        self.frame(at + 70, **watch)
        # The sector's own story can hold the transfer.
        story, = [n for i in self.desk.edition(8)["news"] for n in (i, *i.get("dispatches", ())) if n["tag"] == "Territory"]
        return story

    def test_a_takeover_tells_of_the_failed_assaults(self):
        story = self.takeover(100, 1900, 3700)
        self.assertEqual(story["title"], "Boron claims Reef on 3rd attempt")
        self.assertIn("two earlier assaults there since 00:01", story["body"])
        self.assertEqual(story["facts"]["public"]["title"], "Boron claims Reef")
        self.assertNotIn("assault", story["facts"]["public"]["body"])

    def test_a_takeover_long_after_the_last_assault_stands_alone(self):
        story = self.takeover(100, 1900, at=9000)
        self.assertEqual(story["title"], "Boron claims Reef")
        self.assertNotIn("public", story["facts"])

    def test_the_players_property_keeps_an_order_in_the_news_until_it_becomes_routine(self):
        home = dict(assets={"Reef": [1, 0]})
        self.begin(**home)
        seen = []
        for i in range(5):
            self.attempt(100 + 1800 * i, **home)
            seen.append(sum(len(n.get("dispatches", ())) + 1 for n in self.news()))
        self.assertEqual(seen, [1, 2, 3, 3, 3])

    def test_the_players_own_sector_is_always_news(self):
        self.begin("player")
        for i in range(5):
            self.attempt(100 + 1800 * i)
        self.assertEqual(sum(len(n.get("dispatches", ())) + 1 for n in self.news()), 5)

    def warned_after(self, attempts, standing):
        home = dict(assets={"Reef": [1, 0]})
        threats.setup(self.db)
        self.begin("ownerless", **home)
        for i in range(attempts):
            self.attempt(100 + 1800 * i, **home)
        t = 100 + 1800 * attempts
        self.frame(t, plan(PREP), **home)
        self.frame(t + 30, plan(PREP), **home)
        threats.remember(self.db, self.desk.run, t, dict(argon=standing))
        self.forces(t + 40, dict(ready=60))
        self.frame(t + 80, plan(PREP), **home)
        return [n for n in self.news() if n["facts"].get("kind") == "warning"]

    def test_a_neutral_fleet_that_never_fights_brings_no_warning(self):
        self.assertEqual(len(self.warned_after(1, 0)), 1)

    def test_a_neutral_fleet_on_its_fourth_visit_brings_no_warning(self):
        self.assertFalse(self.warned_after(3, 0))

    def test_a_hostile_fleet_always_does_and_its_record_is_told(self):
        story, = self.warned_after(3, -1)
        self.assertEqual(story["title"], "Argon fleet ready to strike Reef")
        self.assertIn("GalNet News has recorded three assaults there today. The latest ones all ended in withdrawal without a fight.", story["body"])

    def test_reports_older_than_the_log_use_their_own_figures(self):
        self.begin()
        self.attempt(100)
        self.db.execute("DELETE FROM invasion_log")
        self.desk._forget_copy()
        self.assertFalse(self.news())
        self.db.execute("""UPDATE articles SET original=json_set(original,'$.facts.lost',json(?))
                           WHERE json_extract(original,'$.tag')='Intel'""", (json.dumps(dict(ships=48, stations=0)),))
        self.desk._forget_copy()
        self.assertEqual(len(self.news()), 1)


if __name__ == "__main__":
    unittest.main()
