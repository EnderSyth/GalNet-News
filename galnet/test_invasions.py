import json
import unittest
from unittest import mock

import collection
import frontpage
import invasions
import server
import threats
import war
from newsroom import Newsroom
from test_newsroom import sample

PREP, ATTACK, RETREAT, END = invasions.PREPARING, invasions.ATTACKING, invasions.RETREATING, invasions.ENDING


def plan(phase, reason=None, faction="argon", sector="Reef", expedition=False):
    return dict(faction=faction, sector=sector, phase=phase, reason=reason, expedition=expedition)


class InvasionTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db, self.shot, self.session = self.desk.db, 1000, "a"

    def frame(self, t, *plans, **extra):
        self.shot += 1
        self.desk.observe(dict(sample(t, session=self.session, published=self.shot), plans=list(plans), watching=True, **extra), now=self.shot)

    def forces(self, t, *attacks, defences=()):
        rows = [dict(dict(faction="argon", sector="Reef", phase=PREP, ships=3, strength=60, ready=0, desired=55, minimum=46, time=t), **a)
                for a in attacks]
        collection._store(self.db, self.desk.run, "forces", t - 5, t, dict(attacks=rows, defences=[
            dict(dict(sector="Reef", against="argon", ships=2, strength=20, desired=30, time=t), **d) for d in defences]))

    def fleet(self, t, **sectors):
        collection._store(self.db, self.desk.run, "fleet", t - 60, t,
                          {f"{n}_macro": dict(name=n, time=t - 30, counts=c) for n, c in sectors.items()})

    def lose(self, t, owner, other, sector="Reef", credits=1_000_000):
        war.log(self.db, self.desk.run, dict(kind="loss", asset="ship", time=t, code=f"AAA-{t}", owner=owner, other=other, sector=sector,
                credits=credits, name="ARG Nova", purpose="fight", shipClass="ship_s"))

    def every_order(self):
        """These tests are about the text and the record. Which orders make the news is tested in test_outlook."""
        patch = mock.patch.object(Newsroom, "_survey", lambda desk, news, clock: news)
        patch.start()
        self.addCleanup(patch.stop)

    def report(self):
        self.desk.frame["collection"] = {"fleetTime": self.desk.frame["time"]}
        return invasions.Board().read(self.desk)

    def news(self, tag="Intel"):
        return [n for n in self.desk.edition(8)["news"] if n["tag"] == tag]

    def campaign(self):
        """One attack that runs out of time, observed every half minute."""
        self.frame(60, sectorOwners={"Reef": "split"})
        self.frame(90, plan(PREP))
        self.frame(690, plan(PREP))
        self.frame(720, plan(ATTACK, "ready"))
        self.fleet(900, Reef={"argon/s/fight": 30, "argon/xl/fight": 1, "split/xl/build": 2, "argon/s/trade": 9})
        self.lose(800, "argon", "split")
        self.lose(810, "split", "argon")
        self.lose(820, "split", "xenon")
        self.lose(3000, "argon", "split")
        self.frame(1320, plan(ATTACK))

    def test_an_attack_has_a_deadline_only_when_its_start_was_seen(self):
        self.frame(60, plan(ATTACK))
        op, = self.report()["operations"]
        self.assertIsNone(op["deadline"], "it was already under way at the first reading")
        self.frame(90, plan(ATTACK), plan(ATTACK, sector="Sol"), plan(ATTACK, sector="Hive", expedition=True))
        found = {o["sector"]: o["deadline"] for o in self.report()["operations"]}
        self.assertEqual(found, {"Reef": None, "Sol": 690, "Hive": 3690})
        self.frame(900, plan(ATTACK, sector="Late"))
        op, = self.report()["operations"]
        self.assertIsNone(op["deadline"], "the companion was away when it began")

    def test_a_passed_preparation_deadline_means_a_restart_was_missed(self):
        self.frame(60)
        self.frame(90, plan(PREP))
        self.assertEqual(self.report()["operations"][0]["deadline"], 3690)
        for t in range(120, 3780, 60):
            self.frame(t, plan(PREP))
        self.assertIsNone(self.report()["operations"][0]["deadline"])

    def test_operation_reports_strength_presence_and_losses(self):
        self.campaign()
        self.forces(1310, dict(phase=ATTACK, ready=50), defences=[dict(faction="split"), dict(faction="split"), dict(faction="teladi", strength=7)])
        found = self.report()
        op, = found["operations"]
        self.assertEqual((op["phase"], op["holder"], op["since"], op["deadline"]), ("attacking", "split", 720, 1320))
        self.assertEqual([(g["faction"], g["ships"], g["strength"]) for g in op["guard"]], [("split", 4, 40), ("teladi", 2, 7)])
        self.assertEqual(op["field"]["ships"], {"argon": dict(s=30, m=0, l=0, xl=1)}, "traders are not warships")
        self.assertEqual(op["builder"], dict(surveys=1, last=None), "the builders belong to the defender")
        self.assertEqual((op["lost"]["ships"], op["destroyed"]["ships"]), (1, 1), "a third party's kill is not Argon's")
        self.assertEqual({f["id"]: (f["attack"], f["defence"]) for f in found["factions"]}, dict(argon=(60, 0), split=(0, 40), teladi=(0, 7)))

    def test_attack_that_runs_out_of_time_is_explained(self):
        self.every_order()
        self.campaign()
        self.frame(1350, plan(RETREAT, "expired"))
        story, = self.news()
        self.assertEqual(story["title"], "Argon pulls back from Reef")
        self.assertIn("counted 31 Argon warships there and none from the Zyarth Patriarchy.", story["body"])
        self.assertIn("No Argon construction ship was seen in the sector.", story["body"])
        self.assertIn("The Argon Federation lost one ship, worth an estimated 1 million Cr, and destroyed one ship", story["body"])
        attack, = self.report()["attacks"]
        self.assertEqual((attack["launched"], attack["ended"], attack["outcome"], attack["lost"]["ships"]), (720, 1350, "withdrew", 1))
        self.frame(1980)
        self.assertEqual(self.report()["attacks"][0]["outcome"], "withdrew")

    def test_no_claims_without_a_survey_of_the_attack(self):
        self.every_order()
        self.frame(60, sectorOwners={"Reef": "split"})
        self.fleet(80, Reef={"argon/s/fight": 30})
        self.frame(90, plan(ATTACK, "ready"))
        self.frame(700, plan(RETREAT, "expired"))
        story, = self.news()
        self.assertEqual(story["title"], "Argon pulls back from Reef")
        self.assertNotIn("construction ship", story["body"])

    def test_outcomes(self):
        steps = lambda end, reason=None: {("argon", "Reef"): [dict(time=100, phase=ATTACK, reason="ready", timed=True)] + (
            [dict(time=400, phase=end, reason=reason, timed=True)] if end else [])}
        self.frame(500)
        def outcome(*args):
            return invasions.attacks(self.db, self.desk.run, steps(*args), 500)[0]["outcome"]
        self.assertEqual([outcome(None), outcome(RETREAT, "expired"), outcome(END, "claimed"), outcome(END, "invalid"), outcome("gone")],
                         ["active", "withdrew", "foothold", "cancelled", "unknown"])
        # X4 also ends the goal as invalid once the target is no longer an enemy sector.
        self.db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,after_value,pending) VALUES(?,0,390,'control','x',?,0)""",
                        (self.desk.run, json.dumps(dict(sector="Reef", current="argon", previous="split", time=390))))
        self.assertEqual(outcome(END, "invalid"), "captured")

    def test_a_reload_keeps_the_launch_time_and_forgets_the_abandoned_timeline(self):
        self.frame(60)
        self.frame(90, plan(ATTACK), plan(PREP, sector="Sol"))
        self.desk.remember_save(self.desk.run, "save", 100)
        self.frame(120, plan(RETREAT, "expired"), plan(ATTACK, sector="Sol"))
        self.session = "b"
        self.frame(101, plan(ATTACK))
        self.desk.restore_save(self.desk.run, "save", 100)
        self.assertEqual([(o["sector"], o["since"], o["deadline"]) for o in self.report()["operations"]], [("Reef", 90, 690)])
        steps = invasions.chronicle(self.db, self.desk.run, 200)
        self.assertEqual([s["phase"] for s in steps["argon", "Reef"]], [ATTACK])
        self.assertEqual([s["phase"] for s in steps["argon", "Sol"]], [PREP, invasions.GONE], "the loaded game no longer has this plan")

    def test_a_plan_the_game_lists_late_after_a_load_is_the_same_attack(self):
        self.frame(60)
        self.frame(90, plan(ATTACK, "ready"))
        self.desk.remember_save(self.desk.run, "save", 100)
        self.session = "b"
        self.frame(101, plan(PREP, faction="split", sector="Sol"))
        self.desk.restore_save(self.desk.run, "save", 100)
        self.frame(132, plan(PREP, faction="split", sector="Sol"), plan(ATTACK, "ready"))
        steps = invasions.chronicle(self.db, self.desk.run, 200)["argon", "Reef"]
        self.assertEqual([(s["time"], s["phase"]) for s in steps], [(90, ATTACK)])
        told = "SELECT count(*) FROM articles WHERE run=? AND json_extract(original,'$.tag')='Intel'"
        self.assertEqual(self.db.execute(told, (self.desk.run,)).fetchone()[0], 0)
        # The withdrawal is still news, and an attack on a new target is too.
        self.frame(160, plan(RETREAT, "expired"), plan(ATTACK, "ready", sector="Void"))
        self.assertEqual(self.db.execute(told, (self.desk.run,)).fetchone()[0], 2)
        self.assertEqual([s["phase"] for s in invasions.chronicle(self.db, self.desk.run, 200)["argon", "Reef"]], [ATTACK, RETREAT])

    def test_history_arriving_after_the_duplicate_repairs_only_this_edition(self):
        self.every_order()
        self.frame(60)
        self.frame(70, plan(PREP))
        self.frame(90, plan(ATTACK, "ready"))
        parent = self.desk.run
        saved, = self.news()
        self.desk.remember_save(parent, "save", 100)
        self.session = "b"
        other = plan(PREP, faction="split", sector="Sol")
        self.frame(101, other)
        self.frame(132, other, plan(ATTACK, "ready"))
        self.assertEqual(self.news()[0]["time"], 132)
        for _ in range(2):
            self.desk.restore_save(self.desk.run, "save", 100)
            story, = self.news()
            self.assertEqual(story["time"], 90)
            self.assertEqual(story["facts"]["topic"], saved["facts"]["topic"])
            self.assertEqual(next(p["since"] for p in self.desk.plans if p["sector"] == "Reef"), 90)
        self.frame(160, other, plan(RETREAT, "expired"))
        self.desk.restore_save(self.desk.run, "save", 100)
        story, = self.news()
        self.assertEqual(story["facts"]["steps"], [[ATTACK, 90, "ready"], [RETREAT, 160, "expired"]])
        raw, = self.db.execute("SELECT original FROM articles WHERE run=? AND id=?", (parent, saved["id"])).fetchone()
        self.assertEqual(json.loads(raw)["facts"], saved["facts"])

    def test_a_withdrawal_before_history_arrives_survives_repair(self):
        self.every_order()
        self.frame(60)
        self.frame(90, plan(ATTACK, "ready"))
        self.desk.remember_save(self.desk.run, "save", 100)
        self.session = "b"
        self.frame(101, plan(PREP, faction="split", sector="Sol"))
        self.frame(132, plan(ATTACK, "ready"))
        self.frame(160, plan(RETREAT, "expired"))
        self.desk.restore_save(self.desk.run, "save", 100)
        story, = self.news()
        self.assertEqual(story["facts"]["steps"], [[ATTACK, 90, "ready"], [RETREAT, 160, "expired"]])
        self.assertEqual(story["time"], 160)

    def test_real_disappearance_during_load_grace_is_not_a_survey_gap(self):
        self.frame(60)
        self.frame(90, plan(ATTACK, "ready"))
        self.desk.remember_save(self.desk.run, "save", 100)
        self.session = "b"
        self.frame(101, plan(ATTACK, "ready"))
        self.desk.restore_save(self.desk.run, "save", 100)
        other = plan(PREP, faction="split", sector="Sol")
        self.frame(110, other)
        self.frame(132, other, plan(ATTACK, "ready"))
        steps = invasions.chronicle(self.db, self.desk.run, 132)["argon", "Reef"]
        self.assertEqual([a["start"] for a in invasions.history(steps, 132)], [90, 132])

    def test_older_databases_recover_attacks_from_force_surveys(self):
        self.frame(60)
        for t, phase in ((120, PREP), (180, ATTACK), (240, ATTACK), (780, ATTACK), (840, RETREAT)):
            self.forces(t, dict(phase=phase))
        self.db.execute("DELETE FROM invasion_log")
        invasions.seed(self.db, self.desk.run)
        steps = invasions.chronicle(self.db, self.desk.run, 900)["argon", "Reef"]
        self.assertEqual([(s["time"], s["phase"], s["timed"]) for s in steps], [(120, PREP, False), (180, ATTACK, True), (840, RETREAT, True)])
        invasions.seed(self.db, self.desk.run)
        self.assertEqual(len(invasions.chronicle(self.db, self.desk.run, 900)["argon", "Reef"]), 3)

    def warned(self, t, **extra):
        self.frame(t, plan(PREP), assets={"Reef": [1, 2]}, sectorOwners={"Reef": "split"}, **extra)
        return self.news()

    def test_warning_when_a_ready_force_threatens_your_property(self):
        threats.setup(self.db)
        self.warned(60)
        self.warned(90)
        self.forces(100, dict(ready=45.9))
        self.assertFalse(self.warned(121), "ships still on their way cannot launch")
        self.forces(170, dict(ready=46), dict(ready=99, sector="Sol"))
        threats.remember(self.db, self.desk.run, 100, dict(argon=-1))
        story, = self.warned(181)
        self.assertEqual(story["title"], "Argon fleet ready to strike Reef")
        self.assertIn("An independent operator has one ship and two stations there. Argon warships attack all of its ships on sight.", story["body"])
        self.assertEqual(frontpage.importance("Intel", story["facts"]), "Major")
        self.forces(230, dict(ready=70))
        self.assertEqual(len(self.warned(241)), 1)

    def test_no_property_no_warning(self):
        self.frame(60, plan(PREP), assets={"Sol": [1, 0]})
        self.frame(90, plan(PREP), assets={"Sol": [1, 0]})
        self.forces(100, dict(ready=99))
        self.frame(121, plan(PREP), assets={"Sol": [1, 0]})
        self.assertFalse(self.news())

    def test_withdrawal_stays_final_after_a_later_transfer(self):
        self.campaign()
        self.frame(1350, plan(RETREAT, "expired"))
        event = dict(sector="Reef", current="argon", previous="split", time=1400)
        self.db.execute("""INSERT INTO events(run,game_time,kind,after_value) VALUES(?,1400,'control',?)""",
                        (self.desk.run, json.dumps(event)))
        self.frame(1450, sectorOwners={"Reef": "argon"})
        report = self.report()
        attempt, = report["attacks"]
        self.assertEqual(attempt["outcome"], "withdrew")
        self.assertEqual(attempt["defenders"], ["split"])
        self.assertEqual(report["transfers"]["Reef"][0]["current"], "argon")

    def test_debrief_uses_the_same_cross_save_attempt_and_defenders_as_record(self):
        self.every_order()
        self.frame(60, sectorOwners={"Reef": "split"})
        self.frame(90, plan(ATTACK, "ready"))
        self.lose(130, "split", "argon")
        self.desk.remember_save(self.desk.run, "s", 180)
        self.lose(200, "argon", "split")
        self.session = "b"
        self.frame(182, plan(ATTACK), sectorOwners={"Reef": "split"})
        self.desk.restore_save(self.desk.run, "s", 180)
        self.lose(220, "argon", "teladi")
        self.fleet(450, Reef={"argon/s/fight": 1, "teladi/xl/fight": 5})
        self.forces(480, dict(phase=ATTACK), defences=[dict(faction="teladi")])
        self.frame(690, plan(RETREAT, "expired"))
        attempt, = self.report()["attacks"]
        story, = self.news()
        self.assertEqual(story["facts"]["phase"], RETREAT)
        facts = story["facts"]
        self.assertEqual(facts["steps"][0][:2], [ATTACK, 90])
        self.assertEqual(facts["field"]["defenders"], 5)
        self.assertIn("teladi", attempt["defenders"])
        self.assertNotIn("hold the field", story["title"])
        for k in ("lost", "destroyed", "defenderLost"):
            self.assertEqual(facts[k], attempt[k])
            self.assertEqual(facts[k]["ships"], 1)

    def test_no_warning_from_previous_frame_or_previous_attempt(self):
        self.warned(60)
        self.forces(110, dict(ready=99))
        self.frame(121, plan(PREP), assets={})
        self.assertFalse(self.news())
        self.frame(145, plan(ATTACK))
        self.frame(155, plan(RETREAT))
        self.warned(181)
        self.assertFalse([n for n in self.news() if n["facts"].get("kind") == "warning"])
        self.assertIsNone(self.report()["operations"][0]["force"])

    def test_watchful_gaze_force_precedes_snapshot_by_two_seconds(self):
        self.frame(30, plan(PREP))
        self.forces(92, dict(phase=ATTACK, time=88.176, strength=99.6))
        self.frame(90, plan(ATTACK))
        self.frame(94, plan(ATTACK))
        op, = self.report()["operations"]
        self.assertEqual(op["force"]["strength"], 99.6)
        self.assertIsNone(op["field"])
        self.forces(95, dict(phase=PREP, time=89))
        self.frame(96, plan(ATTACK))
        self.assertIsNone(self.report()["operations"][0]["force"])
        self.forces(97, dict(phase=ATTACK, time=84))
        self.frame(98, plan(ATTACK))
        self.assertIsNone(self.report()["operations"][0]["force"])

    def test_priority_count_before_snapshot_expires_and_is_retained_for_debrief(self):
        self.frame(30, plan(PREP))
        self.frame(90, plan(ATTACK))
        self.db.execute("INSERT INTO invasion_survey VALUES(?,?,?,?,?)",
                        (self.desk.run, 89, "Reef", 1, json.dumps({"argon/xl/build": 1, "argon/m/fight": 4})))
        op, = self.report()["operations"]
        self.assertTrue(op["field"]["priority"])
        self.assertEqual(op["field"]["ships"]["argon"]["m"], 4)
        self.assertEqual(op["builder"], dict(surveys=1, last=89))
        self.frame(691, plan(ATTACK))
        self.assertIsNone(self.report()["operations"][0]["field"])
        self.frame(699, plan(RETREAT, "expired"))
        self.assertTrue(self.news()[0]["facts"]["builder"])

    def test_sector_reading_precedes_complete_sweep_and_does_not_leak_across_reload(self):
        self.frame(30, plan(PREP))
        self.frame(90, plan(ATTACK))
        for stamp in (89, 90):
            self.db.execute("INSERT INTO invasion_survey VALUES(?,?,?,?,?)",
                            (self.desk.run, stamp, "Reef", 0, json.dumps({"argon/l/fight": 1})))
            op, = self.report()["operations"]
            self.assertEqual(op["builder"]["surveys"], int(stamp == 90))
        self.frame(120, plan(ATTACK))
        self.fleet(120, Reef={"argon/l/fight": 1})
        self.assertEqual(self.report()["operations"][0]["builder"]["surveys"], 1)
        self.desk.remember_save(self.desk.run, "s", 120)
        self.db.execute("INSERT INTO invasion_survey VALUES(?,?,?,?,?)", (self.desk.run, 130, "Reef", 1, "{}"))
        self.session = "b"
        self.frame(121, plan(ATTACK))
        self.desk.restore_save(self.desk.run, "s", 120)
        self.frame(150, plan(ATTACK))
        self.assertEqual(self.report()["operations"][0]["field"]["time"], 90)

    def test_unknown_and_expired_strength_remain_unknown(self):
        self.frame(60, plan(PREP))
        self.forces(100, dict(strength=None), defences=[dict(faction="split", strength=None)])
        self.fleet(120, Reef={"argon/s/fight": 4})
        self.frame(150, plan(PREP))
        self.assertIsNone(self.report()["operations"][0]["guard"][0]["strength"])
        self.frame(699, plan(PREP))
        self.assertIsNone(self.report()["operations"][0]["field"])
        self.frame(720, plan(PREP))
        self.assertIsNone(self.report()["operations"][0]["force"])

    def test_record_keeps_every_attempt_for_a_day(self):
        self.frame(60)
        for i in range(65):
            self.frame(100 + 1000*i, plan(ATTACK))
            self.frame(700 + 1000*i, plan(RETREAT))
        self.assertEqual(len(self.report()["attacks"]), 65)

    def test_only_hits_between_the_sides_show_fighting(self):
        self.frame(60, sectorOwners={"Reef": "split"})
        self.frame(90, plan(ATTACK))
        for t, other in [(92, "split"), (93, "boron")]:
            hit = dict(time=t, owner="argon", other=other, sector="Reef")
            self.db.execute("INSERT INTO events(run,game_time,kind,after_value) VALUES(?,?,'hit',?)",
                            (self.desk.run, t, json.dumps(hit)))
        self.frame(100, plan(ATTACK))
        self.assertEqual(self.report()["operations"][0]["lastFight"], 92)
        self.frame(220, plan(ATTACK))
        self.assertIsNone(self.report()["operations"][0]["lastFight"])

    def test_server_sends_the_panel_only_on_request(self):
        self.campaign()
        self.fleet(1000, Reef={"argon/s/fight": 30, "argon/xl/build": 1})
        with mock.patch.object(server.ThreadingHTTPServer, "__init__", lambda *_: None):
            app = server.Companion(self.desk)
        with mock.patch.object(server, "snapshot", lambda: None):
            app.service_actions()
        body = json.loads(app.response(*server.RANGES["/snapshot?hours=1&view=front&channel=&invasions=1"]))
        self.assertEqual([o["sector"] for o in body["invasions"]["operations"]], ["Reef"])
        self.assertIn("Argon moves to claim Reef", [r["title"] for r in body["invasionReports"]])
        plain = json.loads(app.body)
        self.assertNotIn("invasions", plain)
        self.assertNotIn("invasions", plain["war"])


if __name__ == "__main__":
    unittest.main()
