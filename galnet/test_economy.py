import unittest
import json
import economy
from newsroom import Newsroom
from test_stock import stock
from test_newsroom import sample


class TrendTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.seq = 0

    def send(self, t, *items):
        batch = []
        for item in items:
            self.seq += 1
            batch.append(dict(item, seq=self.seq, time=t))
        self.desk.observe(dict(sample(t), incidents=batch, stockReadings=True, watching=True))
        return [n for n in self.desk.edition()["news"] if n["tag"] == "Shortage"]

    def test_crisis_operators_active_gap_and_recovery(self):
        series = [dict(stock(0, 0, str(i), target=30000, sector=f"S{i}"),
                       owner="pioneers" if i else "terran") for i in range(4)]
        self.send(10, *series)
        first, = self.send(60)
        self.assertEqual(first["importance"], "Major")
        self.assertEqual(first["facts"]["credits"], 112_000_000)
        self.assertIn("Segaris Pioneers", first["body"])
        self.assertEqual(first["facts"]["operators"], ["pioneers", "terran"])
        # Silence and a partial recovery do not establish a regional recovery.
        self.send(420)
        covered = [dict(e, incoming=28000, credits=0) for e in series]
        self.send(430, *covered[:3])
        self.assertEqual(self.send(480), [first])
        self.send(490, covered[-1])
        recovery, = self.send(540)
        self.assertEqual(recovery["id"], first["id"])
        self.assertTrue(recovery["facts"]["recovered"])
        self.assertEqual(recovery["facts"]["previousCredits"], 112_000_000)

    def test_small_regional_gap_is_still_measured_and_can_become_news(self):
        def sample_sites(target):
            return [dict(stock(0, 0, code, target=target, sector=code), sectorOwner="teladi",
                         stationName="ARG Factory", name="Medical Supplies") for code in ("Reef", "Void")]
        self.send(10, *sample_sites(4000))
        self.assertFalse(self.send(60))
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM stock_latest").fetchone()[0], 2)
        self.send(70, *sample_sites(4500))
        item, = self.send(120)
        self.assertEqual(item["title"], "2 stations short of Medical Supplies in 2 Teladi sectors")
        self.assertEqual(item["facts"]["credits"], 5_000_000)
        self.assertIn(item["location"], ("Reef", "Void"))
        self.assertEqual(item["facts"]["operators"], ["argon"])

    def test_local_floor_exempts_recoveries_and_player_stations(self):
        gap = dict(trend="emerging", credits=1_999_999, uncovered=1, sectors=["Reef"])
        self.assertTrue(economy.minor_gap(gap))
        self.assertFalse(economy.minor_gap(dict(gap, credits=2_000_000)))
        self.assertFalse(economy.minor_gap(dict(gap, operators=["player"])))
        self.assertFalse(economy.minor_gap(dict(gap, trend="recovered", credits=0)))

    def test_growth_after_discovery_and_later_spread(self):
        a = stock(0, 0, "A")
        b = stock(0, 0, "B")
        c = stock(0, 0, "C", sector="Void")
        self.send(10, a, b)
        initial, = self.send(60)
        self.send(120, a, b, c)
        self.assertEqual(self.send(180), [initial])
        self.send(280, a, b, c)
        self.send(430, stock(0,0,"A",target=30000), b, c)
        worse, = self.send(480)
        self.assertEqual(worse["facts"]["trend"], "worsened")
        self.assertEqual(worse["facts"]["previousCredits"], 24_000_000)
        self.send(740, stock(0,0,"A",target=30000), b, c, stock(0,0,"D",sector="Third"))
        spread, = self.send(780)
        self.assertEqual(spread["facts"]["trend"], "spread")
        self.assertEqual(spread["facts"]["stations"], 4)

    def test_retention_without_repeated_articles(self):
        a, b = stock(0,0,"A"), stock(0,0,"B")
        for t in range(1, 3700, 90):
            self.send(t, a, b)
        report, = self.send(3720)
        self.assertEqual(report["time"], 1)
        db = self.desk.db
        self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind='shortage'").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT count(*) FROM stock_latest").fetchone()[0], 2)
        history = db.execute("SELECT period,bucket,sample FROM economic_history").fetchall()
        self.assertEqual({h[0] for h in history}, {300,3600})
        self.assertTrue(all(json.loads(h[2])["credits"]==16_000_000 for h in history))

    def test_explicit_clear_below_target_and_region_isolation(self):
        a = dict(stock(0,0,"A"), sectorOwner="terran", stationName="Depot")
        b = dict(stock(0,0,"B"), sectorOwner="terran")
        remote = dict(stock(0,0,"C"), sectorOwner="boron")
        self.send(10, a,b,remote)
        start, = self.send(60)
        self.assertEqual(start["facts"]["stations"],2)
        self.send(90, dict(a,flagged=False),dict(b,flagged=False))
        end, = self.send(120)
        self.assertTrue(end["facts"]["recovered"])
        self.assertNotIn("Incoming orders",end["body"])
