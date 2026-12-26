"""The struggle for one sector is one story, and reasons come only from the game."""
import json
import unittest
from unittest import mock

import archive_copy
import campaign
import contest
import intel
import invasions
import rewrite
from newsroom import Newsroom
from test_newsroom import sample


def plan(phase, reason=None, faction="argon", sector="Reef"):
    return dict(faction=faction, phase=phase, expedition=False, sector=sector, reason=reason)


def fleet(ships, faction="split", against="argon"):
    return dict(faction=faction, sector="Reef", against=[against], ships=ships)


def station(code, *against, faction="split"):
    return dict(faction=faction, sector="Reef", against=list(against), code=code)


class ContestTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.seq, self.shot, self.session, self.state = 0, 0, "a", {}

    def frame(self, t, events=(), **state):
        for e in events:
            self.seq += 1
            e["seq"] = self.seq
        self.shot += 1
        self.state.update(state)
        self.desk.observe(dict(sample(t, session=self.session, published=self.shot), incidents=list(events),
                               watching=True, controlEvents=True, **self.state), now=self.shot)

    def control(self, t, previous, current, sector="Reef"):
        names = {"split": "Zyarth Patriarchy", "argon": "Argon Federation", "ownerless": "Unclaimed"}
        return dict(kind="control", code=sector.lower() + "_macro", sector=sector, time=t, previous=previous,
                    current=current, previousName=names[previous], currentName=names[current], contested=False)

    def event(self, kind, t, code, name, owner="split", other="split", credits=1_000_000, asset="station", **more):
        return dict(kind=kind, time=t, code=code, name=name, owner=owner, other=other, credits=credits,
                    sector="Reef", asset=asset, sectorOwner="split", **more)

    def news(self, tag=None):
        return [n for n in self.desk.edition(8, 200)["news"] if tag in (None, n["tag"])]

    def test_two_failed_assaults_outweigh_repeated_guard_orders_and_separate_civilian_losses(self):
        beat = contest._beat
        beats = [beat(100, "launch", "teladi", "xenon"), beat(140, "guard", "xenon", against=["freesplit"], ships=2),
                 beat(720, "retreat", "teladi", reason="expired"), beat(4900, "launch", "teladi", "xenon"),
                 beat(5520, "retreat", "teladi", reason="expired"),
                 beat(5600, "guard", "xenon", against=["freesplit"], ships=1)]
        names = {"freesplit": "Free Families", "xenon": "Xenon", "teladi": "Teladi Company"}
        rows = [(t, "teladi", "xenon", "ship", "s", 0, 100_000, "Falcon Vanguard", "military", "")
                for t in (141, 149, 149, 151, 151.71)]
        rows += [(t, "xenon", "freesplit", "ship", "s", 0, 400_000, "M", "military", "") for t in (600, 1000)]
        rows += [(6000, "freesplit", "xenon", "ship", "l", 1, 6_500_000, "Buffalo", "civilian", ""),
                 (6100, "freesplit", "xenon", "ship", "m", 1, 500_000, "", "civilian", "Gas Miner")]
        losses = contest._losses(rows, names, 100)
        title, body = contest._write("Matrix #451", beats, "xenon", names, losses)
        self.assertIn("holds Matrix #451 through two Teladi assaults", title)
        self.assertIn("destroyed five Teladi fighters in 11 seconds", body)
        self.assertIn("Both attacks ended in withdrawal", body)
        self.assertIn("Buffalo freighter was worth more than eight times", body)
        self.assertNotIn("lead ship", body)
        self.assertLessEqual(len(body.split()), 85)
        self.assertEqual(losses["sides"]["freesplit"]["models"], {"Buffalo freighter": 1, "Mining ship": 1})
        self.assertEqual(losses["sides"]["xenon"]["military"], 2)
        self.assertEqual(losses["sides"]["teladi"]["models"], {"Falcon Vanguard fighter": 5})
        self.assertEqual(contest._published(beats, losses), 6100)
        attacks = campaign.surveys(beats, [], 6100, names, losses)
        self.assertEqual([a["lost"] for a in attacks], [5, 0])
        self.assertEqual(contest._timeline("Matrix #451", beats, "xenon", names, 6100, attacks), [])

    def test_survey_counts_are_snapshots_scoped_to_the_order_and_save(self):
        beat = contest._beat
        beats = [beat(500, "launch", "argon", "split"), beat(600, "retreat", "argon", reason="expired")]
        db = self.desk.db
        db.execute("INSERT INTO collection_parents(run,ranges) VALUES('child',?)", (json.dumps([["old", 550]]),))
        for run, t, n in (("old", 490, 2), ("old", 510, 14), ("old", 570, 100), ("child", 590, 0), ("child", 630, 90)):
            db.execute("INSERT INTO invasion_survey VALUES(?,?,?,?,?)",
                       (run, t, "Reef", 1, json.dumps({"argon/s/fight": n, "split/m/fight": 30,
                                                      "argon/m/trade": 14, "boron/m/fight": 99})))
        points = invasions._local_surveys(db, "child", 0, 700)["Reef"]
        parties = {"argon", "split"}
        attack, = campaign.surveys(beats, points, 700, parties, contest._losses([], parties, 0))
        self.assertEqual(attack["before"]["counts"], {"argon": 2, "split": 30})
        self.assertEqual(attack["peak"], dict(time=510, counts={"argon": 14, "split": 30}))
        self.assertEqual(attack["during"], dict(time=590, counts={"argon": 0, "split": 30}))
        self.assertEqual(attack["lost"], 0)
        earlier, = campaign.surveys(beats, points, 520, parties, contest._losses([], parties, 0))
        self.assertIsNone(earlier["end"])
        self.assertNotIn("lost", earlier)
        self.assertEqual(earlier["during"]["time"], 510)

    def test_archived_dispatch_can_supply_a_missing_survey_without_guessing_defenders(self):
        f = dict(attacker="argon", victim="split", phase="retreat", first=100, defenders=["split", "xenon"],
                 field=dict(time=550, attackers=0, defenders=30), steps=[["beachhead", 100, "ready"], ["retreat", 600, "expired"]])
        story = dict(tag="Intel", time=600, facts=f)
        parties = {"argon", "split", "xenon"}
        def read():
            a, = campaign.surveys(list(contest._from_article(story)), [], 600, parties, contest._losses([], parties, 0))
            return a.get("during")
        self.assertEqual(read(), dict(time=550, counts={"argon": 0}))
        f["defenders"] = ["split"]
        self.assertEqual(read()["counts"], {"argon": 0, "split": 30})
        f["field"]["time"] = 610
        self.assertIsNone(read())

    def test_an_unchanged_burst_headline_still_extends_to_the_latest_loss(self):
        self.frame(60, sectorOwners={"Reef": "split"}, plans=[], defences=[])
        self.frame(100, plans=[plan("beachhead", "ready")], defences=[fleet(2)])
        def shot(t, n):
            return self.event("loss", t, f"ARG-{n:03}", "ARG Elite Vanguard", "argon", "split",
                              1_000_000, "ship", purpose="fight")
        self.frame(150, [shot(120 + i, i) for i in range(5)])
        self.frame(210)
        before, = self.news("Contest")
        self.assertEqual(before["facts"]["shipLosses"]["argon"]["military"], 5)
        self.frame(300, [shot(290, 6)])
        self.frame(380)
        after, = self.news("Contest")
        self.assertEqual((before["title"], before["body"]), (after["title"], after["body"]))
        self.assertEqual(after["time"], 290)
        self.assertEqual(after["facts"]["shipLosses"]["argon"]["ships"], 6)
        self.assertEqual(after["facts"]["credits"], 6_000_000)

    def test_siege_counts_repeated_losses_and_never_erases_a_transfer(self):
        beat = contest._beat
        attacks = [beat(t, "lost", "split", "argon") for t in (200, 400, 600, 800)]
        beats = [beat(100, "launch", "argon", "split"), *attacks,
                 beat(840, "guard", "split", ships=2, against=["argon"])]
        title, body = contest._write("Reef", beats, "split", {"argon": "Argon", "split": "Zyarth"}, {"sides": {}})
        self.assertIn("holds Reef despite losing 4 stations", title)
        self.assertIn("destroyed four Zyarth stations", body)
        self.assertEqual(body.count("destroyed"), 1)
        beats.append(beat(900, "control", "argon", "split"))
        title, body = contest._write("Reef", beats, "argon", {"argon": "Argon", "split": "Zyarth"}, {"sides": {}})
        self.assertIn("takes Reef", title)
        self.assertNotIn("remains in control", body)

    def test_campaign_counts_exclude_bystanders_friendly_fire_and_stations_and_preserve_unknown_duty(self):
        rows = [(9, "argon", "split", "ship", "s", 0, 5),
                (10, "argon", "split", "ship", "l", 0, 0),
                (11, "split", "argon", "ship", "s", 0, 2, "Elite Vanguard", "military", ""),
                (12, "argon", "split", "station", None, 0, 1_000_000),
                (13, "boron", "split", "ship", "s", 0, 60),
                (14, "split", "split", "ship", "s", 0, 10),
                (15, "split", "argon", "ship", "s", 0, 100)]
        loss = campaign.losses(rows, {"argon", "split"}, 10, 14)
        self.assertEqual((loss["credits"], len(loss["ships"])), (2, 2))
        self.assertEqual(campaign.figures(loss)["unpriced"], 1)
        self.assertEqual(loss["sides"]["argon"]["military"], 0)
        self.assertEqual(loss["sides"]["argon"]["models"], {"Unidentified": 1})
        self.assertEqual(campaign.comparison(loss, {}), "")

    def test_an_active_assault_can_lead_on_a_burst_but_never_assumes_a_retreat(self):
        names = {"argon": "Argon", "split": "Zyarth", "xenon": "Xenon"}
        beats = [contest._beat(20, "launch", "argon", "split"),
                 contest._beat(40, "guard", "split", ships=3, against=["argon"])]
        rows = [(30+i, "argon", "split", "ship", "s", 0, 1_000_000) for i in range(4)]
        title, body = contest._write("Reef", beats, "split", names, contest._losses(rows, names, 20))
        self.assertIn("loses four ships in under a minute", title)
        self.assertNotIn("withdraw", body)
        self.assertEqual(body.count("destroyed"), 1)
        rows[-1] = (33, "argon", "xenon", "ship", "s", 0, 1_000_000)
        title, body = contest._write("Reef", beats, "split", names, contest._losses(rows, names, 20))
        self.assertNotIn("under a minute", title)
        self.assertNotIn("destroyed four", body)

    def test_archive_figures_use_independent_public_parties_bounds_and_corrected_prices(self):
        db = self.desk.db
        for i, (t, owner, credits) in enumerate([(10, "argon", 30), (20, "boron", 40), (25, "argon", 120),
                                                (30, "argon", 50), (40, "argon", 500)]):
            db.execute("""INSERT INTO war_log(run,time,code,owner,other,sector,asset,size,civil,credits,model,duty)
                       VALUES('r',?,?,?,'split','Reef','ship','s',0,?,'Elite Vanguard','military')""",
                       (t, f"ARG-{i:03}", owner, credits))
        public = dict(time=26, start=15, parties=["argon","split"], credits=100, body="Estimated at 100 Cr.")
        article = dict(tag="Contest", location="Reef", title="Published", body="Estimated at 220 Cr.", time=30,
                       facts=dict(start=10, last=40, parties=["argon","split","boron"], credits=220, public=public))
        patch = archive_copy.refresh(db, "r", article, {}, 100)
        facts = patch["facts"]
        self.assertEqual(facts["credits"], 240)
        self.assertEqual(facts["shipLosses"]["argon"]["ships"], 3)
        self.assertEqual(facts["public"]["credits"], 120)
        self.assertEqual(list(facts["public"]["shipLosses"]), ["argon"])
        self.assertEqual(facts["public"]["shipLosses"]["argon"]["ships"], 1)
        self.assertNotIn("shipLosses", article["facts"])
        self.assertNotIn("assaults", facts["public"])
        db.execute("DELETE FROM war_log")
        self.assertFalse(archive_copy.refresh(db, "r", article, {}, 100))

    def test_pious_mists_pairs_the_earlier_actions_and_distinguishes_the_latest_loss(self):
        beat = contest._beat
        beats = [beat(0, "launch", "holyorder", first=0, reason="ready"),
                 beat(622, "retreat", "holyorder", reason="expired"),
                 beat(986, "lost", "paranid", "holyorder"),
                 beat(1591, "built", "holyorder", what="defence platform", code="DEF-001"),
                 beat(2188, "lost", "paranid", "holyorder")]
        names = {"paranid": "Godrealm of the Paranid", "holyorder": "Holy Order of the Pontifex"}
        title, body = contest._write("Pious Mists II", beats, "paranid", names, {"sides": {}})
        self.assertIn("loses second station", title)
        self.assertIn("destroyed a second Paranid station in Pious Mists II", body)
        self.assertIn("The Order destroyed the first station, then opened a defence platform.", body)
        self.assertEqual(body.count("destroyed"), 2)
        self.assertEqual(body.count("opened"), 1)
        self.assertFalse(any("pair" in b or "first_station" in b for b in beats))

    def test_station_pairs_use_the_actor_and_preserve_timing(self):
        beat = contest._beat
        names = {"argon": "Argon Federation", "split": "Zyarth Patriarchy"}
        def write(*beats):
            return contest._write("Reef", beats, "split", names, {"sides": {}})[1]
        loss = beat(10, "lost", "split", "argon")
        opening = beat(10, "built", "argon", what="wharf", code="ABC-123")
        self.assertIn("destroyed a Zyarth station in Reef and opened a wharf.", write(loss, opening))
        self.assertIn("opened a wharf in Reef, then acquired a Zyarth station.",
                      write(opening, beat(20, "captured", "argon", "split")))
        self.assertIn("Zyarth opened a wharf there.", write(loss, dict(opening, f="split")))
        self.assertNotIn("then opened", write(loss, dict(opening, t=4000)))
        self.assertNotIn("then opened", write(loss, beat(11, "control", "split", "ownerless"), dict(opening, t=30)))
        self.assertIn("ordered in response to Zyarth invasion plans", write(loss, dict(opening, answer=["split"])))

    def test_repeated_attacks_are_told_once_whatever_the_headline(self):
        beat, names = contest._beat, {"argon": "Argon Federation", "split": "Zyarth Patriarchy", "xenon": "Xenon"}
        def write(owner, *beats):
            return contest._write("Reef", beats, owner, names, {"sides": {}})
        def bids(n):
            return [b for i in range(n) for b in (beat(1800 * i, "launch", "argon", first=0, reason="ready"),
                                                  beat(1800 * i + 600, "retreat", "argon", reason="expired"))]
        title, body = write("argon", *bids(5), beat(9000, "launch", "argon", first=0, reason="ready"),
                            beat(9100, "control", "argon", "ownerless"), beat(9400, "end", "argon", reason=None))
        self.assertEqual(title, "Argon Federation claims Reef")
        self.assertIn("ordered six attacks there in about two hours.", body)
        self.assertIn("The first five ended in withdrawal before the fleet could establish a station.", body)
        self.assertIn("The Argon Federation claimed Reef.", body)
        self.assertEqual(body.count("withdrawal"), 1)
        body = write("split", *bids(2), beat(3000, "lost", "split", "argon"))[1]
        self.assertIn("ordered two attacks there in about half an hour. Both ended in withdrawal", body)
        for text in (body, write("split", *bids(4), beat(6500, "lost", "split", "xenon"))[1]):
            self.assertFalse(contest._repeats(text), text)

    def test_the_same_defence_is_told_once_and_a_new_one_is_another(self):
        beat, names = contest._beat, {"argon": "Argon Federation", "split": "Zyarth Patriarchy"}
        guard = dict(against=["argon"], ships=1)
        body = contest._write("Reef", [beat(0, "launch", "argon", first=0), *(beat(t, "guard", "split", **guard) for t in (60, 120, 180)),
                                       beat(200, "order", "split", against=["argon"], code="A"),
                                       beat(300, "order", "split", against=["argon"], code="B"),
                                       beat(600, "retreat", "argon", reason="expired")], "split", names, {"sides": {}})[1]
        self.assertEqual(body.count("assigned one lead ship"), 1)
        self.assertEqual((body.count("ordered a defence platform"), body.count("ordered another defence platform")), (1, 1))

    def test_one_attacker_is_credited_with_losses_on_both_sides(self):
        beat, names = contest._beat, {"argon": "Argon Federation", "split": "Zyarth Patriarchy", "xenon": "Xenon"}
        beats = [beat(0, "launch", "argon", first=0), beat(900, "end", "argon", reason=None)]
        def write(*killers):
            rows = [(100 + i, owner, killer, "ship", "m", False, 1_000_000) for i, (owner, killer) in enumerate(killers)]
            return contest._write("Reef", beats, "split", names, contest._losses(rows, {"argon", "split", "xenon"}, 0))[1]
        self.assertIn("Xenon forces destroyed two Argon ships and one Zyarth ship.", write(("argon", "xenon"), ("argon", "xenon"), ("split", "xenon")))
        body = write(("argon", "xenon"), ("argon", "split"), ("split", "argon"))
        self.assertIn("lost two ships and", body)
        self.assertNotIn("forces destroyed", body)
        self.assertEqual(contest._principals([beat(50, "guard", "xenon", against=["argon"], ships=1)] + beats, "split"), ["argon", "split"])

    def test_a_station_is_no_defence_against_its_own_faction(self):
        self.assertEqual(intel.read_defences([station("ABC-123", "split")]), {})
        self.assertEqual(intel.read_defences([station("ABC-123", "split", "argon")]), {("split", "Reef", "ABC-123"): (["argon"], "ABC-123", 0)})
        saved = dict(f="split", mark="ABC-123", against=["split"], code="ABC-123", ships=0, first=1, timed=True)
        self.assertEqual(contest._records(self.desk.db, "r", {"Reef": [(1, dict(facts=dict(defences=[saved])))]}), {})

    def test_renewed_invasion_explains_the_turn_between_attacks(self):
        # Relative times mirror the Eleventh Hour sequence. The two stations
        # reported in the same minute have different codes.
        beat = contest._beat
        beats = [beat(0, "control", "ownerless", "split"),
                 beat(3540, "built", "split", what="factory", code="FAC-001"),
                 beat(4140, "launch", "argon", first=3840, reason="ready"),
                 beat(4740, "retreat", "argon", first=3840, reason="expired"),
                 beat(5340, "control", "split", "ownerless"),
                 beat(5350, "built", "split", what="defence platform", code="DEF-001"),
                 beat(5370, "order", "split", code="DEF-002", against=["argon"]),
                 beat(6000, "launch", "argon", first=3840, reason="ready")]
        names = {"argon": "Argon Federation", "split": "Zyarth Patriarchy"}
        losses = contest._losses([(5460, "split", "argon", "ship", "s", 0, 3416910)], names, 0)
        title, body = contest._write("Eleventh Hour", beats, "split", names, losses)
        self.assertIn("renews", title)
        self.assertIn("eleven minutes after the Zyarth Patriarchy reclaimed it", body)
        self.assertIn("Ten minutes later", body)
        self.assertIn("ordered another", body)
        self.assertIn("Between the two assaults, Argon forces destroyed a Zyarth ship worth an estimated 3.4 million Cr", body)
        self.assertNotRegex(body, r"\d+:\d\d")
        self.assertLess(len(body.split()), 90)
        beats.append(beat(6600, "retreat", "argon", first=3840, reason="expired"))
        title, body = contest._write("Eleventh Hour", beats, "split", names, losses)
        self.assertIn("second withdrawal", body)
        self.assertEqual(body.count("establish a station"), 1)
        self.assertIn("remains in control", body)
        self.assertNotRegex(body, r"\d+:\d\d")

    def test_casualties_do_not_credit_one_attacker_for_mixed_or_unpriced_losses(self):
        names = {"argon": "Argon Federation", "split": "Zyarth Patriarchy", "xenon": "Xenon"}
        rows = [(10, "split", "argon", "ship", "s", 0, 3400000),
                (20, "split", "xenon", "ship", "s", 0, 0)]
        losses = contest._losses(rows, names, 0)
        text = contest._casualties(losses, names, contest._beat(5, "control", "split"), [])
        self.assertIn("Zyarth Patriarchy lost two ships worth at least 3.4 million Cr", text)
        self.assertNotIn("destroyed", text)

    def eleventh_hour(self, defences=True):
        """Lost at 00:02, a factory at 00:22, a plan at 00:20, retaken at 00:57, invaded at 01:01."""
        self.frame(60, sectorOwners={"Reef": "split"}, plans=[], defences=[])
        self.frame(130, [self.control(120, "split", "ownerless")], sectorOwners={"Reef": "ownerless"})
        self.frame(190)
        self.frame(1200, plans=[plan("prepare_for_invasion")])
        self.frame(1330, [self.event("built", 1320, "FAC-001", "ZYA Factory")])
        self.frame(3430, [self.control(3420, "ownerless", "split")], sectorOwners={"Reef": "split"})
        self.frame(3490)
        if defences:
            self.frame(3540, defences=[station("DEF-001", "argon")])
        self.frame(3660, plans=[plan("beachhead", "ready")])

    def test_platform_ordered_before_a_takeover_opens_in_the_new_holders_sector(self):
        self.eleventh_hour()
        self.frame(3750, [self.control(3740, "split", "argon")], sectorOwners={"Reef": "argon"})
        self.frame(4000, [dict(self.event("built", 3990, "DEF-001", "ZYA Split Defence Platform"),
                               sectorOwner="argon")], defences=[])
        self.frame(4030)
        story, = self.news("Contest")
        self.assertEqual(story["title"], "Zyarth opens a defence platform in Argon-held Reef")
        self.assertIn("Argon Federation remains in control", story["body"])
        self.assertEqual(story["facts"]["sectorOwner"], "argon")
        self.assertNotIn("invasion", story["facts"]["public"]["body"])

    def test_platform_headlines_distinguish_orders_from_openings_and_unknown_ownership(self):
        order = contest._beat(100, "order", "split", against=["argon"], code="DEF-001", ships=0)
        built = dict(order, kind="built", t=300)
        change = contest._beat(200, "control", "argon", "split")
        say = contest._Teller("Reef", [order, change, built], "argon", {"split": "Zyarth", "argon": "Argon"})
        self.assertEqual(say.title(order), "Zyarth fortifies Reef against Argon")
        self.assertEqual(say.title(dict(order, t=210)), "Zyarth orders a defence platform in Argon-held Reef")
        self.assertEqual(say.title(dict(order, kind="guard", t=210, ships=2)),
                         "Zyarth assigns two lead ships to Argon-held Reef")
        for owner, place in (("ownerless", "unclaimed Reef"), ("unknown", "Reef"), (None, "Reef")):
            teller = contest._Teller("Reef", [built], owner, {"split": "Zyarth"})
            self.assertEqual(teller.title(built), f"Zyarth opens a defence platform in {place}")

    def test_one_story_continues_through_every_event(self):
        self.eleventh_hour()
        story, = self.news("Contest")
        self.assertEqual(story["title"], "Argon launches an invasion of Reef")
        self.assertIn("just four minutes after the Zyarth Patriarchy reclaimed it", story["body"])
        self.assertIn("still unclaimed when the first reports of Argon preparations emerged", story["body"])
        self.assertNotRegex(story["body"], r"\d+:\d\d")
        self.assertIn("factory", story["facts"]["public"]["body"])
        # X4 tied the platform to the invasion while it was still only a plan.
        self.assertIn("ordered a defence platform there in response to Argon invasion plans.", story["body"])
        self.assertEqual([n["tag"] for n in self.news() if n["tag"] != "Briefing"], ["Contest"])
        self.assertEqual([d["tag"] for d in story["dispatches"]], ["Territory", "Construction", "Territory"])
        self.assertEqual([t[0] for t in story["facts"]["tenure"]], ["ownerless", "split"])

        self.frame(3700, defences=[station("DEF-001", "argon"), fleet(3)])
        self.frame(3740, defences=[station("DEF-001", "argon"), fleet(9)])
        later, = self.news("Contest")
        self.assertEqual((later["id"], later["title"]), (story["id"], "Zyarth reinforces Reef against Argon"))
        self.assertIn("assigned nine lead ships to defend Reef in response to the Argon invasion.", later["body"])
        self.frame(4000, [self.event("built", 3990, "DEF-001", "ZYA Split Defence Platform")], defences=[])
        self.frame(4030)
        built, = self.news("Contest")
        self.assertEqual(built["title"], "Zyarth fortifies Reef against Argon")
        self.assertIn("opened a defence platform in Reef, ordered in response to the Argon invasion.", built["body"])
        self.frame(5400, plans=[plan("retreat", "expired")])
        self.frame(5430, plans=[plan("handoff", "expired")])
        self.frame(5460, plans=[])
        last, = self.news("Contest")
        self.assertEqual((last["id"], last["title"]), (story["id"], "Argon pulls back from Reef"))
        self.assertIn("after failing to establish a station in time.", last["body"])
        self.assertIn("ordered its warships into Reef", last["body"])

    def test_timing_alone_never_becomes_a_reason(self):
        self.eleventh_hour(defences=False)
        self.frame(3730, [self.event("built", 3720, "DEF-001", "ZYA Split Defence Platform")])
        self.frame(3790)
        story, = self.news("Contest")
        self.assertIn("opened a defence platform there.", story["body"])
        self.assertNotIn("in response", story["body"])
        packet = dict(current=story, earlier=[], observations=[])
        self.assertTrue(rewrite.checked(dict(title=story["title"], body=story["body"]), packet))
        with self.assertRaisesRegex(ValueError, "unsupported cause"):
            rewrite.checked(dict(title=story["title"], body="Argon struck in response to the reclaimed sector."), packet)

    def test_defences_found_at_the_first_reading_have_no_start_time(self):
        self.frame(60, sectorOwners={"Reef": "split"}, plans=[plan("prepare_for_invasion")],
                   defences=[fleet(4), station("DEF-001", "argon")])
        self.frame(600, plans=[plan("beachhead", "ready")])
        self.frame(660, [self.event("built", 650, "DEF-001", "ZYA Split Defence Platform")])
        self.frame(720)
        story, = self.news("Contest")
        self.assertIn("The Patriarchy has four lead ships assigned to its defence in response to the Argon invasion.", story["body"])
        self.assertNotIn("assigned four lead ships to defend", story["body"])
        self.assertIn("ordered in response to the Argon invasion", story["body"])

    def test_bystanders_stay_out(self):
        self.eleventh_hour(defences=False)
        self.frame(3700, [self.event("built", 3690, "TEL-001", "TEL Trading Station", "teladi", "teladi"),
                          self.event("loss", 3691, "TEL-900", "TEL Kestrel", "teladi", "scaleplate", 90_000_000, "ship")])
        self.frame(4100)
        story, = self.news("Contest")
        self.assertNotIn("Teladi", story["body"])
        self.assertNotIn("teladi", story["channels"])
        self.assertTrue([n for n in self.news("Construction") if "Teladi" in n["title"]])
        self.assertTrue([n for n in self.news("Losses") if "teladi" in n["channels"]])

    def test_fighting_between_the_parties_is_part_of_the_story(self):
        self.eleventh_hour(defences=False)
        self.frame(3700, [self.event("loss", 3680 + i, f"ARG-{i:03}", "ARG Behemoth E", "argon", "split", 30_000_000, "ship",
                                     shipClass="ship_l") for i in range(2)]
                   + [self.event("loss", 3690, "HSZ-001", "ZYA Factory", "split", "argon", 5_000_000)])
        self.frame(4100)
        story, = self.news("Contest")
        self.assertEqual(story["title"], "Zyarth loses station in the struggle for Reef")
        self.assertIn("Argon Federation destroyed a Zyarth station in Reef.", story["body"])
        self.assertIn("Zyarth forces destroyed two Argon ships worth an estimated 60 million Cr.", story["body"])
        self.assertIn("From 00:02 to 01:01, ", story["body"])
        self.assertFalse(self.news("Losses"))
        self.assertIn("Losses", [d["tag"] for d in story["dispatches"]])

    def test_hidden_intelligence_leaves_the_public_story(self):
        self.eleventh_hour()
        facts = self.news("Contest")[0]["facts"]
        public = facts["public"]
        self.assertEqual(public["title"], "Zyarth retakes Reef")
        self.assertEqual((public["parties"], public["time"]), (["split"], 3420))
        self.assertEqual(public["start"], 120)
        self.assertEqual(public["tenure"][-1][-1], public["time"])
        self.assertEqual(public["credits"], 0)
        self.assertEqual([b["time"] for b in public["timeline"]], [120, 1320, 3420])
        self.assertIn(3660, [b["time"] for b in facts["timeline"]])
        for word in ("Argon", "invasion", "response", "warships"):
            self.assertNotIn(word, public["body"])
            self.assertNotIn(word, str(public["timeline"]))

    def test_reasons_and_story_survive_a_reload(self):
        self.eleventh_hour()
        self.frame(3700, defences=[station("DEF-001", "argon"), fleet(9)])
        parent, = self.news("Contest")
        self.desk.remember_save(self.desk.run, "f", 3700)
        self.session = "b"
        self.frame(3701)
        self.frame(3702)
        self.desk.restore_save(self.desk.run, "f", 3700)
        copy, = self.news("Contest")
        self.assertEqual((copy["title"], copy["facts"]["topic"]), (parent["title"], parent["facts"]["topic"]))
        self.assertIn("assigned nine lead ships to defend Reef in response to the Argon invasion.", copy["body"])
        self.frame(4600, plans=[plan("retreat", "expired")])
        self.frame(4660)
        story, = self.news("Contest")
        self.assertEqual(story["title"], "Argon pulls back from Reef")
        self.assertIn("ordered a defence platform there in response to Argon invasion plans.", story["body"])
        self.assertIn("reclaimed it", story["body"])
        raw = self.desk.db.execute("SELECT original FROM articles WHERE id=?", (parent["id"],)).fetchone()[0]
        self.assertNotIn("pulls back", raw, "the saved edition keeps its own copy")

    def test_a_quiet_hour_starts_a_new_story(self):
        self.frame(60, sectorOwners={"Reef": "ownerless"}, plans=[], defences=[])
        self.frame(130, [self.control(120, "ownerless", "split"), self.event("built", 125, "FAC-1", "ZYA Factory")])
        self.frame(190)
        first, = self.news("Contest")
        self.frame(5000, plans=[plan("beachhead", "ready")], defences=[fleet(2)],
                   sectorOwners={"Reef": "split"})
        self.frame(5060)
        titles = {n["title"]: n["id"] for n in self.news("Contest")}
        self.assertEqual(len(titles), 2)
        self.assertEqual(titles[first["title"]], first["id"])

    def every_order(self):
        """These tests are about the text and the record. Which orders make the news is tested in test_outlook."""
        patch = mock.patch.object(Newsroom, "_survey", lambda desk, news, clock: news)
        patch.start()
        self.addCleanup(patch.stop)

    def test_single_events_stay_ordinary_reports(self):
        self.every_order()
        self.frame(60, sectorOwners={"Reef": "split"}, plans=[], defences=[])
        self.frame(600, plans=[plan("beachhead", "ready")])
        self.assertFalse(self.news("Contest"))
        self.assertIn("strength required for the assault", self.news("Intel")[0]["body"])
        # The invasion disappears between two readings.
        self.frame(660, plans=[])
        ended, = self.news("Intel")
        self.assertEqual(ended["title"], "Argon ends the operation in Reef")
        self.assertIn("The reason is not known.", ended["body"])

    def test_defence_readings_are_checked_and_merged(self):
        self.assertIsNone(intel.read_defences("broken"))
        self.assertEqual(intel.read_defences([dict(fleet(0)), dict(fleet(3), against="argon"), {}, dict(fleet(True)),
                                              dict(station("a|b", "argon"))]), {})
        db, run = self.desk.db, "r"
        for t, found in ((0, [fleet(2)]), (30, []), (60, [fleet(5)]), (90, []), (900, [fleet(1)])):
            intel.defences(db, run, intel.read_defences(found), t, t == 0)
        rows = [tuple(r) for r in db.execute("SELECT first, ships, timed, ended FROM defence_plans ORDER BY first")]
        self.assertEqual(rows, [(0, 5, 0, 90), (900, 1, 1, None)], "a short gap is the same defence")

    def test_snapshot_does_not_carry_raw_defences(self):
        self.eleventh_hour()
        self.assertNotIn("defences", self.desk.frame)
        self.assertIn('"tag": "Contest"', json.dumps(self.news()))


if __name__ == "__main__":
    unittest.main()
