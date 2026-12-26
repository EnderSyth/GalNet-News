from concurrent.futures import ThreadPoolExecutor
import json
import logging
import sqlite3
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen

import frontpage
import incidents
import server
from newsroom import Newsroom
from test_incidents import signal, shortage
from test_newsroom import sample


class MinuteTests(unittest.TestCase):
    def test_public_counts_exclude_intelligence_and_unwrap_private_contests(self):
        intel = dict(time=10, tag="Intel", location="Reef")
        battle = dict(time=12, tag="Battle", location="Reach")
        contest = dict(time=14, tag="Contest", location="Reef", dispatches=[intel, battle])
        self.assertEqual(frontpage.tally([intel, contest], 20, 2), {"Reef": 2})
        self.assertEqual(frontpage.tally([intel, contest], 20, 2, public=True), {"Reach": 1})
        contest.update(time=7300, facts=dict(public=dict(time=14)))
        self.assertEqual(frontpage.tally([contest], 7400, 2, public=True), {})
        self.assertEqual(frontpage.tally([contest], 7400, 2), {"Reef": 1})

    def setUp(self):
        self.desk = Newsroom(":memory:", model="test")
        self.addCleanup(self.desk.db.close)

    def send(self, stamp, events=()):
        self.assertTrue(self.desk.observe(dict(sample(stamp), incidents=events, watching=True)))
        return [a for a in self.desk.edition()["news"] if a["tag"] != "Briefing"]

    def test_rank_before_writing_and_queue_only_winners(self):
        with patch.object(incidents, "_shortage", wraps=incidents._shortage) as writer:
            self.assertFalse(self.send(10, [shortage(i, 10, str(i), sector="Busy", credits=240_000)
                                            for i in range(1, 20)]))
            self.assertFalse(self.send(45, [shortage(20, 45, "A", credits=9_000_000),
                                            shortage(21, 45, "B", credits=2_000_000)]))
            self.assertFalse(self.send(59, [shortage(22, 59, "A", credits=4_000_000)]))
            self.assertEqual(writer.call_count, 0)
            winner, = self.send(60)
            self.assertEqual(writer.call_count, 1)
        self.assertEqual(winner["location"], "Reef")
        self.assertEqual(winner["importance"], "Major")
        self.assertEqual(winner["facts"]["credits"], 6_000_000)
        self.assertEqual(winner["status"], "pending")
        self.assertIn("6 million Cr", winner["body"])
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM articles").fetchone()[0], 2)
        self.assertEqual(self.send(120), [winner])

    def test_legacy_fallback_and_repeat_ware_cooldown(self):
        self.send(10, [shortage(i, 10, str(i), credits=0) for i in range(1, 5)])
        report, = self.send(60)
        self.assertEqual(report["facts"]["stations"], 4)
        self.assertNotIn(" Cr", report["body"])
        self.send(65, [shortage(i, 65, str(i), sector="Void", credits=2_000_000) for i in range(5, 9)])
        self.assertEqual(self.send(120), [report])

    def test_battle_and_loss_rank_independently(self):
        self.send(20, [signal(i, 20, "hit", 2_000_000, sector="Crowded") for i in range(1, 15)] +
                  [signal(i, 20, "hit", 11_000_000, sector="Capital") for i in range(15, 20)] +
                  [signal(20, 20, "hit", 11_000_000, sector="Capital", code="AAA-015"),
                   signal(21, 20, credits=6_000_000), signal(22, 20, credits=25_000_000, sector="Border")])
        urgent, = self.send(60)
        self.assertEqual(urgent["location"], "Border")
        self.assertTrue(urgent["facts"]["flash"])
        news = {a["location"]: a for a in self.send(360)}
        self.assertEqual(set(news), {"Capital", "Reef", "Border", "Crowded"})
        self.assertEqual(news["Capital"]["facts"]["credits"], 55_000_000)
        self.assertEqual(news["Capital"]["facts"]["targets"], 5)
        self.assertEqual(news["Border"]["id"], urgent["id"])
        self.assertFalse(news["Border"]["facts"]["ongoing"])
        self.assertEqual(news["Reef"]["importance"], "Notable")

    def test_no_noise_or_false_sector_totals(self):
        self.send(59, [signal(i, 59, sector="Unknown Sector", credits=2_000_000) for i in range(1, 6)] +
                  [shortage(i, 59, str(i), credits=1_000) for i in range(6, 16)])
        self.assertFalse(self.send(60, [signal(16, 60, sector="Unknown Sector", credits=7_000_000)]))
        winner, = self.send(360)
        self.assertIn("several unidentified sectors", winner["body"])
        self.assertEqual(winner["facts"]["highestValue"], 7_000_000)
        self.assertEqual(winner["facts"]["credits"], 17_000_000)
        self.assertEqual(winner["facts"]["ships"], 6)

    def test_sector_owner_gets_local_battle_without_being_a_combatant(self):
        self.send(10, [dict(signal(i, 10, "hit", sector="Profit Center Alpha",
                                   owner="ministry", other="loanshark"), sectorOwner="teladi")
                       for i in range(1, 6)])
        self.send(360)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            app.service_actions()
            page = json.loads(app.response(2, "front", "teladi"))
        story, = page["news"]
        self.assertIn("teladi", story["channels"])
        self.assertNotIn("teladi", story["facts"]["factions"])
        self.assertEqual(story["location"], "Profit Center Alpha")

    def test_full_pool_before_filters_over_http_snapshot(self):
        self.send(600)
        for i in range(55):
            self.desk._store(self.desk.run, dict(time=500+i, title=str(i), tag="Shortage", body="test",
                            channels=["argon"], location=str(i), facts=dict(stations=1)), i)
        self.desk._store(self.desk.run, dict(time=400, title="Treaty", tag="Diplomacy", body="test",
                         channels=["boron"], location="BOR"), 1)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            app.service_actions()
            self.assertEqual(json.loads(app.body)["news"][0]["title"], "Treaty")
            self.assertEqual(len(json.loads(app.response(2, "all", ""))["news"]), 57)
            self.assertEqual(len(json.loads(app.response(2, "major", "boron"))["news"]), 1)
            self.assertEqual(len(json.loads(app.response(2, "major", "argon"))["news"]), 0)
            self.assertEqual(json.loads(app.response(2, "front", "boron"))["wire"], [])

    def test_pages_rest_without_readers_while_recording_continues(self):
        self.send(600)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            app.service_actions()
            old = app.publication
            app.last_read -= server.IDLE + 1
            self.send(700)
            app.next_sample = 0
            app.service_actions()
            self.assertIs(app.publication, old)
            self.assertEqual(self.desk.frame["time"], 700)
            # A returning reader waits for current pages instead of getting the old ones.
            with ThreadPoolExecutor(1) as pool:
                reader = pool.submit(lambda: (app.wake(), json.loads(app.body)["time"])[1])
                while not reader.done():
                    app.next_sample = 0
                    app.service_actions()
                self.assertEqual(reader.result(), 700)

    def test_balance_alone_wakes_market_and_keeps_it_after_other_pages_expire(self):
        self.send(600)
        self.desk.db.execute("INSERT INTO trade_sale VALUES(?,?,?,?,?,?,?)",
                             (self.desk.run, 590, 'argon', 'boron', 0, 25, 'energycells'))
        with (server.Companion(self.desk, ("127.0.0.1", 0)) as app,
              patch.object(server, "snapshot", return_value=None), ThreadPoolExecutor(2) as pool):
            def read(page):
                url = f"http://127.0.0.1:{app.server_port}/snapshot?hours=2&view=front&channel=&page={page}"
                app.timeout = 1
                handler = pool.submit(app.handle_request)
                def fetch():
                    with urlopen(url, timeout=4) as response:
                        return json.load(response)["strategy"]
                reader = pool.submit(fetch)
                while not reader.done():
                    app.next_sample = 0
                    app.service_actions()
                    time.sleep(.005)
                handler.result(timeout=2)
                return reader.result()
            app.service_actions()
            expected = [['argon', 'boron', 1, 400, 0]]
            self.assertEqual(read('balance')['market']['sales']['pairs'], expected)
            app.last_market -= server.IDLE + 1
            app.next_sample = 0
            app.service_actions()
            self.assertNotIn('market', read('strength'))
            self.assertFalse(app.ledger[-2])
            self.assertEqual(read('balance')['market']['sales']['pairs'], expected)
            self.assertTrue(app.ledger[-2])

    def test_timeout_after_idle_withholds_old_news_but_keeps_the_map(self):
        now = int(time.time() * 1000)
        self.desk.observe(sample(600, session="42-1", published=now))
        live = dict(session="42-2", time=700, loaded=now - 1)
        with (server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None),
              patch.object(server.livemap, "snapshot", return_value=live), ThreadPoolExecutor(1) as pool):
            def get(path):
                request = pool.submit(app.handle_request)
                with urlopen(f"http://127.0.0.1:{app.server_port}{path}", timeout=3) as response:
                    data = json.load(response)
                request.result(timeout=3)
                return data
            app.service_actions()
            self.assertFalse(app.publication[0]["stale"])
            app.last_read -= server.IDLE + 1
            self.desk.observe(sample(700, session="42-2", published=now + 1))
            app.next_sample = 0
            app.service_actions()
            with patch.object(app.refreshed, "wait", return_value=False):
                self.assertIsNone(get("/snapshot"))
                self.assertEqual(get("/map/frame"), dict(live=live, news=None))
            app.next_sample = 0
            app.service_actions()
            self.assertEqual(get("/snapshot")["session"], "42-2")
            self.assertEqual(get("/map/frame")["news"]["session"], "42-2")

    def test_repeated_database_errors_are_logged_once(self):
        self.send(600)
        with (server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None),
              patch.object(self.desk, "edition", side_effect=sqlite3.OperationalError("full")),
              self.assertLogs(level="ERROR") as logs):
            for _ in range(3):
                app.next_sample = 0
                app.service_actions()
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(app.body, b"null")

    def test_stages_are_timed_only_with_debug_logging(self):
        self.send(600)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            with patch.object(logging.root, "level", logging.INFO):
                app.service_actions()
            self.assertEqual(app.timings, {})
            with self.assertLogs(level="DEBUG") as logs:
                app.next_sample = app.next_report = 0
                app.version = app.ledger = None
                app.service_actions()
                app.next_sample = app.next_report = 0
                app.service_actions()
        self.assertRegex(logs.output[-1], r"record 1x [\d.]+ / [\d.]+, edition 1x .*, war 1x")


