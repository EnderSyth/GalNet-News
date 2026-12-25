import unittest

from newsroom import Newsroom, FACTIONS
from test_newsroom import sample
import rewrite


def change(seq, stamp, old, new, sector="Reef", contested=False):
    def name(faction):
        return FACTIONS.get(faction, ("", "Free Families" if faction == "freesplit" else ""))[1]
    return dict(kind="control", code=sector.lower() + "_macro", sector=sector, time=stamp,
                previous=old, current=new, previousName=name(old), currentName=name(new),
                contested=contested, seq=seq)


class TerritoryTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.send(5)

    def send(self, t, *events, arg=8, bor=7):
        frame = dict(sample(t, count=arg), controlEvents=True, incidents=list(events))
        frame["factions"][1]["sectors"] = bor
        self.assertTrue(self.desk.observe(frame))
        return [a for a in self.desk.edition()["news"] if a["tag"] == "Territory"]

    def test_one_report_for_both_sides_even_when_count_ticks_arrive_separately(self):
        transfer = change(1, 22, "argon", "boron")
        self.send(20, arg=7)
        self.send(23, transfer, arg=7)
        self.send(25, transfer, arg=7, bor=8)
        story, = self.send(300, arg=7, bor=8)
        self.assertEqual(story["title"], "Boron takes control of Reef from Argon")
        self.assertEqual(story["channels"], ["argon", "boron"])
        self.assertEqual(story["importance"], "Major")
        self.assertEqual(story["facts"]["changes"], 1)
        self.assertEqual(story["facts"]["sectors"], {"argon": 7, "boron": 8})
        self.assertEqual(story["location"], "Reef")
        with self.assertRaises(ValueError):
            rewrite.checked(dict(title="Argon Federation takes Reef", body=story["body"]),
                            dict(current=story, earlier=[]))

    def test_equal_count_swap(self):
        self.send(20, change(1, 10, "argon", "boron"), change(2, 15, "boron", "argon", "Sol"))
        stories = self.send(300)
        self.assertEqual({n["location"]: n["facts"]["current"] for n in stories},
                         {"Sol": "argon", "Reef": "boron"})

    def test_unclaimed_contested_and_claim_by_unmonitored_faction(self):
        self.send(20, change(1, 10, "argon", "ownerless"),
                  change(2, 15, "boron", "ownerless", "Sol", True),
                  change(3, 18, "ownerless", "freesplit", "Edge", True))
        reports = {n["location"]: n for n in self.send(300)}
        self.assertIn("unclaimed", reports["Reef"]["title"])
        self.assertIn("No faction took over", reports["Reef"]["body"])
        self.assertIn("contested", reports["Sol"]["title"])
        self.assertEqual(reports["Edge"]["title"], "Free Families claims Edge")
        self.assertIn("remains contested", reports["Edge"]["body"])

    def test_intermediate_ownerless_and_reversal(self):
        self.send(25, change(1, 10, "argon", "ownerless"), change(2, 15, "ownerless", "boron"),
                  change(3, 17, "boron", "argon", "Sol"), change(4, 22, "argon", "boron", "Sol"))
        story, = self.send(300)
        self.assertEqual(story["facts"]["changes"], 2)
        self.assertEqual(story["location"], "Reef")
        self.assertEqual(story["facts"]["previous"], "argon")
        self.assertEqual(story["facts"]["current"], "boron")

    def test_no_guess_from_counts_or_malformed_event(self):
        self.send(15, dict(change(1, 10, "argon", "boron"), current=""), arg=7, bor=8)
        self.assertFalse(self.send(300, arg=7, bor=8))
        self.assertEqual(self.desk.edition()["factions"][1]["sectors"], 8)
