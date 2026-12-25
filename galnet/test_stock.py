import json
import unittest

import rewrite
from newsroom import Newsroom
from test_incidents import shortage
from test_newsroom import sample


def stock(seq, time, code, target=10000, current=2000, incoming=0, price=1000, sector="Reef"):
    credits = max(0, target - current - incoming) * price
    return dict(shortage(seq, time, code, sector=sector, credits=credits), target=target,
                current=current, incoming=incoming, unitPrice=price)


class StockTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:", model="test")
        self.addCleanup(self.desk.db.close)

    def send(self, t, *events):
        self.assertTrue(self.desk.observe(dict(sample(t), stockReadings=True, incidents=list(events))))
        return [a for a in self.desk.edition()["news"] if a["tag"] == "Shortage"]

    def readings(self):
        return [json.loads(row[0]) for row in self.desk.db.execute(
            "SELECT after_value FROM events WHERE kind='shortage' ORDER BY id")]

    def test_covered_and_overbooked_stations_are_recorded_but_never_published(self):
        self.send(10, *(stock(i, 10, str(i), incoming=7999+i) for i in range(1, 6)))
        self.assertFalse(self.send(60))
        self.assertEqual([(e["incoming"], e["credits"], e["uncovered"]) for e in self.readings()],
                         [(8000+i, 0, 0) for i in range(5)])

    def test_reservations_clear_previous_evidence_and_reset_persistence(self):
        self.send(10, stock(1, 10, "A"), stock(2, 10, "B"))
        self.send(25, stock(3, 25, "A", incoming=8000))
        self.assertFalse(self.send(60))  # B alone doesn't qualify.
        self.send(65, stock(4, 65, "B", incoming=8000))
        self.send(75, stock(5, 75, "A", incoming=6000))
        self.assertFalse(self.send(120))  # The gap at A closed between checks.
        self.send(135, stock(6, 135, "A", incoming=6000))
        item, = self.send(180)
        self.assertEqual(item["facts"]["seconds"], 60)
        self.assertEqual(item["facts"]["credits"], 2_000_000)
        self.assertEqual(item["importance"], "Notable")

    def test_same_credits_different_stock_and_quick_cancellation(self):
        self.send(10, stock(1, 10, "A", incoming=7500))
        self.send(11, stock(2, 11, "A", incoming=7500))
        self.send(12, stock(3, 12, "A", current=3000, incoming=6500))
        self.send(13, stock(4, 13, "A", incoming=8000))
        self.send(14, stock(5, 14, "A", incoming=7500))
        self.assertEqual([(e["target"], e["current"], e["incoming"], e["uncovered"]) for e in self.readings()],
                         [(10000, 2000, 7500, 500), (10000, 3000, 6500, 500),
                          (10000, 2000, 8000, 0), (10000, 2000, 7500, 500)])

    def test_ranking_and_ai_use_latest_uncovered_stock_per_station(self):
        self.send(1, stock(1, 1, "A"), stock(2, 1, "B", incoming=7500),
                  dict(stock(3, 1, "C", target=4000, sector="Void"), owner="boron"),
                  dict(stock(4, 1, "D", target=3500, sector="Void", incoming=1000), owner="boron"),
                  stock(5, 1, "E", sector="Void", incoming=20000))
        self.send(30, stock(6, 30, "A", incoming=7500))
        item, = self.send(60)
        self.assertEqual(item["location"], "Void")
        self.assertEqual(item["importance"], "Notable")
        self.assertEqual(item["facts"]["stations"], 2)
        self.assertIn("2.5 million Cr", item["body"])
        row = self.desk.db.execute("SELECT * FROM articles WHERE id=?", (item["id"],)).fetchone()
        packet = rewrite.context(self.desk.db, row)
        facts = packet["current"]["facts"]
        self.assertEqual([facts[k] for k in ("target", "current", "incoming", "uncovered", "credits")],
                         [7500, 4000, 1000, 2500, 2500000])
        edited = dict(title=item["title"], body=item["body"])
        self.assertEqual(rewrite.checked(edited, packet), edited)
        with self.assertRaisesRegex(ValueError, "uncovered"):
            rewrite.checked(dict(edited, body="The estimated cost is 2,500,000 Cr."), packet)

    def test_incomplete_or_inconsistent_measurements_do_not_fall_back_to_legacy(self):
        self.send(10, shortage(1, 10, "A"), dict(stock(2, 10, "B"), incoming=-1),
                  dict(stock(3, 10, "C"), incoming=True), dict(stock(4, 10, "D"), credits=1234),
                  dict(shortage(5, 10, "E"), target=10000))
        self.assertEqual(self.readings(), [])
