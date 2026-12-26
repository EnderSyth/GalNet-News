"""Evidence selection, publication boundaries and grounded copy checks."""
import json
import unittest

import evidence
import newsroom
import rewrite
from test_incidents import signal
from test_newsroom import sample


def story(tag, title, body, **facts):
    return dict(tag=tag, title=title, body=body, facts=facts, location="Reef", time=600,
                channels=["argon"], notes=[])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.desk = newsroom.Newsroom(":memory:", model="test")
        self.db = self.desk.db
        self.addCleanup(self.db.close)
        self.desk.observe(dict(sample(10), collection=dict(available=True, through=0)), now=10)

    def store(self, item, recorded=600, run=None):
        self.desk._store(run or self.desk.run, item, recorded)
        return self.db.execute("SELECT * FROM articles ORDER BY id DESC LIMIT 1").fetchone()

    def test_background_requires_same_campaign_and_both_clocks(self):
        old = story("Intel", "Orders", "Sent.", attacker="argon", topic="plan/reef")
        for title, t, stamp, location, owner in [
                ("Good", 500, 500, "Reef", "argon"), ("Future", 620, 500, "Reef", "argon"),
                ("Late", 500, 620, "Reef", "argon"), ("Elsewhere", 500, 500, "Void", "argon"),
                ("Unrelated", 500, 500, "Reef", "xenon")]:
            self.store(dict(old, title=title, time=t, location=location, facts=dict(attacker=owner)), stamp)
        self.store(dict(old, title="Different session", time=500), 500, "elsewhere")
        current = story("Contest", "Defence", "Argon sent ships.", parties=["argon"], start=400)
        packet = rewrite.context(self.db, self.store(current))
        self.assertEqual([h["title"] for h in packet["earlier"]], ["Good"])
        self.assertEqual(packet["observations"], [])
        packet["earlier"][0]["title"] = "90 ships"
        with self.assertRaisesRegex(ValueError, "unsupported number"):
            rewrite.checked(dict(title="Defence", body="Argon sent 90 ships."), packet)

    def test_dated_defences_are_observations_not_a_sum(self):
        orders = [dict(f="argon", against=["xenon"], first=t, ships=n, timed=timed)
                  for t, n, timed in [(121, 2, True), (62, 1, True), (1, 3, False), (601, 4, True)]]
        item = story("Contest", "Defence", "Argon defends Reef.", defences=orders)
        packet = rewrite.context(self.db, self.store(item))
        support = packet["support"]
        self.assertEqual([p[:5] for p in support], ["00:01", "00:02"])
        self.assertIn("one lead ship", support[0])
        self.assertIn("two lead ships", support[1])
        with self.assertRaisesRegex(ValueError, "assignment"):
            rewrite.checked(dict(title="Defence", body="Argon assigned two lead ships at 00:01."), packet)

    def test_stock_reading_requires_an_open_gap_nearby_at_publication(self):
        for t, recorded, sector, code, gap in [
                (60, 60, "Reef", "A", 1), (120, 120, "Reef", "B", 1),
                (180, 180, "Reef", "B", 0), (240, 240, "Void", "C", 1),
                (300, 700, "Reef", "D", 1), (660, 660, "Reef", "E", 1)]:
            event = dict(name="Hull Parts", sector=sector, code=code, other="hullparts", uncovered=gap, credits=100)
            self.db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,after_value,pending)
                VALUES(?,?,?,'shortage',?,?,0)""", (self.desk.run, recorded, t, code, json.dumps(event)))
        item = story("Trade", "Trade risk", "Traders lost.")
        item["notes"] = ["Stations within one jump are short of Hull Parts."]
        self.assertEqual(rewrite.context(self.db, self.store(item))["support"],
                         ["00:01 stock reading in Reef (within one jump): short of Hull Parts."])

    def test_factory_lines_match_completed_survey_station_owner_and_opening(self):
        event = dict(signal(1, 27, "built", 4158016, "AAA-123", asset="station"), name="ARG Factory")
        rows = ["factory|begin", "factory|AAA-123|argon|hullparts|run|2|",
                "factory|AAA-123|argon|water|paused|1|", "factory|AAA-456|argon|ice|run|1|",
                "factory|AAA-123|boron|energycells|run|1|", "factory|end"]
        self.desk.observe(dict(sample(40), incidents=[event], collection=dict(available=True, through=len(rows))),
                          samples=[(35, m) for m in rows])
        self.desk.observe(dict(sample(61), collection=dict(available=True, through=len(rows))))
        row = self.db.execute("SELECT * FROM articles WHERE original LIKE '%AAA-123%'").fetchone()
        p = rewrite.context(self.db, row)
        self.assertEqual(p["support"], ["00:00 factory survey: AAA-123 had a running Hull Parts line."])
        self.assertNotIn("AAA-456", json.dumps(evidence.model_packet(p)))
        with self.assertRaisesRegex(ValueError, "station product"):
            rewrite.checked(dict(title="New factory", body=p["current"]["body"] + " It makes Energy Cells."), p)
        lookup, run, facts = self.desk.collector.production, self.desk.run, p["current"]["facts"]
        self.assertFalse(lookup("different", facts, 61))
        self.assertFalse(lookup(run, facts, 34))
        facts["openings"][0]["time"] = 36
        self.assertFalse(lookup(run, facts, 61))
        self.desk.collector._factory(self.db, run, {}, 62, "gap")
        facts["openings"][0]["time"] = 27
        self.assertFalse(lookup(run, facts, 62))

    def test_worker_rechecks_model_and_never_publishes_a_late_edit(self):
        def switch(model, packet):
            self.db.execute("UPDATE articles SET model='different'")
            return dict(title="Survey", body="15 sectors")
        self.assertTrue(rewrite.rewrite_one(self.db, "test", switch))
        self.assertEqual(self.db.execute("SELECT status FROM articles").fetchone()[0], "pending")


class ValidationTests(unittest.TestCase):
    def check(self, item, title, body):
        return rewrite.checked(dict(title=title, body=body), dict(current=item, earlier=[]))

    def test_validation_details_are_separate_from_the_printable_reason(self):
        item = story("Construction", "Opening", "A station opened.")
        for text, reason, value in (("Cost 2 million Cr", "unsupported credit amount", "2000000"),
                                    ("At 15:21", "unsupported identifier or time", "15:21"),
                                    ("Lost 87 ships", "unsupported number", "87")):
            with self.subTest(text=text), self.assertRaises(rewrite.ValidationError) as raised:
                self.check(item, "Report", text)
            self.assertEqual(str(raised.exception), reason)
            self.assertEqual(raised.exception.details, {"unsupported": [value]})

    def test_codes_clocks_and_credit_denominations_are_atomic(self):
        item = story("Construction", "Opening", "A factory worth an estimated 4.15 million Cr.", credits=4158016)
        item["notes"] = ["ARG Factory (AAA-092) opened at 14:05."]
        body = "AAA-092 opened at 14:05 with an estimated value of 4,150,000 Cr."
        self.check(item, "New factory", body)
        for bad in ("BBB-092", "AAA-091", "092 factories", "14 ships", "14:14", "4.15 billion Cr",
                    "4,158,016 Cr", "451 freighters"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(item, "New factory", body + " " + bad)

    def test_war_totals_and_local_counts_are_bound_to_owners_and_sectors(self):
        def sides(a, b):
            return dict(argon=dict(ships=a), xenon=dict(ships=b))
        areas = {"Reef": dict(sides=sides(2, 74)), "Void": dict(sides=sides(12, 91))}
        item = story("War", "Losses", "Argon destroyed 165 Xenon ships and lost 14 across two sectors. "
                     "Losses were estimated at 200 million Cr.", sides=sides(14, 165),
                     breakdown=areas, credits=200000000)
        item["notes"] = ["In Reef the Xenon lost 74 ships and Argon lost two. In Void Argon lost 12 and Xenon 91."]
        body = item["body"] + " In Reef the Xenon lost 74 ships and Argon lost two."
        self.check(item, "Argon destroys 165 Xenon ships for 14 losses", body)
        for title in ("Xenon destroys 165 Argon ships for 14 losses", "Argon loses 165 ships",
                      "Xenon lost 165 ships in Reef", "In Void Xenon lost 74 ships", "In Reef Argon lost 74 ships"):
            with self.subTest(title=title), self.assertRaises(ValueError):
                self.check(item, title, body)
        with self.assertRaisesRegex(ValueError, "scope"):
            self.check(item, "Losses", body.replace(" across two sectors", ""))

    def test_battle_uses_destroyed_value_and_exact_period(self):
        item = story("Battle", "Fighting", "Seven targets hit. Two ships lost worth an estimated 2.7 million Cr.",
                     ships=2, credits=61911316, destroyedCredits=2721015, periodCredits=1207700)
        item["notes"] = ["Estimated losses since 21:35 are 1.2 million Cr.", "ITL-105 was worth 1.5 million Cr."]
        body = "Two ships lost, including ITL-105, worth 1.5 million Cr. Total estimated at 2.7 million Cr."
        self.check(item, "Fighting continues", body)
        for bad in ("Seven ships lost", "Losses in the past half hour", "Losses of 61.9 million Cr"):
            with self.assertRaises(ValueError):
                self.check(item, bad, body)
        with self.assertRaisesRegex(ValueError, "total"):
            self.check(item, "Fighting", body.replace("2.7", "1.2"))
        with self.assertRaisesRegex(ValueError, "combined"):
            self.check(item, "Fighting", "ITL-105 was worth 2.7 million Cr. Combined losses estimated at 1.5 million Cr.")
        self.check(item, "Fighting", body + " Losses since the last half-hour mark are included in the total.")

    def test_surveyed_wave_counts_do_not_cover_the_whole_battle(self):
        item = story("Losses", "Xenon losses reach 74 ships", "Two waves observed.",
                     public=dict(title="Losses"), lossesByOwner={"xenon": dict(ships=74)})
        with self.assertRaisesRegex(ValueError, "waves"):
            self.check(item, "Xenon lose 74 ships in two waves", item["body"])

    def test_cargo_is_a_lower_bound(self):
        item = story("Trade", "Lost cargo", "Recorded cargo worth at least 77,000 Cr.", cargoMinimum=77304)
        self.check(item, "Cargo losses", "Cargo worth at least 77,000 Cr.")
        with self.assertRaisesRegex(ValueError, "minimum"):
            self.check(item, "Cargo losses", "Cargo worth 77,000 Cr.")
