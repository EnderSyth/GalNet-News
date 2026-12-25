"""A chart sample is comparable only to the profile at the same game time."""
import json
import unittest

import collection
import economy
from newsroom import Newsroom
from test_newsroom import sample
from test_stock import stock


class OperatorHistoryTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.db = self.desk.db
        self.addCleanup(self.db.close)

    def observe(self, t, *events, session="a", complete=True, resumed=False):
        frame = dict(sample(t, session=session), stockReadings=True, watching=True, incidents=list(events))
        if complete:
            frame["assets"] = {"Reef": [2, 1]}
        self.assertTrue(self.desk.observe(frame, resumed=resumed))

    def history(self, start=0, end=100000):
        return economy.operator_history(self.db, self.desk.run, start, end)

    def test_profile_includes_small_player_and_foreign_operated_stations(self):
        self.observe(245, dict(stock(1, 245, "A"), sectorOwner="teladi"),
                     dict(stock(2, 245, "B", target=2050), owner="argon", sectorOwner="teladi"),
                     dict(stock(3, 245, "C", sector="Port"), owner="player", sectorOwner="boron"),
                     dict(stock(4, 245, "D", sector="Yard"), owner="pioneers", sectorOwner="terran", flagged=False))
        self.observe(300)
        point, = self.history()
        self.assertEqual(point, (300, dict(argon=8_050_000, boron=0, teladi=0, terran=0, player=8_000_000, pioneers=0)))
        self.assertEqual(economy.operator_stamp(self.db, self.desk.run), 300)
        readings = economy.shortages(self.db, self.desk.run, 300)
        self.assertEqual([e["code"] for e in readings], ["A", "C", "B"])
        for owner, total in point[1].items():
            self.assertEqual(sum(e["credits"] for e in readings if e["owner"] == owner), total)
        territory = self.db.execute("SELECT sample FROM economic_history WHERE region='territory/teladi'").fetchone()
        self.assertEqual(json.loads(territory[0])["credits"], 8_050_000)

    def test_loading_at_1725_creates_break_instead_of_false_recovery(self):
        self.observe(62390, stock(1, 62390, "A", target=195200))
        self.observe(62400)
        self.desk.remember_save(self.desk.run, "at1720", 62400)
        self.observe(62700)  # The old future must not fill a gap in the new timeline.
        self.observe(62690, stock(1, 62690, "B", target=2200), session="load", complete=False)
        self.desk.restore_save(self.desk.run, "at1720", 62400)
        self.observe(62700, session="load", complete=False)
        self.assertFalse(self.desk.stock_ready)
        self.observe(62985, stock(2, 62985, "B", target=197600), session="load")
        self.observe(63000, session="load")
        self.assertEqual([(t, v and v["argon"]) for t, v in self.history()],
                         [(62400, 193_200_000), (62700, None), (63000, 195_600_000)])
        self.assertEqual(self.history(62401, 62999), [(62700, None)])

    def test_open_needs_return_with_the_save_until_the_bridge_visits_again(self):
        self.observe(62390, stock(1, 62390, "A"), stock(2, 62390, "B"), stock(3, 62390, "C", incoming=8000))
        self.observe(62400)
        self.observe(62401, stock(4, 62401, "D"))
        self.observe(62460)
        self.desk.remember_save(self.desk.run, "point", 62400)
        self.observe(62402, stock(1, 62402, "B", target=2500), session="load", complete=False)
        self.observe(62460, session="load", complete=False)
        self.desk.restore_save(self.desk.run, "point", 62400)
        needs = lambda end: [(e["code"], e["credits"], e["time"]) for e in economy.shortages(self.db, self.desk.run, end)]
        # D came after the save, C was covered and B has a newer reading.
        self.assertEqual(needs(62460), [("A", 8_000_000, 62390), ("B", 500_000, 62402)])
        self.assertFalse(self.desk.stock_ready)  # The chart still waits for a complete pass.
        self.observe(62520, stock(2, 62519, "A", incoming=8000), session="load", complete=False)
        self.observe(62580, session="load", complete=False)
        self.assertEqual(needs(62580), [("B", 500_000, 62402)])
        self.assertEqual(needs(62402 + economy.STOCK_AGE + 1), [])

    def test_active_and_cleared_stock_share_the_profile_freshness_limit(self):
        self.observe(10, stock(1, 10, "A"))
        self.observe(300)
        self.observe(590, dict(stock(2, 590, "B"), owner="ministry"))
        self.observe(600)
        self.assertEqual(self.history()[-1][1]["argon"], 8_000_000)
        self.observe(880, dict(stock(3, 880, "A"), flagged=False))
        self.observe(900)
        self.assertEqual(self.history()[-1][1]["argon"], 0)
        self.observe(1200)
        self.assertEqual(self.history()[-1], (1200, None))  # No new readings at all.
        self.assertFalse(self.desk.stock_ready)
        self.observe(1499, stock(4, 1499, "C"))
        self.observe(1500)
        self.assertTrue(self.desk.stock_ready)
        self.assertNotIn("ministry", self.history()[-1][1])

    def test_dropped_incident_needs_a_new_complete_pass_even_with_assets(self):
        self.observe(210, stock(1, 210, "A"))
        self.observe(280, stock(3, 280, "B"))
        collection._store(self.db, self.desk.run, "fleet", 250, 290, {})
        self.observe(300)
        self.assertEqual(self.history(), [(300, None)])
        collection._store(self.db, self.desk.run, "fleet", 310, 480, {"sector": {"counts": {}}})
        self.observe(490, stock(4, 490, "A"))
        self.observe(600)
        self.assertEqual(self.history()[-1][1]["argon"], 16_000_000)

    def test_reload_and_late_assets_do_not_certify_a_previous_minute(self):
        self.observe(235, stock(1, 235, "A"))
        self.observe(300)
        self.observe(550, stock(1, 550, "B"), session="ui", complete=False, resumed=True)
        self.assertFalse(self.desk.stock_ready)
        self.observe(601, session="ui")
        self.assertEqual(self.history()[-1], (600, None))
        self.assertFalse(self.desk.stock_ready)
        self.observe(660, session="ui")
        self.assertTrue(self.desk.stock_ready)

    def test_live_endpoint_waits_for_last_station_in_completed_scan(self):
        self.observe(202, stock(1, 202, "A"), complete=False)
        self.observe(241, complete=False)
        self.observe(254, stock(2, 254, "B"))
        self.assertFalse(self.desk.stock_ready)
        self.observe(301)
        self.assertTrue(self.desk.stock_ready)
        self.assertEqual(self.history()[0][1]["argon"], 16_000_000)

    def test_timeline_boundaries_holes_and_no_regional_backfill(self):
        self.observe(601)
        run = self.desk.run
        self.assertIsNone(economy.operator_stamp(self.db, run))
        self.db.execute("INSERT INTO economic_history VALUES(?,300,300,'territory/argon','ore','{}')", (run,))
        self.assertEqual(self.history(), [])
        sources = [["previous", 925], ["first", 301]]
        self.db.execute("INSERT INTO collection_parents VALUES(?,?)", (run, json.dumps(sources)))
        self.db.executemany("INSERT INTO operator_history VALUES(?,?,?)",
                            [(s, t, json.dumps(dict(argon=val))) for s, t, val in
                             [("first", 300, 1), ("first", 600, 99), ("previous", 900, 2),
                              ("previous", 1200, 99), (run, 1200, 3), ("other", 600, 99)]])
        self.assertEqual(self.history(300, 1201),
                         [(300, {"argon": 1}), (600, None), (900, {"argon": 2}), (1200, {"argon": 3})])
        self.assertEqual(self.history(901, 1199), [])

    def test_retention_and_repeat_sampling(self):
        self.observe(1)
        run = self.desk.run
        economy.record_operators(self.db, run, 300, False, ())
        economy.record_operators(self.db, run, 300, False, ())
        self.assertEqual(self.history(), [(300, None)])
        economy.record_operators(self.db, run, economy.DAY + 300, False, ())
        self.assertEqual(self.history(), [(economy.DAY + 300, None)])
        self.db.executemany("INSERT INTO operator_history VALUES('abandoned',?,NULL)", [(i,) for i in range(6001)])
        self.desk.prune(0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM operator_history").fetchone()[0], 6000)