class FrontPageTests(unittest.TestCase):
    def test_minor_participant_keeps_archive_entry_but_not_headline_or_wire(self):
        tharka = dict(id=1, title="21 ships lost", tag="Losses", location="Tharka's Cascade XV",
                      time=900, importance="Major", channels=["teladi", "terran", "xenon", "split"],
                      facts=dict(credits=29_945_650, sectorOwner="xenon", attacker="xenon", victim="terran",
                                 byOwner=dict(teladi=2_229_187, terran=20_949_422, xenon=6_767_041)))
        chips = dict(id=2, title="Microchips", tag="Shortage", location="Bright Promise",
                     time=890, importance="Notable", channels=["teladi"],
                     facts=dict(credits=44_230_836, sectorOwner="teladi", operators=["teladi"]))
        pool = [tharka, chips]
        for channel in ("teladi", "split"):
            self.assertNotIn(tharka, frontpage.select(pool, 960, 2, "front", channel))
            self.assertNotIn(tharka, frontpage.select(pool, 960, 2, "major", channel))
            self.assertIn(tharka, frontpage.select(pool, 960, 2, "all", channel))
        for channel in ("", "xenon", "terran"):
            self.assertEqual(frontpage.select(pool, 960, 2, "front", channel)[0], tharka)
        self.assertEqual(frontpage.select(pool, 960, 2, "front", "teladi"), [chips])
        self.assertEqual(frontpage.wire(pool, 960, 2, [], channel="teladi"), [chips])
        self.assertEqual(frontpage.wire(pool, 960, 2, [], channel="terran"), [tharka])

    def test_channel_uses_exact_share_and_protects_strategic_losses(self):
        def eligible(amount, **extra):
            item = dict(tag="Losses", channels=["teladi"], facts=dict(
                byOwner=dict(teladi=amount, terran=60_000_003), **extra))
            return frontpage.channel_story(item, "teladi")
        self.assertFalse(eligible(19_999_999))
        self.assertTrue(eligible(20_000_000))
        self.assertTrue(eligible(0, sectorOwner="teladi"))
        self.assertTrue(eligible(0, attacker="teladi"))
        self.assertTrue(eligible(0, ships=57, killsByFaction={"teladi": 32}))
        self.assertFalse(eligible(0, ships=20, killsByFaction={"teladi": 10}))
        self.assertFalse(eligible(0, ships=4, killsByFaction={"teladi": 4}))
        self.assertTrue(eligible(1, victim="teladi", shipClass="ship_l"))
        self.assertTrue(eligible(1, lossesByOwner={"teladi": {"stations": 1}}))
        for value, expected in [(2_499_999, False), (2_500_000, True)]:
            facts = dict(byOwner=dict(teladi=value, xenon=7_500_000))
            self.assertEqual(frontpage.channel_story(dict(tag="Battle", channels=["teladi"], facts=facts),
                                                     "teladi"), expected)

    def test_faction_desk_ranks_own_loss_and_domestic_shortage_over_remote_exposure(self):
        battle = dict(id=1, title="Battle", tag="Battle", time=600, importance="Major", location="Matrix",
                      channels=["teladi", "xenon"], facts=dict(credits=68_665_258, sectorOwner="xenon",
                                                            byOwner={"teladi": 4_209_024}))
        chips = dict(id=2, title="Microchips", tag="Shortage", time=600, importance="Notable",
                     location="Bright Promise", channels=["teladi"],
                     facts=dict(credits=44_230_836, sectorOwner="teladi", operators=["teladi"]))
        pool = [battle, chips]
        self.assertEqual(frontpage.select(pool, 600, 2, "front", "teladi"), [chips, battle])
        self.assertEqual(frontpage.select(pool, 600, 2, "front", ""), pool)

    def test_fresh_fleet_loss_displaces_older_station_report(self):
        pool = [dict(tag="Losses", id=i, title=str(i), time=1200-age*60, location=str(i),
                     importance="Major", channels=[], facts=dict(credits=value, stations=stations))
                for i, (age, value, stations) in enumerate([
                    (0, 145_999_563, 0), (7, 634_327, 1), (9, 392_418, 1)])]
        self.assertEqual(frontpage.select(pool, 1200, 2, "front", ""), pool[:2])
        self.assertEqual(frontpage.select(pool, 1200, 2, "all", ""), pool)

    def test_a_sector_story_leads_only_for_its_principals(self):
        story = dict(id=1, time=1000, tag="Contest", importance="Major", location="Reef", title="Teladi ends the operation",
                     channels=["teladi", "xenon"], facts=dict(parties=["freesplit", "teladi", "xenon"], sectorOwner="freesplit",
                                                              principals=["freesplit", "teladi"], credits=95e6))
        war = dict(id=2, time=1000, tag="War", importance="Major", location="Sol", title="Zyarth destroys 190",
                   channels=["split", "xenon"], facts=dict(sides={"xenon": {}, "split": {}}, credits=245e6))
        front = lambda channel, *pool: [n["id"] for n in frontpage.select(list(pool), 1000, 2, "front", channel)]
        self.assertEqual(front("xenon", story, war), [2, 1])
        self.assertEqual(front("", story, war), [1, 2])
        self.assertGreater(frontpage.rank(story, 1000, None, "teladi"), frontpage.rank(war, 1000, None, "teladi"))
        del story["facts"]["principals"]
        self.assertEqual(front("xenon", story, war), [1, 2], "stories saved before the field keep their rank")

    def test_a_linked_battle_does_not_hide_another_war_or_a_bigger_battle(self):
        def fight(id, time, sector, attacker, victim, credits, **facts):
            return dict(id=id, time=time, tag="Losses", importance="Major", location=sector, title=str(id), channels=["xenon"],
                        facts=dict(facts, attacker=attacker, victim=victim, credits=credits, byOwner={victim: credits}))
        def front(later, earlier):
            return [n["id"] for n in frontpage.select([later, earlier], 1100, 2, "front", "")]
        later = fight(2, 1100, "Sol", "xenon", "terran", 25e6, sectors=["Sol", "Reef"])
        self.assertEqual(front(later, fight(1, 1000, "Reef", "xenon", "terran", 21e6)), [2])
        self.assertEqual(front(later, fight(1, 1000, "Reef", "xenon", "terran", 150e6)), [1, 2])
        self.assertIn(1, front(later, fight(1, 1000, "Reef", "xenon", "argon", 21e6)))

    def test_earlier_battle_never_returns_after_outcome(self):
        pool = [dict(tag=tag, title=str(i), id=i, time=900-i, location=location,
                     importance="Notable", channels=[], facts=dict(credits=cost)) for i, (tag, location, cost) in
                enumerate([("Losses", "A", 12_000_000), ("Losses", "B", 9_000_000), ("Battle", "B", 50_000_000)])]
        self.assertEqual(frontpage.select(pool, 1000, 2, "front", ""), pool[:2])
        self.assertEqual(frontpage.select(pool, 1000, 2, "all", ""), pool)

    def test_six_distinct_leads_and_no_routine_or_duplicate_location(self):
        tags = ["Diplomacy", "Dispatch", "Defence", "Battle", "Losses", "Battle"] + ["Shortage"] * 50
        pool = [dict(id=i, title=str(i), tag=tag, time=100+i, location=str(i), channels=[],
                     importance="Notable") for i, tag in enumerate(tags)]
        pool[5]["location"] = pool[4]["location"]
        pool[-1]["importance"] = "Routine"
        page = frontpage.select(pool, 250, 2, "front", "")
        self.assertEqual(len(page), 6)
        self.assertEqual(len({i["tag"] for i in page}), 6)
        self.assertEqual(len({i["location"] for i in page}), 6)
        self.assertNotIn(pool[-1], page)
        self.assertEqual(len(frontpage.select(pool[6:], 250, 2, "front", "")), 1)
        self.assertFalse(frontpage.select(pool, 4000, 1, "front", ""))
