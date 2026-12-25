import json
import unittest

from figures import money, present, rounded, units
from newsroom import Newsroom
from test_newsroom import sample
from test_stock import stock
import rewrite


class FigureTests(unittest.TestCase):
    def test_floor_at_every_magnitude(self):
        for value, expected in [(0,0), (73,73), (99,99), (101,100), (104,100), (105,105),
                                (999,995), (1258,1250), (2873,2850), (58963,58500),
                                (178050,175000), (9232517,9200000), (37212450,37000000),
                                (174343680,170000000), (999999999,995000000)]:
            self.assertEqual(rounded(value), expected)
            self.assertEqual(rounded(expected), expected)
        self.assertEqual(units(58963), "58,500")
        self.assertEqual(money(2090000), "2.05 million Cr")
        self.assertEqual(money(634327, compact=True), "630K Cr")
        self.assertEqual(money(999999, compact=True), "995K Cr")
        self.assertEqual(money(1478999999, compact=True), "1.45B Cr")

    def test_archived_copy_uses_exact_facts_and_keeps_identifiers(self):
        story = dict(tag="Shortage", facts=dict(credits=2090000, current=2873, incoming=1258,
                                               target=14131, uncovered=10000),
                     body="ERJ-724 has 2,873 units in stock and 1,258 reserved for delivery. "
                          "Reaching the target of 14,131 units still requires 10,000 more, "
                          "worth an estimated 2.1 million Cr.")
        original = json.dumps(story)
        item = present(json.loads(original))
        self.assertEqual(item["creditLabel"], "2.05M Cr")
        self.assertIn("ERJ-724 has 2,850 units", item["body"])
        self.assertIn("1,250 reserved", item["body"])
        self.assertIn("2.05 million Cr", item["body"])
        self.assertNotIn("14,131", item["body"])
        self.assertEqual(item["facts"], story["facts"])
        self.assertEqual(present(dict(story, sourceKey="game"))["body"], story["body"])

    def test_display_is_independent_of_ranking_and_ai_validation(self):
        desk = Newsroom(":memory:")
        self.addCleanup(desk.db.close)
        events = [stock(1,10,"A",target=10000,current=1211,incoming=444,price=209),
                  stock(2,10,"B",target=10000,current=1312,incoming=444,price=209)]
        desk.observe(dict(sample(10), incidents=events, stockReadings=True))
        desk.observe(sample(60))
        item = desk.edition()["news"][0]
        self.assertEqual(item["facts"]["uncovered"],16589)
        self.assertEqual(item["facts"]["credits"],16589*209)
        self.assertEqual(item["creditLabel"], "3.45M Cr")
        self.assertIn("16,500 units",item["body"])
        row = desk.db.execute("SELECT * FROM articles WHERE id=?", (item["id"],)).fetchone()
        packet = rewrite.context(desk.db,row)
        original = dict(title=item["title"],body=item["body"])
        self.assertEqual(rewrite.checked(original,packet),original)
        with self.assertRaises(ValueError):
            rewrite.checked(dict(original,body=item["body"].replace("16,500","16,600")),packet)
