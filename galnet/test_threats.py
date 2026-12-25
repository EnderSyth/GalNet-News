import gzip
import json
from pathlib import Path
import tempfile
import unittest

import collection
import history
import risk
import threats
import war
from newsroom import Newsroom
from test_newsroom import sample


class ThreatTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db = self.desk.db
        self.desk.observe(sample(3600))
        self.run_id = self.desk.run

    def lose(self, t, sector, owner, other, purpose="trade"):
        war.log(self.db, self.run_id, dict(kind="loss", asset="ship", time=t, code=f"AAA-{t}", owner=owner, other=other,
                sector=sector, credits=1000, name="TEL Tern", purpose=purpose, shipClass="ship_m"))

    def report(self, assets=None, **sectors):
        rows = {f"{name}_macro": dict(name=name, time=3000, counts=counts) for name, counts in sectors.items()}
        collection._store(self.db, self.run_id, "fleet", 3000, 3060, rows)
        found = threats.report(self.db, self.run_id, 0, 3600, threats.latest(self.db, self.run_id, 3600),
                               {"Hive": "xenon"}, assets or {})
        return found, {s["name"]: s for s in found["sectors"]}

    def stand(self, stamp=3000, **relations):
        threats.remember(self.db, self.run_id, stamp, relations)

    def test_standings_follow_the_games_own_thresholds(self):
        foes = threats.foes({"xenon": -1, "yaki": -.32, "argon": -.1, "split": -.032, "scaleplate": -.0032,
                             "buccaneers": .02, "loanshark": -.5, "terran": -.3, "teladi": .5})
        self.assertEqual({f: foes.get(f) for f in ("xenon", "yaki", "argon", "split", "scaleplate", "buccaneers",
                                                   "loanshark", "terran", "teladi")},
                         dict(xenon="all", yaki="all", argon="warships", split=None, scaleplate="robs", buccaneers=None,
                              loanshark="all", terran="warships", teladi=None))

    def test_save_standings_include_recent_changes_and_only_the_players(self):
        body = ('<savegame><info><game id="X4" guid="g" time="100"/></info><faction id="argon"><relations>'
                '<relation faction="xenon" relation="-1"/></relations></faction>' + " " * threats.CHUNK +
                '<faction id="player"><account id="1"/><relations><relation faction="split" relation="-0.3"/>'
                '<booster faction="split" relation="-0.05" time="9"/><relation faction="teladi" relation="0.1"/></relations>'
                '</faction></savegame>')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "save.xml.gz"
            path.write_bytes(gzip.compress(body.encode()))
            standings = threats.read_standings(path)
            self.assertAlmostEqual(standings["split"], -.35)
            self.assertEqual(threats.foes(standings)["split"], "all")
            self.assertNotIn("xenon", standings)
            self.assertEqual(history.read_save(path).standings, standings)
            path.write_bytes(gzip.compress(b"<savegame/>"))
            self.assertIsNone(threats.read_standings(path))

    def test_an_older_save_does_not_replace_newer_standings(self):
        self.stand(3000, argon=-1)
        self.stand(2000, argon=0)
        threats.remember(self.db, self.run_id, 4000, None)
        stamp, raw = self.db.execute("SELECT stamp, relations FROM standings").fetchone()
        self.assertEqual((stamp, json.loads(raw)), (3000, {"argon": -1}))

    def test_missing_standings_do_not_hide_property_or_confirm_hostiles(self):
        result, sectors = self.report({"Yard": (1, 1)}, Yard={"xenon/m/fight": 2})
        self.assertIsNone(result["stamp"])
        self.assertEqual((sectors["Yard"]["stations"], sectors["Yard"]["there"]), (1, {}))

    def test_heretics_end_separates_property_from_other_factions_losses(self):
        self.stand(stamp=2300, khaak=-1, scaleplate=-.0032)
        for i, faction in enumerate(("split", "teladi", "teladi")):
            self.lose(2500+i, "Heretic's End", faction, "scaleplate")
        self.lose(2570, "Heretic's End", "scaleplate", "paranid", "fight")
        result, sectors = self.report({"Heretic's End": (2, 1)}, **{"Heretic's End": {
            "player/s/fight": 1, "khaak/m/fight": 3, "khaak/s/fight": 1, "scaleplate/l/fight": 1}})
        row = sectors["Heretic's End"]
        self.assertEqual((row["ships"], row["stations"], row["surveyedShips"]), (2, 1, 1))
        self.assertEqual((row["there"], row["kills"], row["lost"]), ({"khaak": 4}, {"scaleplate": 3}, 0))
        self.assertTrue(result["standingsOld"])
        self.assertNotIn("exposed", row)

    def test_past_losses_and_enemy_ownership_do_not_establish_presence(self):
        self.stand(xenon=-1)
        self.lose(1000, "Hive", "teladi", "xenon")
        _, sectors = self.report({"Hive": (1, 0)}, Hive={"player/m/trade": 2})
        hive = sectors["Hive"]
        self.assertTrue(hive["enemy"])
        self.assertEqual((hive["kills"], hive["there"], hive["ships"]), ({"xenon": 1}, {}, 1))

    def test_census_is_only_a_fallback_before_the_first_property_sweep(self):
        self.stand(terran=-.2)
        self.report(Lane={"player/m/trade": 2, "terran/s/fight": 3})
        board = risk.Board()
        before = board.read(self.desk, (1,))[1]["personal"]
        self.assertFalse(before["inventory"])
        lane = next(s for s in before["sectors"] if s["name"] == "Lane")
        self.assertEqual((lane["ships"], lane["traders"], lane["there"]), (2, 2, {"terran": 3}))
        self.desk.inventory_ready = True
        after = board.read(self.desk, (1,))[1]["personal"]
        self.assertFalse(any(s["ships"] for s in after["sectors"]))

    def test_cached_reading_expires_per_sector_and_offline(self):
        self.stand(xenon=-1)
        self.desk.assets, self.desk.inventory_ready = {"Post": [1, 0]}, True
        self.report(Post={"xenon/s/fight": 1, "player/m/trade": 1})
        board = risk.Board()
        def post(stale=False):
            rows = board.read(self.desk, (1,), stale=stale)[1]["personal"]["sectors"]
            return next(r for r in rows if r["name"] == "Post")
        self.assertEqual(post()["there"], {"xenon": 1})
        self.assertFalse(post(True)["fresh"])
        self.desk.frame["time"] += 1
        self.assertEqual((post()["there"], post()["roles"], post()["ships"]), ({}, {}, 1))

    def test_personal_hits_deduplicate_expire_and_yield_to_losses(self):
        self.stand(xenon=-1)
        for stamp, code, run in [(3400, "OLD", self.run_id), (3590, "AAA-3595", self.run_id),
                                 (3580, "NEW", self.run_id), (3590, "NEW", self.run_id),
                                 (3599, "OTHER", "abandoned"), (3601, "FUTURE", self.run_id)]:
            e = dict(owner="player", asset="ship", sector="Lane", code=code, other="xenon", time=stamp)
            self.db.execute("""INSERT INTO events(run,game_time,kind,subject,after_value)
                               VALUES(?,?,'hit',?,?)""", (run, stamp, code, json.dumps(e)))
        self.lose(3595, "Lane", "player", "xenon")
        self.lose(3596, "Lane", "teladi", "xenon")
        _, sectors = self.report()
        row = sectors["Lane"]
        self.assertEqual([(h["time"], h["code"]) for h in row["hits"]], [(3590, "NEW")])
        self.assertEqual((row["lost"], row["credits"], row["kills"]), (1, 1000, {"xenon": 1}))
        self.assertEqual(row["losses"][0]["attacker"], "xenon")
        self.assertEqual(threats.report(self.db, self.run_id, 0, 3600, None, {}, {}, stale=True)["sectors"][0]["hits"], [])


if __name__ == "__main__":
    unittest.main()
