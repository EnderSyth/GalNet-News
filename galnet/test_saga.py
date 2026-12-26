"""A large battle told from its losses and the fleet surveys around it."""
import json
import unittest

import collection
import rewrite
import saga
import war
from newsroom import Newsroom
from test_newsroom import sample

SECTOR = "Pious Mists II"


class SagaTests(unittest.TestCase):
    player = None  # An organisation name puts the player in the place of the Holy Order.

    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.db, self.seq, self.shot = self.desk.db, 0, 1000
        self.frame(10, incidents=[], sectorOwners={SECTOR: "paranid"})

    def frame(self, t, **extra):
        self.shot += 1
        if self.player:
            extra["playerOrganization"] = self.player
        self.desk.observe(dict(sample(t, published=self.shot), watching=True, controlEvents=True, **extra), now=self.shot)

    def fleet(self, minute, order=0, paranid=0, capitals=0, sector=SECTOR):
        visitor = "player" if self.player else "holyorder"
        counts = {k: n for k, n in {f"{visitor}/s/fight": order - capitals, f"{visitor}/l/fight": capitals, "paranid/m/fight": paranid}.items() if n}
        collection._store(self.db, self.desk.run, "fleet", minute * 60 - 60, minute * 60,
                          {"a": dict(name=sector, time=minute * 60 - 5, counts=counts)})

    def loss(self, minute, owner, other=None, name=None, asset="ship", size="ship_s", credits=1_000_000):
        self.made = getattr(self, "made", 0) + 1
        other = other or {"paranid": "holyorder", "holyorder": "paranid"}[owner]
        if self.player:
            owner, other = ("player" if f == "holyorder" else f for f in (owner, other))
        return dict(kind="loss", time=minute * 60 + self.made / 1000, code=f"AAA-{self.made:03}", asset=asset, owner=owner, other=other,
                    sector=SECTOR, sectorOwner="paranid", credits=credits, name=name or "PAR Theseus Vanguard", **({"purpose": "fight", "shipClass": size} if asset == "ship" else {}))

    def play(self, *losses, end):
        """Feed the losses minute by minute, as the bridge does."""
        for self.seq, e in enumerate(sorted(losses, key=lambda e: e["time"]), 1):
            e["seq"] = self.seq
        for minute in range(1, end + 1):
            self.frame(minute * 60 + 59, incidents=[e for e in losses if e["time"] // 60 == minute])

    def battle(self, end=170, surveys=True):
        destroyer = dict(name="PAR Odysseus E", size="ship_l", credits=20_000_000)
        losses = [self.loss(m, "paranid" if m % 3 else "holyorder") for m in (*range(30, 56, 2), *range(56, 111, 4), *range(111, 131, 2), *range(136, 169, 4))]
        losses += [self.loss(43, "paranid", asset="station", name="PAR Paranid Defence Platform", credits=4_000_000),
                   self.loss(166, "paranid", asset="station", name="PAR Solar Power Plant I"),
                   *(self.loss(m, "paranid", **destroyer) for m in (112, 118, 126)),
                   *(self.loss(m, "holyorder", **destroyer) for m in (147, 152))]
        if surveys:
            for minute, order, paranid in ((20, 0, 30), (25, 0, 31), (30, 27, 34), (35, 59, 27), (45, 56, 22), (60, 50, 22), (65, 4, 25), (75, 0, 30),
                                           (90, 0, 37), (105, 0, 35), (110, 48, 31), (120, 28, 17), (130, 39, 12), (150, 38, 13), (165, 34, 16)):
                self.fleet(minute, order, paranid, min(order, 7))
        self.play(*losses, end=end)
        return self.report()

    def report(self):
        return next(n for i in self.desk.edition(8, 200)["news"] for n in (i, *i.get("dispatches", ())) if n["tag"] == "Losses")

    def test_two_waves_a_lull_and_a_counterstrike(self):
        story = self.battle()
        self.assertEqual(story["title"], "2nd Holy Order wave leaves Paranid outnumbered 2 to 1 in Pious Mists II")
        body = story["body"]
        self.assertIn("is wearing down the Paranid defenders", body)
        self.assertIn("had 34 warships there, against 16 from the Godrealm", body)
        self.assertIn("59 Holy Order warships, seven of them capital ships, faced 27 defenders", body)
        self.assertIn("They destroyed a defence platform, and by 01:04 only four were left.", body)
        self.assertIn("rebuilt its fleet from 25 warships to 37", body)
        self.assertIn("came back with 48 warships", body)
        self.assertIn("was down from 35 to 12, and had lost three destroyers.", body)
        self.assertIn("hit back, destroying two Holy Order destroyers at 02:27 and 02:32. It then lost a solar power plant.", body)
        self.assertLessEqual(len(body.split()), saga.WORDS)
        rows = [r["text"] for r in story["facts"]["timeline"]]
        self.assertEqual(rows[0], "First wave: 27 Holy Order warships against 34 defenders.")
        self.assertIn("Holy Order fleet down to four warships, against 25 defenders.", rows)
        self.assertIn("Paranid fleet back up to 37 warships.", rows)
        self.assertEqual(rows[-2:], ["34 Holy Order warships against 16 defenders.", "Paranid solar power plant destroyed."])
        times = [r["time"] for r in story["facts"]["timeline"]]
        self.assertEqual(times, sorted(times))
        self.assertLessEqual(len(rows), saga.ROWS)

    def test_the_total_covers_every_loss_in_the_period(self):
        story = self.battle()
        facts = story["facts"]
        ships = {f: n["ships"] for f, n in facts["lossesByOwner"].items()}
        self.assertIn(f"cost the Order {ships['holyorder']} ships and the Godrealm {ships['paranid']} ships and two stations", story["body"])
        self.assertIn(f"an estimated {saga.money(facts['destroyedCredits'])} in all.", story["body"])

    def test_identity_and_figures_stay_those_of_the_report(self):
        story = self.battle()
        raw = json.loads(self.db.execute("SELECT original FROM articles WHERE id=?", (story["id"],)).fetchone()[0])
        for key in ("topic", "start", "lastContact", "credits", "lossesByOwner", "angle", "headlineLossIds"):
            self.assertEqual(story["facts"][key], raw["facts"][key], key)
        self.assertEqual(story["time"], raw["time"])
        self.assertNotIn("recorded", story)

    def test_readers_without_intelligence_get_the_report_of_the_losses(self):
        story = self.battle()
        public = story["facts"]["public"]
        raw = json.loads(self.db.execute("SELECT original FROM articles WHERE id=?", (story["id"],)).fetchone()[0])
        self.assertEqual(public["body"], raw["body"])
        self.assertEqual(public["timeline"], raw["facts"]["timeline"])
        self.assertNotIn("survey", json.dumps(public))
        self.assertNotIn("warships there", json.dumps(public))

    def test_editor_uses_the_surveyed_copy_and_preserves_the_public_one(self):
        story = self.battle()
        key = story["id"]
        self.db.execute("UPDATE articles SET model='edit',status='pending' WHERE id=?", (key,))

        def generate(model, packet):
            self.assertEqual(packet["current"]["body"], story["body"])
            self.assertEqual(packet["current"]["title"], story["title"])
            self.assertNotIn("public", json.dumps(packet))
            self.assertIn("wave", packet["current"]["coverage"])
            self.assertIn(story["facts"]["timeline"][0]["text"], " ".join(packet["support"]))
            return dict(title=story["title"], body=story["body"])

        self.assertTrue(rewrite.rewrite_one(self.db, "edit", generate))
        self.db.execute("DELETE FROM collection_history")
        self.desk._forget_copy()
        item = self.report()
        self.assertEqual(item["status"], "rewritten")
        self.assertEqual(item["original"], {k: story[k] for k in ("title", "body")})
        for k in ("public", "timeline", "lossesByOwner"):
            self.assertEqual(item["facts"][k], story["facts"][k])

    def test_no_surveys_no_story(self):
        story = self.battle(surveys=False)
        self.assertNotIn("public", story["facts"])
        self.assertNotIn("wave", story["title"])

    def test_an_old_survey_never_describes_the_present(self):
        story = self.battle(end=185)
        self.assertNotIn("is wearing down", story["body"])
        self.assertNotIn("outnumbered", story["title"])

    def test_a_visit_that_ended_before_the_battle_is_no_part_of_it(self):
        for minute, order, paranid in ((17, 42, 6), (20, 0, 5), (25, 0, 9), (30, 0, 9)):
            self.fleet(minute, order, paranid)
        self.assertNotIn("public", self.battle(surveys=False)["facts"])

    def test_an_ended_assault_needs_a_recent_survey_too(self):
        for minute, order, paranid in ((25, 0, 30), (30, 31, 28), (60, 0, 20), (100, 0, 25)):
            self.fleet(minute, order, paranid)
        self.assertNotIn("public", self.battle(surveys=False)["facts"])

    def test_a_survey_only_vouches_for_what_was_lost_by_then(self):
        for minute, order, paranid in ((25, 0, 30), (30, 31, 28), (35, 25, 4), (100, 22, 17), (165, 34, 16)):
            self.fleet(minute, order, paranid)
        body = self.battle(surveys=False)["body"]
        self.assertIn("By 00:34 the Paranid fleet was down from 30 to four. It then lost a defence platform and three destroyers. "
                      "The Godrealm hit back, destroying two Holy Order destroyers at 02:27 and 02:32. It then lost a solar power plant.",
                      body.replace("\n\n", " "))

    def test_capital_ships_are_counted_with_the_fleet_they_came_in(self):
        for minute, order, paranid, big in ((25, 0, 30, 0), (30, 20, 29, 0), (35, 23, 5, 9), (160, 19, 7, 3), (165, 17, 10, 3)):
            self.fleet(minute, order, paranid, big)
        body = self.battle(surveys=False)["body"]
        self.assertIn("20 Holy Order warships faced 29 defenders", body)

    def test_an_old_battle_keeps_the_organisation_name_of_its_time(self):
        self.player = "FirstCorp"
        self.battle()
        self.player = "SecondCorp"
        self.frame(10300)
        story = self.report()
        self.assertIn("public", story["facts"])
        self.assertNotIn("SecondCorp", json.dumps(story))
        self.assertIn("FirstCorp", story["title"])

    def test_losses_during_a_counterstrike_do_not_come_after_it(self):
        series = [(500, 0, 30), (900, 31, 28), (8900, 34, 26)]
        losses = [(1000 + i, "paranid" if i % 2 else "holyorder", "ship") for i in range(30)]
        big = [(2000, "holyorder"), (3000, "paranid"), (4000, "holyorder")]
        body = self.tale(series, losses, big=big)[1]
        self.assertIn("destroying two Holy Order destroyers at 00:33 and 01:06. It also lost", body)

    def test_a_side_that_does_not_own_the_sector_does_not_hold_it(self):
        wrecks = [(1000 + i, "holyorder", "ship") for i in range(30)]
        gone = [(500, 0, 60), (900, 30, 60), (1500, 25, 55), (2100, 0, 50), (8900, 0, 48)]
        title, body, _ = self.tale(gone, wrecks, holder="xenon")
        self.assertEqual(title, "Paranid ships hold out in Reef as Holy Order losses reach 30 ships")
        self.assertIn("of fighting with the Holy Order", body)
        self.assertNotIn("defender", title + body)

    def test_the_headline_credits_a_wave_only_with_what_it_destroyed(self):
        series = [(500, 0, 9), (900, 30, 9), (3000, 0, 4), (5000, 30, 4), (7000, 0, 2), (8900, 0, 2)]
        losses = [(1000 + i, "paranid" if i % 2 else "holyorder", "ship") for i in range(30)]
        self.assertEqual(self.tale(series, [*losses, (1500, "paranid", "station")], ongoing=False)[0], "Battle at Reef leaves 30 ships destroyed")
        title, body, _ = self.tale(series, [*losses, (5500, "paranid", "station")])
        self.assertEqual(title, "Second Holy Order wave destroys Paranid defence platform in Reef")
        self.assertIn("Fighting goes on in Reef", body)
        self.assertNotIn("is over", body)

    def test_a_wave_gets_no_credit_for_what_fell_before_it_was_seen(self):
        series = [(500, 0, 9), (900, 30, 9), (3000, 0, 4), (4000, 0, 4), (5000, 30, 4), (7000, 0, 2), (8900, 0, 2)]
        losses = [(1000 + i, "paranid" if i % 2 else "holyorder", "ship") for i in range(30)]
        title, body, rows = self.tale(series, [*losses, (4500, "paranid", "station")])
        self.assertNotIn("destroys", title)
        self.assertNotIn("defence platform", body)
        self.assertLess(rows.index("Paranid defence platform destroyed."), rows.index("Second wave: 30 Holy Order warships against four defenders."))
        title, _, _ = self.tale(series, [*losses, (5000, "paranid", "station")])
        self.assertEqual(title, "Second Holy Order wave destroys Paranid defence platform in Reef", "at the moment of the first sighting")

    def test_a_short_fight_keeps_its_own_headline(self):
        self.fleet(9, 0, 30)
        self.fleet(12, 48, 31)
        self.fleet(18, 40, 20)
        self.play(*[self.loss(m, "paranid") for m in range(10, 20) for _ in range(3)], end=20)
        self.assertNotIn("public", self.report()["facts"])

    def test_an_incomplete_loss_log_never_makes_a_story(self):
        story = self.battle()
        self.assertIn("public", story["facts"])
        self.db.execute("DELETE FROM war_log WHERE code=(SELECT min(code) FROM war_log)")
        self.desk._forget_copy()
        self.assertNotIn("public", self.report()["facts"])

    def test_surveys_from_after_a_loaded_save_are_ignored(self):
        self.battle()
        run = self.desk.run
        self.db.execute("INSERT INTO collection_parents VALUES(?,?)", ("later", json.dumps([[run, 3600]])))
        seen = saga.Field()
        seen.load(self.db, "later", {SECTOR: (0, 9999)}, 9999)
        self.assertLessEqual(max(p["time"] for p in seen.seen(self.db, "later", SECTOR, 0, 9999)), 3600)

    def test_each_survey_is_unpacked_once(self):
        self.battle()
        field, calls = saga.Field(), []
        real, collection.survey = collection.survey, lambda *a: calls.append(a) or real(*a)
        self.addCleanup(setattr, collection, "survey", real)
        for _ in range(3):
            field.load(self.db, self.desk.run, {SECTOR: (0, 9999)}, 9999)
        self.assertEqual(len(calls), 15)

    def tale(self, series, losses, ongoing=True, holder="paranid", taken=None, retaken=None, start=600, end=9000, big=()):
        """Straight from numbers, for the endings that a full replay would take long to reach."""
        seen = [dict(time=t, ships={f: dict(s=n, m=0, l=0, xl=0) for f, n in (("holyorder", a), ("paranid", b)) if n}, builders={}) for t, a, b in series]
        rows = [dict(time=t, code=str(i), owner=o, other={"paranid": "holyorder", "holyorder": "paranid"}[o], asset=asset, size="s", civil=0,
                     credits=1_000_000, model="Theseus Vanguard", name="PAR Paranid Defence Platform") for i, (t, o, asset) in enumerate(losses)]
        rows += [dict(rows[0], time=t, code=f"big {t}", owner=o, other={"paranid": "holyorder", "holyorder": "paranid"}[o], asset="ship", size="l", model="Odysseus E") for t, o in big]
        rows.sort(key=lambda r: r["time"])
        facts = dict(start=start, lastContact=end - 60, ongoing=ongoing, destroyedCredits=len(rows) * 1_000_000)
        changes = [dict(time=taken, previous=holder, current="holyorder")] if taken else []
        changes += [dict(time=retaken, previous="holyorder", current=holder)] if retaken else []
        from newsroom import FACTIONS
        names = {k: name for k, (_, name) in FACTIONS.items()}
        told = saga.Saga(dict(location="Reef", time=end, facts=facts), rows, seen, "holyorder", "paranid", holder, changes, [], names)
        return *told.write()[:2], [r["text"] for r in told.timeline()]

    def test_a_sector_taken_and_lost_again_has_not_fallen(self):
        series = [(500, 0, 9), (900, 60, 5), (8900, 65, 4)]
        losses = [(1000 + i, "paranid" if i % 2 else "holyorder", "ship") for i in range(30)]
        self.assertEqual(self.tale(series, losses, taken=6000)[0], "Reef falls to Holy Order after about an hour and a half of fighting")
        title, body, rows = self.tale(series, losses, taken=6000, retaken=7000)
        self.assertNotIn("fall", title + body)
        self.assertNotIn("Holy Order forces take control of the sector.", rows)

    def test_a_takeover_is_timed_from_the_wave_before_it(self):
        series = [(500, 0, 9), (900, 60, 5), (3000, 0, 5), (7000, 50, 3), (8900, 65, 4)]
        losses = [(1000 + i, "paranid" if i % 2 else "holyorder", "ship") for i in range(30)]
        self.assertIn("about 20 minutes after its first wave arrived.", self.tale(series, losses, taken=2100)[1])

    def test_opposing_counts_always_come_from_the_same_survey(self):
        losses = [(1000 + i, "paranid" if i % 2 else "holyorder", "ship") for i in range(30)]
        _, body, rows = self.tale([(500, 0, 40), (900, 20, 30), (1500, 23, 5), (8900, 21, 6)], losses)
        self.assertIn("20 Holy Order warships faced 30 defenders", body)
        self.assertEqual(rows[0], "Assault: 20 Holy Order warships against 30 defenders.")

    def test_endings(self):
        wrecks = lambda order, paranid, station=0: (
            [(1000 + i, "holyorder", "ship") for i in range(order)] + [(1100 + i, "paranid", "ship") for i in range(paranid)]
            + [(1200, "paranid", "station")] * station)
        gone = [(500, 0, 60), (900, 30, 60), (1500, 25, 55), (2100, 0, 50), (8900, 0, 48)]
        title, body, rows = self.tale(gone, wrecks(30, 5))
        self.assertEqual(title, "Paranid defenders hold Reef as Holy Order losses reach 30 ships")
        self.assertIn("still has 48 warships in Reef", body)
        self.assertIn("The latest survey found no Holy Order warships there.", body)
        self.assertIn("Holy Order fleet has left, with 50 defenders still there.", rows)
        title, _, _ = self.tale(gone, wrecks(10, 25))
        self.assertEqual(title, "Paranid defenders outlast Holy Order assault at Reef but lose 25 ships")

        title, body, rows = self.tale([(500, 0, 9), (900, 60, 5), (8900, 65, 0)], wrecks(5, 9, 1), taken=6000)
        self.assertEqual(title, "Reef falls to Holy Order after about an hour and a half of fighting")
        self.assertIn("By 02:28 no Paranid warships were left there.", body)
        self.assertIn("Holy Order forces take control of the sector.", rows)
        self.assertEqual(rows[-1], "65 Holy Order warships against no defenders.")

        title, body, _ = self.tale([(500, 0, 40), (900, 30, 40), (8900, 35, 38)], wrecks(12, 12))
        self.assertEqual(title, "Holy Order and Paranid fleets locked in battle for Reef")
        title, body, _ = self.tale([(500, 0, 80), (900, 30, 80), (8900, 30, 78)], wrecks(12, 12))
        self.assertEqual(title, "Paranid defenders stand firm against Holy Order assault in Reef")
        title, body, _ = self.tale([(500, 0, 40), (900, 30, 40), (8900, 35, 10)], wrecks(12, 30), ongoing=False)
        self.assertEqual(title, "Holy Order fleet stays in Reef as Paranid losses reach 30 ships")
        self.assertNotIn("is wearing down", body)
        title, _, rows = self.tale([(500, 0, 1), (900, 30, 1), (3000, 0, 0), (8900, 0, 0)], wrecks(14, 0, 1), ongoing=False)
        self.assertEqual(title, "Holy Order assault destroys Paranid defence platform in Reef")
        title, _, _ = self.tale([(500, 0, 1), (900, 30, 1), (3000, 0, 0), (8900, 0, 0)], wrecks(24, 0), ongoing=False)
        self.assertEqual(title, "Battle at Reef leaves 24 Holy Order ships destroyed")


if __name__ == "__main__":
    unittest.main()
