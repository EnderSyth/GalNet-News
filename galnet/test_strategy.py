import json
import unittest
from unittest import mock

import collection
import economy
import server
import strategy
import war
from newsroom import Newsroom
from test_newsroom import sample

FIGHTER = "ship_arg_l_destroyer_01_a_macro"
TRADER = "ship_arg_l_trans_container_01_a_macro"
M = 1_000_000


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db = self.desk.db
        self.desk.observe(sample(7200))
        self.run_id = self.desk.run
        self.n = 0

    def lose(self, t, owner, other, credits=M, size="m", purpose="fight", asset="ship", sector="Reef"):
        self.n += 1
        event = dict(kind="loss", asset=asset, time=t, code=f"LOS-{self.n}", owner=owner, other=other, sector=sector,
                     credits=credits, name="Unlisted hull", purpose=purpose, shipClass="ship_" + size)
        war.log(self.db, self.run_id, event)

    def launch(self, t, owner, yard=None, credits=M, model=FIGHTER, run=None):
        self.n += 1
        self.db.execute("INSERT INTO ship_launch(run,time,code,owner,yard,size,credits,model,sector) VALUES(?,?,?,?,?,?,?,?,?)",
                        (run or self.run_id, t, f"NEW-{self.n}", owner, yard or owner, "l", credits, model, "Yard"))

    def survey(self, start, end, docked=False, **sectors):
        rows = {f"{name}_macro": dict(name=name, time=start, counts=counts, **(dict(docked=True) if docked else {})) for name, counts in sectors.items()}
        collection._store(self.db, self.run_id, "fleet", start, end, rows)

    def control(self, t, sector, previous, current):
        self.db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,after_value,pending) VALUES(?,?,?,?,?,?,0)""",
                        (self.run_id, 0, t, "control", sector, json.dumps(dict(kind="control", time=t, sector=sector, previous=previous, current=current))))

    def shortage(self, code, credits, owner="teladi", sector="Reef", ware="ore", active=True, seen=7100):
        reading = dict(code=code, stationName=code + " Factory", owner=owner, sector=sector, other=ware, name=ware.title(),
                       uncovered=10, credits=credits, active=active, time=seen)
        self.db.execute("INSERT OR REPLACE INTO stock_latest VALUES(?,?,?,?,?)", (self.run_id, code, ware, seen, json.dumps(reading)))

    def read(self, hours=1, ratings=None, groups=(), foes=None, board=None):
        risk = dict(traffic=dict(ready=ratings is not None, sectors={s: dict(rating=r) for s, r in (ratings or {}).items()}),
                    groups=[dict(sector=s, count=n) for s, n in groups], personal=dict(foes=foes or {}, stamp=7000))
        self.desk.frame["collection"] = dict(fleetTime=self.n)
        return (board or strategy.Board()).read(self.desk, (hours,), {hours: risk})[hours]

    def test_acquired_and_built_ships_are_separate_figures(self):
        self.launch(7000, "argon", yard="teladi", credits=5 * M)
        self.launch(7001, "argon", credits=2 * M, model=TRADER)
        powers = self.read()["powers"]
        self.assertEqual(powers["argon"]["received"], dict(ships=2, credits=7 * M, combat=1, combatCredits=5 * M))
        self.assertEqual(powers["argon"]["built"], dict(ships=1, credits=2 * M, combat=0, combatCredits=0))
        self.assertEqual(powers["teladi"]["built"]["credits"], 5 * M)
        self.assertEqual(powers["teladi"]["received"]["ships"], 0)
        self.assertTrue(powers["argon"]["supplied"])
        self.assertFalse(powers["teladi"]["supplied"])

    def test_sales_queries_only_run_for_markets_and_reuse_the_current_minute(self):
        board = strategy.Board()
        risks = {1: dict(traffic=dict(ready=False, sectors={}), groups=[])}
        with mock.patch.object(strategy, 'sales', wraps=strategy.sales) as measured:
            board.read(self.desk, (1,), risks, market=False)
            measured.assert_not_called()
            self.db.execute("INSERT INTO trade_sale VALUES(?,?,?,?,?,?,?)",
                            (self.run_id, 7000, 'argon', 'teladi', 1250, 50, 'energycells'))
            first = board.read(self.desk, (1,), risks)[1]
            self.assertEqual(first['market']['sales']['pairs'], [['argon','teladi',1,50 * 16,0]])
            self.assertNotIn('market', strategy.view(first, 'strength'))
            self.desk.frame['time'] += 15
            board.read(self.desk, (1,), risks)
            measured.assert_called_once()
            self.desk.frame['time'] += 45
            board.read(self.desk, (1,), risks)
            self.assertEqual(measured.call_count, 2)

    def test_replacement_covers_combat_ships_while_both_records_exist(self):
        self.lose(4000, "argon", "xenon", credits=50 * M)  # Before the first recorded delivery.
        self.launch(5000, "argon", credits=9 * M)
        self.lose(5500, "argon", "xenon", credits=4 * M)
        self.lose(5600, "argon", "xenon", credits=0)
        self.lose(5700, "argon", "xenon", credits=30 * M, purpose="trade")
        self.launch(6000, "argon", credits=3 * M)
        self.launch(6100, "argon", credits=20 * M, model=TRADER)
        self.launch(6200, "argon", credits=20 * M, model="ship_from_another_mod_macro")
        result = self.read()
        self.assertEqual(result["since"], 5000)
        self.assertEqual(result["powers"]["argon"]["replaced"], [12 * M, 4 * M, 1])
        self.assertEqual(result["powers"]["argon"]["lost"]["combatCredits"], 54 * M)
        self.assertEqual(result["powers"]["argon"]["lost"]["civil"], 1)

    def test_replacement_includes_first_loss_and_all_events_at_the_same_time(self):
        self.launch(3800, "argon", credits=M)
        self.lose(4000, "argon", "xenon", credits=2 * M)
        self.launch(4000, "argon", credits=3 * M)
        self.launch(4000, "argon", credits=4 * M)
        result = self.read()
        self.assertEqual(result["since"], 4000)
        self.assertEqual(result["powers"]["argon"]["replaced"], [7 * M, 2 * M, 0])

    def test_selected_window_still_excludes_its_lower_boundary(self):
        for stamp in (3600, 7200):
            self.lose(stamp, "argon", "xenon")
            self.launch(stamp, "argon")
        self.assertEqual(self.read()["powers"]["argon"]["replaced"], [M, M, 0])

    def test_unpriced_combat_ships_are_distinct_from_other_unpriced_assets(self):
        self.lose(5000, "argon", "xenon", credits=0, asset="station")
        self.lose(5100, "argon", "xenon", credits=M)
        self.launch(5200, "argon", credits=0)
        self.lose(5300, "xenon", "argon", credits=0)
        result = self.read()
        sides = result["wars"][0]["sides"]
        self.assertTrue(result["powers"]["argon"]["unpricedDeliveries"])
        self.assertEqual((sides["argon"]["unpriced"], sides["argon"]["combatUnpriced"]), (1, 0))
        self.assertEqual(sides["xenon"]["combatUnpriced"], 1)

    def test_without_recorded_deliveries_there_is_no_rate(self):
        self.lose(7000, "argon", "xenon")
        result = self.read()
        self.assertIsNone(result["since"])
        self.assertIsNone(result["powers"]["argon"]["replaced"])

    def test_a_war_compares_more_than_losses(self):
        self.lose(7000, "argon", "xenon", credits=9 * M, size="xl")
        self.lose(7001, "xenon", "argon", credits=2 * M, sector="Edge")
        self.lose(7002, "xenon", "argon", credits=30 * M, asset="station", sector="Edge")
        self.lose(7003, "xenon", "unknown")
        self.lose(1000, "xenon", "argon", credits=99 * M)  # Outside the hour.
        # Nobody holds the sector between the two owners.
        self.control(6000, "Reef", "xenon", "ownerless")
        self.control(7100, "Reef", "ownerless", "argon")
        front, = self.read()["wars"]
        argon, xenon = front["sides"]["argon"], front["sides"]["xenon"]
        self.assertEqual((argon["capitals"], argon["combat"], argon["stations"], argon["taken"]), (1, 1, 0, 1))
        self.assertEqual((xenon["capitals"], xenon["combat"], xenon["stations"], xenon["taken"]), (0, 1, 1, 0))
        self.assertEqual((xenon["credits"], xenon["combatCredits"]), (32 * M, 2 * M))
        self.assertEqual(front["sectors"], ["Edge", "Reef"])
        self.assertEqual(front["losses"], {"Reef": [9 * M, 0], "Edge": [0, 32 * M]})

    def test_territory_names_the_last_holder(self):
        self.control(2000, "Reef", "xenon", "ownerless")  # Before the hour.
        self.control(7100, "Reef", "ownerless", "argon")
        result = self.read()
        change, = result["changes"]
        self.assertEqual((change["previous"], change["holder"], change["current"]), ("ownerless", "xenon", "argon"))
        self.assertEqual(result["powers"]["argon"]["gained"], 1)
        self.assertNotIn("ownerless", result["powers"])

    def test_conflict_keeps_every_sector_including_transfers_without_losses(self):
        for i in range(7):
            self.lose(6000 + i, "argon", "xenon", credits=(i + 1) * M, sector=f"Site {i}")
        self.control(7000, "Reef", "xenon", "argon")
        front, = self.read()["wars"]
        self.assertEqual(front["sectors"], [f"Site {i}" for i in reversed(range(7))] + ["Reef"])

    def test_deliveries_after_the_loaded_save_never_happened(self):
        self.db.execute("INSERT INTO collection_parents VALUES(?,?)", (self.run_id, json.dumps([["before", 6000]])))
        self.launch(5900, "argon", run="before")
        self.launch(6500, "argon", run="before")
        self.launch(7000, "argon")
        self.assertEqual(self.read()["powers"]["argon"]["received"]["ships"], 2)

    def test_fleet_counts_come_from_whole_surveys(self):
        self.survey(1000, 1060, Reef={"argon/s/fight": 20, "xenon/xl/fight": 2}, Edge={})
        self.survey(7000, 7060, Reef={"argon/s/fight": 5, "argon/l/auxiliary": 1, "argon/m/trade": 7}, Edge={"argon/s/fight": 3, "argon/s/build": 4})
        self.lose(7000, "xenon", "argon")
        result = self.read(hours=2)
        argon, xenon = result["powers"]["argon"], result["powers"]["xenon"]
        self.assertEqual((argon["combat"], argon["traders"], argon["earlier"]), ([8, 0, 1, 0], 7, 20))
        self.assertEqual((xenon["combat"], xenon["earlier"]), ([0, 0, 0, 0], 2))
        self.assertEqual((result["surveyed"], result["compared"]), (7060, 1060))
        self.assertEqual(result["fleet"]["sectors"]["Edge"], {"argon": [3, 0, 0, 0]})

    def test_without_a_survey_the_fleet_is_unknown_not_empty(self):
        self.lose(7000, "xenon", "argon")
        result = self.read()
        self.assertIsNone(result["powers"]["xenon"]["combat"])
        self.assertIsNone(result["fleet"])
        self.assertIsNone(result["surveyed"])
        self.assertIsNone(result["lastSurvey"])

    def test_cached_census_and_comparison_expire_when_the_clock_moves_without_new_data(self):
        board = strategy.Board()
        self.survey(100, 200, Reef={"argon/s/fight": 15})
        self.survey(6900, 7000, Reef={"argon/s/fight": 6})
        self.assertEqual(self.read(2, board=board)["compared"], 200)
        self.desk.frame["time"] = 7401
        self.assertIsNone(self.read(2, board=board)["compared"])
        self.desk.frame["time"] = 7000 + strategy.HOUR
        self.assertEqual(self.read(board=board)["surveyed"], 7000)
        self.desk.frame["time"] += 1
        result = self.read(board=board)
        self.assertIsNone(result["surveyed"])
        self.assertIsNone(result["fleet"])
        self.assertEqual(result["lastSurvey"], 7000)
        self.assertEqual(self.read(board=board)["lastSurvey"], 7000)
        self.survey(10590, 10600, Reef={"argon/s/fight": 6})
        self.n += 1  # A new survey also brings a new stamp.
        result = self.read(board=board)
        self.assertEqual((result["surveyed"], result["lastSurvey"]), (10600, 10600))

    def test_counts_with_and_without_docked_ships_are_never_compared(self):
        self.survey(100, 200, Reef={"argon/s/fight": 15})
        self.survey(6900, 7000, docked=True, Reef={"argon/s/fight": 90})
        result = self.read(hours=2)
        self.assertTrue(result["fleet"]["docked"])
        self.assertIsNone(result["compared"])
        self.assertIsNone(result["powers"]["argon"]["earlier"])
        self.assertIsNone(result["fleetTrend"])

    def test_one_hour_is_too_short_to_compare_fleets(self):
        for t in range(200, 7201, 500):
            self.survey(t - 90, t, docked=True, Reef={"argon/s/fight": 15})
        result = self.read(hours=1)
        self.assertEqual((result["surveyed"], result["compared"], result["fleetTrend"]), (7200, None, None))
        self.assertEqual(self.read(hours=2)["compared"], 200)

    def test_a_fleet_line_needs_two_hours_of_surveys_with_docked_ships(self):
        board = strategy.Board()
        self.survey(100, 200, Reef={"argon/s/fight": 5})  # Without docked ships.
        for t in range(1200, 7201, 600):
            self.survey(t - 90, t, docked=t != 4200, Reef={"argon/s/fight": 15})
        self.assertIsNone(self.read(8, board=board)["fleetTrend"])
        self.desk.frame["time"] = 9000
        for t in (8400, 9000):
            self.survey(t - 90, t, docked=True, Reef={"argon/s/fight": 12, "argon/l/auxiliary": 1, "argon/s/trade": 9, "xenon/xl/fight": t == 9000})
        self.n += 1
        with mock.patch.object(collection, "survey", wraps=collection.survey) as unpack:
            trend = self.read(8, board=board)["fleetTrend"]
            self.assertEqual(unpack.call_count, 2)  # Each survey is unpacked once.
            result = self.read(2, board=board)
            self.assertEqual(unpack.call_count, 2)
        # 1,200 seconds without a survey break the line.
        self.assertEqual(trend["times"][:2] + trend["times"][-4:], [1200, 1800, 7200, 7800, 8400, 9000])
        self.assertEqual(trend["values"]["argon"][-4:], [15, None, 13, 13])
        # So does a survey that did not count docked ships, or only in some sectors.
        self.assertIsNone(trend["values"]["argon"][trend["times"].index(4200)])
        self.assertFalse(strategy._docked({"a": dict(docked=True), "b": {}}))
        # A complete survey that missed a faction is a reading of zero.
        self.assertEqual(trend["values"]["xenon"][-4:], [0, None, 0, 1])
        self.assertEqual(result["fleetTrend"]["times"][0], 1800)
        self.assertEqual(result["fleetTrend"]["values"]["argon"][-1], sum(result["powers"]["argon"]["combat"]))
        # The profile only gets its own line.
        self.assertEqual(list(strategy.view(result, "profile", "xenon")["fleetTrend"]["values"]), ["xenon"])
        self.assertEqual(set(result["fleetTrend"]["values"]), {"argon", "xenon"})

    def test_a_shortage_line_ends_at_the_total_on_the_page(self):
        def record(t, ready=True, **totals):
            self.db.execute("INSERT INTO operator_history VALUES(?,?,?)", (self.run_id, t, json.dumps(totals) if ready else None))
        record(3300, argon=9)
        record(6300, argon=0, teladi=7 * M)
        record(6600, ready=False)
        record(6900, argon=2 * M, teladi=0)
        self.shortage("AAA-1", 5 * M, owner="argon")
        self.shortage("AAA-2", 50_000, owner="argon", sector="Edge")
        trend = self.read()["shortTrend"]
        self.assertEqual(trend, dict(times=[6300, 6600, 6900], values=dict(argon=[0, None, 2 * M], teladi=[7 * M, None, 0])))
        # The live total only counts once every station was read since the save was loaded.
        with mock.patch.object(Newsroom, "stock_ready", True):
            result = self.read()
        self.assertEqual(result["shortTrend"]["times"][-1], 7200)
        self.assertEqual(result["shortTrend"]["values"]["argon"][-1], result["powers"]["argon"]["short"]["credits"])
        self.assertEqual(result["shortTrend"]["values"]["teladi"][-1], 0)

    def test_a_line_breaks_when_nobody_was_counted_or_a_faction_was_unknown(self):
        self.assertIsNone(strategy.series([], 0))
        self.assertIsNone(strategy.series([(300, dict(argon=1)), (600, None)], 0))
        points = [(300, dict(argon=1)), (600, dict(argon=2, boron=0)), (900, dict(argon=0, boron=3, ownerless=5))]
        self.assertEqual(strategy.series(points, 0), dict(times=[300, 600, 900], values=dict(argon=[1, 2, 0], boron=[None, 0, 3])))
        self.assertEqual(strategy.series(points, 600)["times"], [600, 900])
        self.assertEqual(strategy.series([(300, dict(argon=1)), (1500, dict(argon=2))], 0)["values"], dict(argon=[1, None, 2]))

    def test_late_save_match_refreshes_census_without_a_new_sweep(self):
        board = strategy.Board()
        self.assertIsNone(self.read(board=board)["fleet"])
        for t in (6600, 7100):
            collection._store(self.db, "before", "fleet", t-50, t,
                              {"reef": dict(name="Reef", time=t, counts={"argon/s/fight": 15})})
        self.db.execute("INSERT INTO collection_parents VALUES(?,?)", (self.run_id, json.dumps([["before", 7000]])))
        self.assertEqual(self.read(board=board)["surveyed"], 6600)

    def test_sector_gaps_follow_station_operator_and_count_distinct_stations(self):
        self.shortage("AAA-1", 2 * M, owner="argon")
        self.shortage("AAA-1", 50_000, owner="argon", ware="ice")
        self.shortage("AAA-2", 3 * M, owner="teladi")
        self.shortage("AAA-3", M, owner="teladi", sector="Edge")
        result = strategy.view(self.read(), "economies")
        self.assertEqual(result["gaps"]["Reef"], [5 * M + 50_000, 2])
        self.assertEqual(result["gapsByOwner"]["argon"], {"Reef": [2 * M + 50_000, 1]})
        self.assertEqual(result["gapsByOwner"]["teladi"], {"Reef": [3 * M, 1], "Edge": [M, 1]})

    def test_opportunities_keep_missing_ratings_apart_from_low_risk(self):
        self.shortage("AAA-1", 5 * M)
        self.shortage("AAA-2", 2 * M, sector="Edge", owner="argon")
        self.shortage("AAA-3", 50_000, sector="Edge")
        self.shortage("AAA-4", 9 * M, active=False)
        self.shortage("AAA-5", 9 * M, seen=7200 - economy.STOCK_AGE - 1)
        result = self.read(ratings={"Edge": 0.4}, groups=[("Reef", 2), ("Reef", 1)], foes={"xenon": "all"})
        self.assertEqual([(n["code"], n["risk"], n["lost"]) for n in result["needs"]], [("AAA-1", None, 3), ("AAA-2", 0.4, 0)])
        self.assertEqual(result["gaps"], {"Reef": [5 * M, 1], "Edge": [2 * M + 50_000, 2]})
        self.assertEqual(result["powers"]["teladi"]["short"], dict(stations=2, credits=5 * M + 50_000, wares=[("Ore", 5 * M + 50_000)]))
        self.assertTrue(result["rated"])
        self.assertEqual((result["foes"], result["standings"]), ({"xenon": "all"}, 7000))

    def test_each_page_gets_its_own_parts_only(self):
        result = self.read()
        parts = {part for own in strategy.PARTS.values() for part in own}
        for page, own in strategy.PARTS.items():
            sent = strategy.view(result, page)
            self.assertEqual(sent["page"], page)
            self.assertEqual(parts & sent.keys(), set(own))
            self.assertIn("powers", sent)
            json.dumps(sent)

    def test_reports_reach_factions_without_a_channel(self):
        story = dict(id=1, title="A", time=7000, tag="Losses", channels=["argon"], location="Reef",
                     facts=dict(byOwner={"khaak": 3}, attacker="scaleplate", victim=None, credits=5, note="x"))
        self.assertEqual(strategy.parties(story), {"argon", "khaak", "scaleplate"})
        found, = strategy.stories([story], "khaak", 0, 7200)
        self.assertEqual(found["facts"], dict(credits=5))
        self.assertEqual(strategy.stories([story], "khaak", 7100, 7200), [])
        self.assertEqual(strategy.stories([story], "xenon", 0, 7200), [])

    def test_invasion_reports_reach_every_faction_that_lost_ships(self):
        report = dict(id=2, title="Pulls back", time=7000, tag="Intel", channels=["boron"], location="Reef",
                      facts=dict(attacker="boron", shipsDestroyedByOwner={"scaleplate": 2}, sectorOwner="teladi"))
        self.assertEqual(len(strategy.stories([report], "scaleplate", 0, 7200)), 1)
        # Where it happened does not make it news about that faction.
        self.assertEqual(strategy.stories([report], "teladi", 0, 7200), [])

    def test_construction_in_another_factions_sector_reaches_the_station_owner(self):
        story = dict(id=2, title="New factory", time=7000, tag="Construction", channels=[],
                     facts=dict(owner="ministry", sectorOwner="teladi", asset="station"))
        self.assertEqual([s["id"] for s in strategy.stories([story], "ministry", 0, 7200)], [2])
        self.assertEqual(strategy.stories([story], "teladi", 0, 7200), [])


class PageRequestTests(unittest.TestCase):
    BASE = "/snapshot?hours=1&view=front&channel="

    def test_only_a_profile_names_a_faction(self):
        self.assertEqual(server.requested(self.BASE + "&page=wars")[-1], "wars")
        self.assertEqual(server.requested(self.BASE + "&page=profile&faction=khaak")[-2:], ("profile", "khaak"))
        for bad in ("&page=profile", "&page=wars&faction=khaak", "&page=unknown", "&faction=khaak",
                    "&page=profile&faction=" + "x" * 41, "&page=profile&faction=é"):
            self.assertIsNone(server.requested(self.BASE + bad), bad)

    def test_the_figures_are_only_worked_out_for_an_open_page(self):
        desk = Newsroom(":memory:")
        self.addCleanup(desk.db.close)
        desk.observe(sample(3600))
        with server.Companion(desk, address=("127.0.0.1", 0)) as companion, \
                mock.patch("server.snapshot", return_value=None), \
                mock.patch.object(companion.strategies, "read", wraps=companion.strategies.read) as read:
            desk.frame["published"] = 0
            companion.wake()
            companion.service_actions()
            args = server.requested(self.BASE + "&page=strength")
            self.assertNotIn("strategy", json.loads(companion.response(*args)))
            read.assert_not_called()
            companion.last_page, companion.next_sample = companion.last_read, 0
            companion.service_actions()
            read.assert_called_once()
            asked = json.loads(companion.response(*args))
            self.assertEqual(asked["strategy"]["page"], "strength")
            self.assertNotIn("strategy", asked["war"])
            self.assertNotIn("strategy", json.loads(companion.response(1, "front", "")))
            person = json.loads(companion.response(*server.requested(self.BASE + "&page=profile&faction=khaak")))
            self.assertEqual((person["profile"], person["profileReports"]), ("khaak", []))
            self.assertEqual(person["strategy"]["wars"], [])


if __name__ == "__main__":
    unittest.main()
