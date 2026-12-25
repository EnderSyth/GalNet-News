import json
import unittest
from unittest import mock

import collection
import risk
import server
import war
from newsroom import Newsroom
from test_newsroom import sample


class RiskTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db = self.desk.db
        self.desk.observe(sample(3600))
        self.run_id = self.desk.run

    def lose(self, t, sector="Quiet", owner="teladi", other="xenon", code=None, **extra):
        code = code or f"AAA-{t}"
        event = dict(kind="loss", asset="ship", time=t, code=code, owner=owner, other=other, sector=sector,
                     credits=1000, name="TEL Tern", purpose="trade", shipClass="ship_m", **extra)
        war.log(self.db, self.run_id, event)
        self.db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,after_value,pending)
                           VALUES(?,?,?,?,?,?,0)""", (self.run_id, 0, t, "loss", code, json.dumps(event)))

    def survey(self, start, end, **sectors):
        rows = {f"{name}_macro": dict(name=name, time=start, counts=counts) for name, counts in sectors.items()}
        collection._store(self.db, self.run_id, "fleet", start, end, rows)

    def read(self, hours=1, fleet_time=1):
        self.desk.frame["collection"] = {"fleetTime": fleet_time}
        return risk.Board().read(self.desk, (hours,))[hours]

    def test_a_quiet_sector_can_be_more_dangerous_than_a_busy_one(self):
        for start in range(300, 3600, 300):
            self.survey(start, start + 60, Busy={"teladi/m/trade": 40}, Quiet={"argon/l/mine": 1, "argon/s/fight": 90})
        for i in range(10):
            self.lose(1000 + i, "Busy", code=f"BSY-{i}")
        for i in range(3):
            self.lose(2000 + i, "Quiet", code=f"QUI-{i}")
        traffic = self.read()["traffic"]
        self.assertTrue(traffic["ready"])
        self.assertEqual(traffic["ships"], 41)
        self.assertEqual(traffic["sectors"]["Quiet"]["present"], 1)
        self.assertGreater(traffic["sectors"]["Quiet"]["rating"], traffic["sectors"]["Busy"]["rating"])
        self.assertLess(traffic["sectors"]["Busy"]["rating"], 1.01)

    def test_one_loss_or_a_short_survey_is_not_rated(self):
        for start in range(300, 3600, 300):
            self.survey(start, start + 60, Busy={"teladi/m/trade": 40}, Quiet={})
        self.lose(1000, "Quiet")
        self.lose(1100, "Busy", code="BSY-1")
        self.lose(1200, "Busy", code="BSY-2")
        traffic = self.read()["traffic"]
        self.assertNotIn("rating", traffic["sectors"]["Quiet"])
        self.assertIn("rating", traffic["sectors"]["Busy"])
        self.db.execute("DELETE FROM collection_history WHERE bucket<3000")
        self.assertFalse(self.read()["traffic"]["ready"])
        self.db.execute("DELETE FROM collection_history")
        empty = self.read()["traffic"]
        self.assertEqual((empty["covered"], empty["since"], empty["ships"]), (0, None, None))
        self.assertNotIn("present", empty["sectors"]["Quiet"])

    def test_losses_outside_surveyed_time_do_not_count_toward_a_rate(self):
        samples = [(1000, 1050, {"A": 6}), (3000, 3050, {"A": 6})]
        hours, spans = risk.exposure(samples, 0, 3600)
        # The first survey stops speaking for the sector after ten minutes, long before the second.
        self.assertEqual(spans, [(1000, 1650), (3000, 3600)])
        self.assertAlmostEqual(hours["A"], 6 * 1250 / 3600)
        rows = [dict(sector="A", time=t) for t in (900, 1200, 2000, 3500)]
        self.assertEqual(risk.ratings(rows, samples, 0, 3600)["sectors"]["A"]["seen"], 2)

    def test_the_panel_counts_the_same_ships_as_the_map(self):
        self.survey(3000, 3060, Quiet={"xenon/m/mine": 30, "teladi/m/trade": 2, "ownerless/s/trade": 4})
        self.lose(3100, code="OK")
        self.lose(3101, owner="xenon", other="argon", code="RAIDER")
        self.lose(3102, other="unknown", code="CRASH")
        report = self.read()
        self.assertEqual([(g["owner"], g["count"]) for g in report["groups"]], [("teladi", 1)])
        self.assertEqual(self.desk.war(1)["sectors"]["Quiet"]["civil"], 1)
        self.assertEqual(report["traffic"]["ships"], 2)

    def test_cargo_names_come_from_the_event_and_missing_ones_stay_unnamed(self):
        self.lose(3100, code="A", cargo="Claytronics", cargoAmount=350, cargoCredits=714000)
        self.lose(3110, code="B", cargo="Claytronics", cargoAmount=50, cargoCredits=100000)
        self.lose(3120, code="C", cargo="Water", cargoAmount=9, cargoCredits=90)
        self.lose(3130, code="D")
        self.db.execute("DELETE FROM events WHERE subject='C'")
        report = self.read()
        self.assertEqual([(c["ware"], c["ships"], c["amount"], c["credits"]) for c in report["cargo"]],
                         [("Claytronics", 2, 400, 814000), (None, 1, 0, 90)])
        self.assertEqual((report["groups"][0]["laden"], report["groups"][0]["cargo"]), (3, 814090))

    def test_cargo_cache_tracks_the_widest_requested_window(self):
        board = risk.Board()
        # Older rows can describe later game times after reloading an earlier save.
        self.lose(5000, code="C", cargo="Food", cargoAmount=1, cargoCredits=5)
        self.lose(1200, code="A", cargo="Water", cargoAmount=10, cargoCredits=100)
        self.lose(3400, code="B", cargo="Ore", cargoAmount=5, cargoCredits=50)

        def cached(*hours):
            report = board.read(self.desk, hours)[max(hours)]
            self.assertEqual({c["ware"] for c in report["cargo"]}, {w for w, _ in board.wares.found.values()})
            return {key[0] for key in board.wares.found}

        self.assertEqual(cached(1), {"A", "B"})
        self.desk.frame["time"] = 4800
        self.assertEqual(cached(1), {"B"})
        self.desk.frame["time"] = 5100
        self.assertEqual(cached(1), {"B", "C"})
        self.assertFalse(board.wares.ahead)
        self.assertEqual(cached(1, 2), {"A", "B", "C"})
        self.desk.frame["time"] = 12300
        self.assertEqual(cached(1, 2), set())

    def test_shortages_reach_one_jump_and_skip_resolved_or_old_readings(self):
        self.lose(3500, "Grand Exchange I")
        for i, (sector, active, seen) in enumerate((("Grand Exchange III", True, 3500), ("Grand Exchange III", False, 3500),
                                                    ("Grand Exchange IV", True, 100), ("Getsu Fune", True, 3500))):
            self.db.execute("INSERT INTO stock_latest VALUES(?,?,?,?,?)", (self.run_id, f"S{i}", "hullparts", seen, json.dumps(
                dict(sector=sector, name="Hull Parts", credits=1000 + i, active=active))))
        self.assertEqual(self.read()["shortages"], {"Grand Exchange I": [("Hull Parts", 1000)]})

    def test_surveys_are_reused_until_a_new_one_arrives(self):
        board = risk.Board()
        self.desk.frame["collection"] = {"fleetTime": 1}
        self.survey(300, 360, Quiet={"teladi/m/trade": 2})
        self.lose(400)
        self.assertEqual(board.read(self.desk, (1,))[1]["traffic"]["ships"], 2)
        self.survey(700, 760, Quiet={"teladi/m/trade": 8})
        self.assertEqual(board.read(self.desk, (1,))[1]["traffic"]["ships"], 2)
        self.desk.frame["collection"] = {"fleetTime": 760}
        self.assertGreater(board.read(self.desk, (1,))[1]["traffic"]["ships"], 2)

    def test_the_server_sends_the_breakdown_only_to_the_open_panel(self):
        self.lose(3500, code="OK")
        with server.Companion(self.desk, address=("127.0.0.1", 0)) as companion:
            self.desk.frame["published"] = 0
            with mock.patch("server.snapshot", return_value=None):
                companion.service_actions()
            plain = json.loads(companion.response(1, "front", ""))
            self.assertNotIn("risk", plain)
            self.assertNotIn("risk", plain["war"])
            asked = json.loads(companion.response(*server.RANGES["/snapshot?hours=1&view=front&channel=&risk=1"]))
            self.assertEqual(asked["risk"]["groups"][0]["count"], 1)
            self.assertEqual(asked["riskReports"], [])
            self.assertNotIn("losses", asked["war"])
        self.assertNotIn("/snapshot?hours=1&view=front&channel=&losses=1&risk=1", server.RANGES)


if __name__ == "__main__":
    unittest.main()
