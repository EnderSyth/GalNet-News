import unittest

import collection
import frontpage
import raids
import risk
import war
from newsroom import FACTIONS, Newsroom
from test_newsroom import sample

NAMES = {key: name for key, (_, name) in FACTIONS.items()}
HOUR = 3600
END = 5 * HOUR
# Real neighbors, since moves follow the game's own map.
HOME = "The Void"


class RaidTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db = self.desk.db
        self.desk.observe(sample(END))
        self.run_id = self.desk.run
        self.near = raids.gamedata.near(HOME)[0]
        self.n = 0

    def lose(self, sector, *times, owner="teladi", other="scaleplate"):
        for t in times:
            self.n += 1
            war.log(self.db, self.run_id, dict(kind="loss", asset="ship", time=t, code=f"AAA-{self.n}", owner=owner,
                    other=other, sector=sector, credits=1000, name="TEL Tern", purpose="trade", shipClass="ship_m"))

    def survey(self, start, **sectors):
        rows = {f"{name}_macro": dict(name=name, time=start, counts={"teladi/m/trade": n}) for name, n in sectors.items()}
        collection._store(self.db, self.run_id, "fleet", start, start + 60, rows)

    def stories(self, clock=END):
        return [story for _, story in raids.reports(self.db, self.run_id, clock, NAMES)]

    def shift(self, last=END - 30):
        self.lose("Elsewhere", 100)
        self.lose(HOME, END - 9000, END - 8000, END - 7000)
        self.lose(self.near, END - 1500, END - 900, last)

    def test_a_move_to_a_neighbor_is_one_story(self):
        self.shift()
        story, = self.stories()
        self.assertEqual(story["title"], f"Scale Plate raids shift from {HOME} to {self.near}")
        self.assertIn("one jump away", story["body"])
        self.assertIn("none there since", story["body"])
        self.assertEqual(story["facts"]["lossesByOwner"], {"teladi": {"ships": 3, "stations": 0}})
        self.desk._store(self.run_id, story, 0)
        self.assertEqual(self.stories(), [])
        item = next(n for n in self.desk.edition()["news"] if n["tag"] == "Shipping")
        self.assertEqual(item["importance"], "Notable")
        self.assertIn(item, frontpage.select(self.desk.edition()["news"], END, 2, "front", ""))
        self.assertEqual(len(risk.stories(self.desk.edition()["news"], 0, END)), 1)

    def test_continued_attacks_at_the_old_end_are_not_a_move(self):
        self.shift()
        self.lose(HOME, END - 600)
        self.assertEqual(self.stories(), [])

    def test_earlier_attacks_at_the_new_end_are_not_a_move(self):
        self.shift()
        self.lose(self.near, END - 5000)
        self.assertEqual(self.stories(), [])

    def test_a_short_record_or_another_attacker_is_not_a_move(self):
        self.lose(HOME, END - 9000, END - 8000, END - 7000)
        self.lose(self.near, END - 1500, END - 900, END - 30)
        self.assertEqual(self.stories(), [])
        self.lose("Elsewhere", 100)
        self.assertEqual(len(self.stories()), 1)
        self.db.execute("UPDATE war_log SET other='xenon' WHERE sector=?", (HOME,))
        self.assertEqual(self.stories(), [])

    def blockade(self, now=5, rest=100, usual=30):
        for i, start in enumerate(range(END - 9000, END - 120, 300)):
            quiet = start > END - 5000
            self.survey(start, Hub=now if quiet else usual, Rest=rest if quiet else 100)
        self.lose("Hub", END - 6000, END - 5800, END - 5600, other="xenon")

    def test_deserted_after_attacks(self):
        self.blockade()
        story, = self.stories()
        self.assertEqual(story["title"], "Traffic in Hub falls 80% after Xenon attacks")
        self.assertIn("About 30 civilian ships at a time", story["body"])
        self.assertIn("The last three surveys found about 5", story["body"])
        self.desk._store(self.run_id, story, 0)
        self.assertEqual(self.stories(), [])

    def test_ordinary_swings_quiet_sectors_and_a_quiet_galaxy_are_not_blockades(self):
        for case in (dict(now=20), dict(usual=6, now=0), dict(now=14, rest=20)):
            with self.subTest(case):
                self.db.execute("DELETE FROM collection_history")
                self.db.execute("DELETE FROM war_log")
                self.blockade(**case)
                self.assertEqual(self.stories(), [])

    def test_a_drop_without_losses_is_not_blamed_on_anyone(self):
        self.blockade()
        self.db.execute("DELETE FROM war_log WHERE code='AAA-3'")
        self.assertEqual(self.stories(), [])


if __name__ == "__main__":
    unittest.main()
