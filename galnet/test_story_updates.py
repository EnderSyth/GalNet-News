"""Independent cases for evolving reports, separate from the editorial samples."""
import unittest

import angles
import combat
import contest
import invasions
import newsroom
import rewrite
import war

NAMES = {key: name for key, (_, name) in newsroom.FACTIONS.items()} | {"player": "Orbit Guild"}


def loss(t, **fields):
    return dict(dict(kind="loss", sector="Reef", asset="ship", owner="xenon", other="argon",
                     time=t, seq=t, code=str(t), credits=1_000_000, name="XEN N"), **fields)


def engagement(events):
    state = combat._start(events[0])
    for event in events:
        combat._add(state, event)
    return state


class UpdateTests(unittest.TestCase):
    def test_short_headlines_preserve_sector_and_player_names_and_full_prose(self):
        item = dict(tag="Intel", title="Queendom of Boron orders twelfth assault on Second Contact XI",
                    location="Second Contact XI", body="The Queendom of Boron ordered warships into the sector.")
        self.assertEqual(newsroom.report_voice(dict(item))["title"], "Boron orders 12th assault on Second Contact XI")
        self.assertEqual(newsroom.report_voice(dict(item))["body"], item["body"])
        self.assertEqual(newsroom.report_voice(dict(item, sourceKey="log/1"))["title"], item["title"])
        self.assertEqual(newsroom._headline("Two Sisters destroys three ships in Reef",
                                            dict(playerOrganization="Two Sisters"), "Reef"),
                         "Two Sisters destroys 3 ships in Reef")
        self.assertEqual(newsroom._headline("Two destroyers lost in Second Contact II", {}, "Second Contact II"),
                         "2 destroyers lost in Second Contact II")
        self.assertEqual(newsroom._headline("Segaris Pioneers lose one ship to Kha'ak", {}, "Reef"),
                         "Pioneers lose 1 ship to Kha'ak")
        self.assertEqual([angles.ordinal(i) for i in (9, 10, 11, 12, 13, 21, 112)],
                         ["ninth", "10th", "11th", "12th", "13th", "21st", "112th"])

    def test_repeated_assaults_keep_previous_reports_and_do_not_sum_their_losses(self):
        def attempt(key, attacker="boron", victim="xenon"):
            return dict(tag="Intel", id=key, title=str(key), time=key * 60, channels=[attacker],
                        location="Watchful Gaze", facts=dict(phase="retreat", attacker=attacker, victim=victim,
                            attempt=key, steps=[["beachhead", key * 60 - 30, None]], lost=dict(ships=key)))
        lead = attempt(13)
        warning = attempt(10)
        warning["facts"]["kind"] = "warning"
        page = invasions.join_campaigns([lead, attempt(12), attempt(11), warning, attempt(9, "argon"),
                                          attempt(8, victim="split")])
        self.assertEqual([a["id"] for a in page], [13, 10, 9, 8])
        self.assertEqual([a["id"] for a in lead["dispatches"]], [12, 11])
        self.assertEqual(lead["facts"]["lost"]["ships"], 13)
        self.assertEqual([a["id"] for a in invasions.reports(page, 660, 780)], [13, 12, 11])

    def test_related_reports_prioritize_shared_losses_then_same_sector_and_pair(self):
        def story(key, tag, sector, parties, **facts):
            return dict(id=key, title=str(key), tag=tag, location=sector, channels=parties, time=key * 60, facts=facts)
        pair = ["argon", "xenon"]
        lead = story(9, "Losses", "Reef", pair, attacker="argon", victim="xenon", start=200, headlineLossIds=["X1"])
        incidental = story(8, "Construction", "Reef", ["split"])
        elsewhere = story(7, "War", "Void", pair, sides=dict.fromkeys(pair))
        same = story(2, "Intel", "Reef", pair, attacker="argon", victim="xenon")
        linked = story(4, "Trade", "Reef", ["teladi"], headlineLossIds=["X1"])
        newsroom.Newsroom._threads([lead, incidental, elsewhere, linked, same])
        self.assertEqual([a["id"] for a in lead["thread"]], [4, 2, 7])
        self.assertEqual(set(lead["thread"][0]), {"id", "tag", "time", "title", "location"})

    def test_four_sided_fight_names_confirmed_kills_without_claiming_every_loss(self):
        ships = [loss(i, owner="teladi", other="holyorder", name="TEL Phoenix E",
                      shipClass="ship_l", purpose="fight", credits=12_000_000) for i in range(1, 5)]
        ships += [loss(5, owner="holyorder", other="teladi"), loss(6, owner="antigone", other="holyorder")]
        ships += [loss(i, other="holyorder") for i in range(7, 12)]
        fight = angles.Fight("Holy Vision", 1, 7200, 11, False,
                            [e for s in engagement(ships)["forces"].values() for e in s["lost"]], None, NAMES)
        story = fight.escalation()
        self.assertEqual(newsroom._headline(story["title"], {}, "Holy Vision"),
                         "Holy Order destroys 10 ships in Holy Vision, including 4 Teladi destroyers")
        self.assertEqual(len(story["told"]), 10)
        for e in fight.ships:
            e["other"] = "unknown"
        self.assertEqual(fight.escalation()["title"], "11 ships lost in Holy Vision")

    def test_station_campaign_recaps_each_event_in_order(self):
        beat = contest._beat
        events = [beat(60, "lost", "paranid", "holyorder"), beat(180, "lost", "paranid", "holyorder"),
                  beat(300, "launch", "holyorder", first=300), beat(600, "end", "holyorder", reason=None),
                  beat(660, "built", "holyorder", what="defence platform", code="A"),
                  beat(720, "built", "paranid", what="defence platform", code="B"),
                  beat(800, "lost", "paranid", "holyorder")]
        title, text = contest._write("Reef", events, "paranid", NAMES, {"sides": {}})
        self.assertIn("holds Reef despite losing 3 stations", title)
        self.assertIn("first two Paranid stations fell at 00:01 and 00:03", text)
        self.assertLess(text.index("00:03"), text.index("00:05"))
        self.assertIn("stood down five minutes later", text)
        self.assertIn("each opened a defence platform", text)
        self.assertNotIn("The Order had ordered", text)
        steps = contest._timeline("Reef", events, "paranid", NAMES, 800)
        self.assertEqual([s["time"] for s in steps if "destroyed" in s["text"]], [60, 180, 800])

    def test_station_total_and_destroyer_use_their_actual_times(self):
        events = [loss(56400, kind="hit")]
        events += [loss(t, asset="station", owner="paranid", other="holyorder", name="PAR Factory")
                   for t in (58980, 60180, 66120)]
        events.append(loss(63480, name="PAR Odysseus E", owner="paranid", other="holyorder",
                           shipClass="ship_l", credits=20_000_000))
        story = combat._story(engagement(sorted(events, key=lambda e: e["time"])), 66540, True, "Losses", NAMES)
        text = " ".join([story["body"], *story["notes"]])
        self.assertIn("between 16:23 and 18:22", text)
        self.assertIn("15:40–18:29", story["body"])
        self.assertIn("destroyer was destroyed at 17:38", text)
        self.assertNotIn("three hours into the fighting", text)
        steps = story["facts"]["timeline"]
        self.assertEqual([b["time"] for b in steps], [58980, 60180, 63480, 66120])
        self.assertIn("Odysseus E", steps[2]["text"])
        for b in steps:
            self.assertNotRegex(b["text"], r"\d+:\d+")

    def test_timeline_keeps_boundary_times_and_skips_incomplete_records(self):
        state = engagement([loss(t + 59.99, asset="station", name="XEN Factory") for t in range(0, 480, 60)])
        story = combat._story(state, 480, False, "Losses", NAMES)
        steps = story["facts"]["timeline"]
        self.assertEqual(len(steps), 6)
        self.assertEqual((steps[0]["time"], steps[-1]["time"]), (59.99, 479.99))
        state["forces"]["xenon"]["lost"].pop()
        self.assertNotIn("timeline", combat._story(state, 480, False, "Losses", NAMES)["facts"])

    def test_burst_does_not_erase_significant_player_participation(self):
        state = engagement([loss(t, other="player") for t in range(1, 7)])
        opening = combat._story(state, 60, True, "Losses", NAMES)
        for t in range(80, 100):
            combat._add(state, loss(t))
        update = combat._story(state, 120, True, "Losses", NAMES, previous=opening["facts"])
        self.assertIn("Orbit Guild", update["title"])
        self.assertIn("Orbit Guild forces destroyed six Xenon ships", update["body"])
        self.assertEqual(len(update["facts"]["headlineLossIds"]), 6)

    def test_quiet_and_hit_only_updates_keep_the_last_loss_lead(self):
        state = engagement([loss(1, asset="station", name="XEN Wharf"), loss(10)])
        first = combat._story(state, 60, True, "Losses", NAMES)
        self.assertEqual(first["facts"]["angle"], "station")
        combat._add(state, loss(2400, name="XEN K", shipClass="ship_xl", credits=10_000_000))
        revised = combat._story(state, 2410, True, "Losses", NAMES, previous=first["facts"])
        self.assertIn("destroyer", revised["title"])
        combat._add(state, loss(2450, kind="hit"))
        hit = combat._story(state, 2460, True, "Losses", NAMES, previous=revised["facts"])
        final = combat._story(state, 2750, False, "Losses", NAMES, previous=hit["facts"])
        for copy in (hit, final):
            self.assertEqual(copy["title"], revised["title"])
            self.assertEqual(copy["facts"]["headlineAt"], revised["facts"]["headlineAt"])
        self.assertIn("No further fighting", final["body"])

    def test_civilian_lead_keeps_its_specifics_when_half_the_losses_are_traders(self):
        events = [loss(t, owner="teladi", other="xenon", name="TEL Vulture", purpose="trade") for t in (1, 200, 400, 600)]
        events += [loss(t, owner="argon", other="xenon", name="ARG Nova") for t in (800, 1200, 1500, 1800)]
        story = combat._story(engagement(events), 2400, False, "Losses", NAMES)
        self.assertIn("trade and mining ships", story["title"])

    def test_group_below_the_opposing_bill_keeps_both_tolls(self):
        events = [loss(t, name="XEN K", shipClass="ship_xl", credits=14_000_000) for t in (60, 180, 300)]
        events += [loss(320)] + [loss(t, owner="argon", other="xenon", name="ARG Nova", credits=3_000_000)
                                  for t in range(340, 360)]
        story = combat._story(engagement(events), 370, True, "Losses", NAMES)
        self.assertIn("Three Xenon destroyers", story["title"])
        self.assertIn("Reef", story["title"])
        self.assertIn("lost four ships", story["body"])
        self.assertIn("lost 20 ships", story["body"])

    def test_large_civilian_ships_use_their_actual_role(self):
        for role, word in (("largeminer", "mining ships"), ("freighter", "freighters"), (None, "civilian ships")):
            events = [loss(t, size="l", type=role, civil=True, owner="teladi", other="xenon", name="TEL Vessel")
                      for t in (1, 60, 120)]
            pick = angles.Fight("Reef", 0, 140, 120, True, events, None, NAMES).sequence()
            self.assertIn(word, pick["title"])
            self.assertIn("Reef", pick["title"])
            self.assertNotIn("capital", pick["title"] + " ".join(pick["lead"]))

    def test_campaign_keeps_context_before_orders(self):
        beat = contest._beat
        beats, timeline = [], []
        for i in range(5):
            for phase, kind, delta in (("beachhead", "launch", 0), ("retreat", "retreat", 600)):
                t = i * 1800 + delta
                beats.append(beat(t, kind, "argon", reason="expired", first=t))
                timeline.append(dict(time=t, phase=phase, timed=True, reason="expired"))
        beats += [beat(800, "control", "ownerless", "split"), beat(2500, "control", "split", "ownerless")]
        beats += [beat(3000+i, "order", "split", code=str(i), against=["argon"]) for i in range(3)]
        losses = contest._losses([(1400, "split", "argon", "ship", "s", False, 1_000_000),
                                  (1500, "argon", "split", "ship", "s", False, 2_000_000)], {"argon", "split"}, 0)
        _, body = contest._write("Eastern Reach", sorted(beats, key=lambda b: b["t"]), "split", NAMES,
                                 losses, timeline={("argon", "Eastern Reach"): timeline})
        self.assertIn("fifth Argon attack", body)
        self.assertIn("All five ended in withdrawal", body)
        self.assertIn("retook the sector", body)

    def test_factories_after_transfer_do_not_displace_or_redate_it(self):
        beats = [contest._beat(100, "control", "argon", "split")]
        beats += [contest._beat(t, "built", "argon", code=str(t), what="factory") for t in (160, 161)]
        losses = dict(sides={}, last=0)
        title, body = contest._write("Reef", beats, "argon", NAMES, losses)
        self.assertIn("takes Reef from Zyarth", title)
        self.assertIn("took Reef from", body)
        self.assertEqual(contest._published(beats, losses), 100)

    def test_paired_openings_do_not_hide_recent_events(self):
        beat, losses = contest._beat, dict(sides={}, last=0)
        opened = lambda t: [beat(t + i, "built", "teladi", code=str(i), what="factory") for i in (0, 1)]
        launch = beat(0, "launch", "teladi", first=0, reason="ready")
        for event, title in ((beat(600, "lost", "split", "teladi"), "loses station"),
                             (beat(600, "captured", "teladi", "split"), "acquires"),
                             (beat(600, "retreat", "teladi", reason="expired"), "pulls back")):
            beats = [launch, event, *opened(660)]
            with self.subTest(event=event["kind"]):
                told, body = contest._write("Reef", beats, "split", NAMES, losses)
                self.assertIn(title, told)
                self.assertNotIn("factories", told)
                self.assertEqual(contest._published(beats, losses), 600)

    def test_later_openings_recall_the_last_major_event(self):
        beat, losses = contest._beat, dict(sides={}, last=0)
        opened = [beat(4900 + i, "built", "teladi", code=str(i), what="factory") for i in (0, 1)]
        launch = beat(0, "launch", "teladi", first=0, reason="ready")
        for events, owner, text in (
                ([beat(700, "control", "teladi", "split"), beat(740, "end", "teladi", reason=None)], "teladi",
                 "About an hour and a quarter earlier, the Company took the sector from the Zyarth Patriarchy."),
                ([beat(700, "lost", "split", "teladi")], "split", "the Company destroyed a Zyarth station there. The Zyarth"),
                ([beat(700, "lost", "split", "unknown")], "split", "an unidentified attacker destroyed a Zyarth station there."),
                ([beat(700, "retreat", "teladi", reason="expired")], "split", "the Company began withdrawing")):
            with self.subTest(event=events[0]["kind"]):
                title, body = contest._write("Reef", [launch, *events, *opened], owner, NAMES, losses)
                self.assertIn("opens two factories", title)
                self.assertIn(text, body)
                self.assertEqual("holds the sector" in body, owner == "split")

    def test_mixed_capital_losses_name_the_most_important_ship(self):
        hulls = dict(carrier="TEL Condor Vanguard", destroyer="TEL Phoenix E", resupplier="TEL Stork Vanguard")
        def title(*types):
            events = [loss(1 + 60 * i, size="xl", type=t, owner="teladi", other="xenon", name=hulls[t],
                           credits=15_000_000) for i, t in enumerate(types)]
            return angles.Fight("Reef", 0, 400, 300, True, events, None, NAMES).sequence()["title"]
        for types in (("destroyer", "carrier", "resupplier"), ("resupplier", "destroyer", "carrier")):
            self.assertEqual(title(*types), "Teladi Condor Vanguard carrier and two other large ships lost at Reef in two minutes")
        self.assertIn("Condor Vanguard carrier and three other", title("destroyer", "destroyer", "carrier", "resupplier"))
        self.assertIn("Two Teladi destroyers and a Condor Vanguard", title("destroyer", "destroyer", "carrier"))

    def test_major_fighting_outranks_paired_factories_on_either_side_of_the_battle(self):
        beat = contest._beat
        rows = [(4920+i, "split", "teladi", "ship", "xl", False, 50_000_000) for i in range(12)]
        losses = contest._losses(rows, {"split", "teladi"}, 1)
        for t in (4900, 5000, 9000):
            beats = [beat(1, "launch", "teladi", first=0, reason="ready"),
                     beat(30, "retreat", "teladi", reason="expired")]
            beats.extend(beat(t+i, "built", "teladi", code=str(i), what="factory") for i in (0, 1))
            title, body = contest._write("Reef", beats, "split", NAMES, losses)
            if t == 9000:
                self.assertIn("opens two factories", title)
            else:
                self.assertIn("loses 12 ships", title)
                self.assertIn("600 million Cr", body)
                self.assertEqual(contest._published(beats, losses), 4931)
                self.assertEqual("two factories" in body, t == 4900)

    def test_valuation_is_not_repeated_unless_the_rounded_amounts_hide_different_losses(self):
        ships = [loss(t, name="TEL Phoenix E", owner="teladi", other="holyorder",
                      shipClass="ship_l", credits=14_000_000) for t in (1, 20, 40)]
        item = combat._story(engagement(ships), 60, True, "Losses", NAMES)
        self.assertEqual(item["facts"]["angle"], "sequence")
        self.assertEqual(item["body"].count("42 million Cr"), 1)
        with_extra = engagement(ships + [loss(50, credits=100_000)])
        item = combat._story(with_extra, 60, True, "Losses", NAMES)
        self.assertEqual(item["facts"]["credits"], 42_100_000)
        self.assertIn("Total losses", item["body"])

    def test_cost_comparison_agrees_with_number_of_ships(self):
        for n, expected in [(0, "loses two"), (1, "lone"), (2, "both Holy Order losses combined"),
                            (4, "all four Holy Order losses"), (19, "all 19 Holy Order losses")]:
            rows = [dict(code=str(i), time=i, owner="teladi", model="Phoenix E", sector="Reef",
                         asset="ship", size="l", civil=0, credits=15_000_000) for i in (1, 2)]
            rows.extend(dict(code=str(10+i), time=10+i, owner="holyorder", model="Theseus", sector="Reef",
                             asset="ship", size="s", civil=0, credits=100_000) for i in range(n))
            item = war._dispatch(rows, ["holyorder", "teladi"], NAMES, "war/test", 60)
            self.assertIn(expected, item["title"])
            if n == 0:
                self.assertEqual(item["body"].count("30 million Cr"), 1)

    def test_large_withdrawal_depends_on_own_toll(self):
        for destroyed in (0, 9, 10):
            toll = lambda n: dict(ships=n, stations=0, credits=0, unpriced=n)
            facts = dict(attacker="xenon", defenders=["split"], lost=toll(32), destroyed=toll(destroyed),
                         phase="retreat", steps=[["beachhead", 0, "ready"], ["retreat", 600, "expired"]],
                         shipsDestroyedByOwner={"split": min(9, destroyed), "teladi": max(0, destroyed-9)})
            item = dict(title="Xenon pulls back from Reef", time=600, location="Reef", facts=facts,
                        body="The Xenon ordered a withdrawal from Reef.")
            result = invasions.after_action(item, NAMES)
            self.assertIn("after losing 32 ships", result["title"])
            self.assertIn("after ten minutes", result["body"])

    def test_partial_trade_values_are_minimums(self):
        rows = [(t, "teladi", "xenon", value, "Trader", 0, str(t)) for t, value in enumerate((800000, 800000, 0))]
        item = war._trade_story(rows, "Reef", "trade/Reef", NAMES)
        self.assertIn("at least 1.6 million Cr", item["body"])
        self.assertNotIn("estimated at least", item["body"])
        draft = dict(title=item["title"], body=item["body"])
        self.assertEqual(rewrite.checked(draft, dict(current=item, earlier=[])), draft)
