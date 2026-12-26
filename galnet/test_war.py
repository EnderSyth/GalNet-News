import json
import sqlite3
import tempfile
import zlib
from pathlib import Path
import unittest
from unittest import mock
from unittest.mock import patch

import battle
import combat
import contest
import frontpage
import gamedata
import intel
import server
import war
from newsroom import FACTIONS, Newsroom
from test_newsroom import sample
from test_incidents import signal
from test_territory import change

NAMES = {k: n for k, (_, n) in FACTIONS.items()}


class WarTests(unittest.TestCase):
    def setUp(self):
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.seq = self.shot = 0

    def frame(self, t, events=(), **extra):
        for e in events:
            self.seq += 1
            e["seq"] = self.seq
        self.shot += 1
        self.desk.observe(dict(sample(t, published=self.shot), incidents=list(events), watching=True, **extra), now=self.shot)

    def event(self, kind, t, code, name, owner="paranid", other="xenon", credits=1_000_000, sector="Reef", **more):
        return dict(kind=kind, time=t, code=code, name=name, owner=owner, other=other, credits=credits,
                    sector=sector, asset=more.pop("asset", "ship"), **more)

    def stories(self, tag):
        return [n for n in self.desk.edition(8, 200)["news"] if n["tag"] == tag]

    def fight(self, t=60):
        self.frame(t - 10)
        ships = [("PAR-001", "Expeditionary Force Zeus E", 60_000_000), ("PAR-002", "Expeditionary Force Odysseus E", 30_000_000)]
        ships += [(f"PAR-{i:03}", "Fighter Squadron Theseus Vanguard", 1_500_000) for i in range(3, 9)]
        hits = [self.event("hit", t + i, c, f"PAR {n}", credits=v, crew=20) for i, (c, n, v) in enumerate(ships)]
        hits += [self.event("hit", t, f"XEN-{i:03}", "XEN Raiding Party M", "xenon", "paranid", 300_000) for i in range(4)]
        # Loss names no longer carry the ship's job.
        lost = [self.event("loss", t + 20 + i, c, "PAR " + " ".join(n.split(" ")[2:]), credits=0)
                for i, (c, n, v) in enumerate(ships)]
        self.frame(t + 40, hits + lost)
        self.frame(t + 70)

    def test_all_observed_targets_destroyed_cannot_prove_a_fleet_wipeout(self):
        self.fight()
        story, = self.stories("Losses")
        self.assertEqual(story["title"], "Xenon destroys Paranid Zeus E carrier in Reef")
        self.assertIn("lost eight ships", story["body"])
        self.assertIn("A Paranid Odysseus E destroyer was destroyed", story["body"])
        self.assertNotIn("Every Paranid ship", story["body"])
        self.assertFalse(any("came under fire and survived" in n for n in story["notes"]))
        self.assertEqual(story["facts"]["forces"]["xenon"]["seen"], 4)
        self.assertTrue(any("About 160 people were aboard" in n for n in story["notes"]))
        self.assertEqual(story["facts"]["outcome"]["kind"], "one-sided")
        self.assertEqual(story["facts"]["forces"]["paranid"], {"seen": 8, "lost": 8})

    def test_even_fight_is_not_a_rout(self):
        lost = lambda f, n: [dict(time=i, code=f + str(i), asset="ship", owner=f, name="", role=None, size="s",
                                  type="fighter", credits=100, other="xenon" if f == "argon" else "argon")
                             for i in range(n)]
        forces = {f: dict(hulls={str(i): 1 for i in range(9)}, lost=lost(f, n)) for f, n in (("argon", 5), ("xenon", 4))}
        self.assertEqual(battle.shape(forces)["kind"], "costly")
        miners = {"xenon": dict(hulls={str(i): 1 for i in range(6)}, lost=[dict(e, type="miner") for e in lost("xenon", 6)])}
        self.assertEqual(battle.shape(miners)["kind"], "one-sided")

    def test_victory_requires_confirmed_kills(self):
        def fight(killers):
            lost = [dict(time=i, asset="ship", owner="paranid", other=f, credits=100,
                         name="", type="fighter", size="s", role=None, crew=None) for i, f in enumerate(killers)]
            return {"paranid": dict(hulls={i: 1 for i in range(len(lost))}, lost=lost)}
        for killers in (["xenon"] + ["unknown"] * 4, ["xenon", "argon"] * 2):
            self.assertIsNone(battle.shape(fight(killers)))
        forces = fight(["xenon"] * 3 + ["unknown", "argon"])
        result = battle.shape(forces)
        self.assertFalse(result["sole"])
        self.assertNotEqual(result["kind"], "rout")
        self.assertIn("Xenon destroyed three of them.", battle.describe(forces, result, NAMES.get))

    def test_tiles_count_distinct_targets_excluding_confirmed_losses(self):
        self.fight()
        facts = self.stories("Losses")[0]["facts"]
        self.assertEqual(facts["lossesByOwner"], {"paranid": {"ships": 8, "stations": 0}})
        self.assertEqual(facts["underFireByOwner"], {"xenon": 4})

    def test_pre_ledger_save_inherits_verified_tiles_and_only_pre_save_losses(self):
        self.fight()
        saved = self.desk.war(8)["fronts"]
        db = self.desk.db
        db.execute("""UPDATE articles SET original=json_remove(original,
                    '$.facts.lossesByOwner','$.facts.underFireByOwner')""")
        self.desk.remember_save(self.desk.run, "old", 130)
        archive = sqlite3.connect(":memory:")
        self.addCleanup(archive.close)
        db.backup(archive)
        db.execute("DELETE FROM saved_war")
        self.frame(200, [self.event("loss", 190, "PAR-999", "PAR Zeus E")])
        self.desk.observe(sample(350, session="reload", published=20), now=20)
        for _ in range(2):
            self.desk.restore_save(self.desk.run, "old", 130)
            self.assertEqual(self.desk.war(8)["fronts"], saved)
        facts = self.stories("Losses")[0]["facts"]
        self.assertEqual(facts["lossesByOwner"]["paranid"]["ships"], 8)
        self.assertEqual(facts["underFireByOwner"], {"xenon": 4})
        db.execute("DELETE FROM events WHERE kind='loss' AND subject='PAR-002'")
        self.assertNotIn("lossesByOwner", self.stories("Losses")[0]["facts"])
        original = db.execute("SELECT original FROM articles ORDER BY id").fetchall()
        self.assertEqual(len(self.desk.restore_charts(archive)), 1)
        self.assertEqual(self.desk.restore_charts(archive), [])
        self.assertEqual(self.stories("Losses")[0]["facts"]["underFireByOwner"], {"xenon": 4})
        self.assertEqual(db.execute("SELECT original FROM articles ORDER BY id").fetchall(), original)

    def test_thread_links_respect_the_current_range_without_mutating_the_pool(self):
        self.frame(7500)
        link = dict(id=1, tag="Battle", time=3000, title="Earlier", location="Reef", channels=[])
        latest = dict(link, id=2, time=7400, title="Later", thread=[link])
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app:
            app.publication = (self.desk.frame, [latest, link], {})
            def links(hours):
                return json.loads(app.response(hours, "all", ""))["news"][0]["thread"]
            self.assertEqual(links(1), [])
            self.assertEqual(links(2), [link])

    def test_raid_across_sectors_is_one_linked_story(self):
        self.frame(50)
        for t, sector in ((60, "Reef"), (180, "Sol")):
            self.frame(t + 10, [self.event("hit", t, f"XEN-{i:03}", "XEN M", "xenon", "argon", sector=sector) for i in range(4)]
                       + [self.event("loss", t + 5, f"ARG-{t}{i}", "ARG Nova", "argon", credits=9_000_000, sector=sector) for i in range(2)])
        self.frame(550)
        latest = self.stories("Losses")[0]
        self.assertEqual(latest["location"], "Sol")
        self.assertIn("At least 4 of the same Xenon ships had already fought in Reef.", latest["notes"])
        self.assertEqual(latest["facts"]["sectors"], ["Sol", "Reef"])
        front = frontpage.select(self.desk.edition(8, 200)["news"], 550, 2, "front", "")
        self.assertEqual([n["location"] for n in front if n["tag"] == "Losses"], ["Sol"])
        self.assertEqual(latest["thread"][0]["location"], "Reef")

    def test_trade_warning_grows_in_place(self):
        self.frame(50)
        def raid(t, code, owner="teladi", cargo=0):
            self.frame(t + 5, [self.event("hit", t, code, "TEL Food Trader Boa", owner, credits=900_000, purpose="trade", crew=4,
                                          cargo="Wheat", cargoAmount=500, cargoCredits=cargo),
                               self.event("loss", t + 1, code, "TEL Boa", owner)])
            self.frame(t + 70)
        raid(60, "TEL-001")
        raid(660, "TEL-002")
        self.assertFalse(self.stories("Trade"))
        self.desk.db.execute("INSERT INTO stock_latest VALUES(?,?,?,?,?)", (self.desk.run, "S1", "hullparts", 1200, json.dumps(
            dict(sector="Reef", name="Hull Parts", credits=1000, active=True, owner="teladi", code="S1", other="hullparts",
                 target=10, current=0, incoming=0, uncovered=10, units=10, time=1200))))
        raid(1260, "TEL-003", cargo=40_000)
        story, = self.stories("Trade")
        self.assertIn("Stations within one jump are short of Hull Parts.", story["notes"])
        self.assertEqual(story["title"], "Xenon raids cost Teladi 3 ships in Reef")
        self.assertIn("The Teladi Company lost three ships to the Xenon", story["body"])
        self.assertIn("cargo was worth at least 40,000 Cr", story["body"])
        self.assertIn("The last ship lost was a food trader.", story["notes"])
        raid(1860, "TEL-004")
        story, = self.stories("Trade")
        self.assertEqual(story["facts"]["ships"], 4)
        raid(2460, "SCA-001", "scaleplate")
        self.assertEqual(self.stories("Trade")[0]["facts"]["ships"], 4)
        self.assertEqual(self.desk.war(2)["sectors"]["Reef"]["civil"], 4)
        raid(3900, "TEL-005")
        update, = self.stories("Trade")
        self.assertEqual((update["id"], update["facts"]["ships"], update["facts"]["start"]), (story["id"], 4, 661))
        raid(6900, "TEL-006")
        self.assertEqual(self.stories("Trade")[0]["time"], 3901)

    def test_balance_requires_40m_on_one_side_and_complete_values(self):
        self.frame(50)
        for i in range(5):
            war.log(self.desk.db, self.desk.run, self.event("loss", 60+i, str(i), "PAR Nova",
                    sector="Sol" if i else "Reef", credits=6_000_000))
        war.log(self.desk.db, self.desk.run, self.event("loss", 75, "X", "XEN K", "xenon", "paranid", 10_000_000))
        self.assertFalse(list(war.balance(self.desk.db, self.desk.run, 300, NAMES)))
        war.log(self.desk.db, self.desk.run, self.event("loss", 76, "P", "PAR Nova", credits=10_000_000))
        self.assertTrue(list(war.balance(self.desk.db, self.desk.run, 300, NAMES)))
        war.log(self.desk.db, self.desk.run, self.event("loss", 77, "Q", "PAR Nova", credits=0))
        self.assertFalse(list(war.balance(self.desk.db, self.desk.run, 300, NAMES)))

    def test_losses_group_unique_destructions_within_window(self):
        self.frame(50)
        def record(t, code, **extra):
            war.log(self.desk.db, self.desk.run, self.event("loss", t, code, "", **extra))
        record(60, "expired")
        record(61, "one", shipClass="ship_m")
        record(61, "one", shipClass="ship_m")
        record(62, "two", shipClass="ship_m", credits=0)
        record(63, "three", other="unknown", sector="Unknown Sector", asset="station")
        record(70, "four", shipClass="ship_xl", other="paranid")
        record(71, "future")
        ledger = war.footing(self.desk.db, self.desk.run, 60, 70)
        groups = {g["hull"]: g for g in ledger["losses"]}
        self.assertEqual(groups["m"], dict(owner="paranid", sector="Reef", attacker="xenon",
                                            hull="m", count=2, credits=1_000_000, unpriced=1, unknown=2,
                                            largest=dict(code="one", model="", credits=1_000_000)))
        self.assertEqual(groups["station"]["attacker"], "unknown")
        self.assertEqual(groups["xl"]["attacker"], "paranid")
        self.assertEqual(sum(g["count"] for g in ledger["losses"]), 4)
        self.assertEqual(ledger["sectors"]["Reef"]["ships"], 3)
        self.assertEqual(ledger["fronts"][0]["sides"]["paranid"]["ships"], 2)

    def test_empty_save_boundaries_survive_quiet_forks_and_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "war.sqlite3"
            desk = Newsroom(path)
            def step(session, t, *events):
                desk.observe(dict(sample(t, session=session), watching=True, incidents=list(events)))
            def load(session, name, stamp):
                step(session, stamp+1)
                desk.restore_save(desk.run, name, stamp)
                self.assertEqual(desk.war(2)["losses"], [])
            try:
                step("a", 10, change(1, 10, "argon", "boron"))
                step("a", 60)
                desk.remember_save(desk.run, "first", 60)
                self.assertEqual(desk.db.execute("SELECT count(*) FROM saved_war").fetchone()[0], 1)
                step("a", 90, signal(2, 90))
                step("a", 120)
                desk.remember_save(desk.run, "old-quick", 120)
                step("a", 150, signal(3, 150))
                step("a", 180)
                desk.remember_save(desk.run, "old-009", 180)
                load("b", "first", 60)
                step("b", 120)
                desk.remember_save(desk.run, "new-quick", 120)
                step("b", 180)
                desk.remember_save(desk.run, "new-009", 180)
                # Before the fix an empty ledger had no blob. Replay must
                # respect the initial fork even with no events on branch b.
                desk.db.execute("DELETE FROM saved_war WHERE fingerprint='new-quick'")
                load("c", "new-quick", 120)
                load("d", "new-009", 180)
                step("d", 200, signal(1, 200, code="NEW-001", credits=123))
                desk.db.close()
                desk = Newsroom(path)
                self.assertEqual([g["credits"] for g in desk.war(2)["losses"]], [123])
            finally:
                desk.db.close()

    def test_ship_roles_and_value_survive_saved_edition(self):
        self.frame(10)
        self.frame(60, [self.event("loss", 20, "XEN-111", "XEN K", purpose="fight", credits=3000),
                        self.event("loss", 30, "AAA-222", "Trader", purpose="trade", credits=2000)])
        desk = self.desk
        desk.remember_save(desk.run, "point", 60)
        desk.observe(sample(61, session="b"))
        desk.restore_save(desk.run, "point", 60)
        groups = desk.war(1)["losses"]
        self.assertEqual(sum(g.get("civilian", 0) for g in groups), 1)
        self.assertEqual(sum(g.get("military", 0) for g in groups), 1)
        self.assertEqual(max(g["largest"]["credits"] for g in groups), 3000)

    def test_legacy_save_recovers_only_the_matching_hull(self):
        self.frame(10)
        self.frame(60, [self.event("loss", 20, "ABC-001", "TER Syn", credits=3000)])
        desk = self.desk
        desk.remember_save(desk.run, "old", 60)
        payload, = desk.db.execute("SELECT payload FROM saved_war").fetchone()
        old = [row[:11] for row in json.loads(zlib.decompress(payload))]
        desk.db.execute("UPDATE saved_war SET payload=?", (zlib.compress(json.dumps(old).encode()),))
        desk.observe(sample(61, session="b"))
        desk.restore_save(desk.run, "old", 60)
        record, = desk.war(1)["losses"]
        self.assertEqual(record["largest"]["model"], "Syn")
        self.assertEqual(record["military"], 1)
        # A different timestamp must not borrow the details of the same ID.
        desk.db.execute("UPDATE war_log SET model=NULL, duty=NULL, time=21")
        war.recover_hulls(desk.db, desk.run)
        record, = desk.war(1)["losses"]
        self.assertEqual(record["largest"]["model"], "")
        self.assertEqual(record["unknown"], 1)

    def test_ownerless_loss_returns_to_the_player_only_after_a_player_hit(self):
        self.frame(10)
        self.frame(60, [
            self.event("hit", 12, "OWN-001", "BOR Mako", "player", "khaak"),
            self.event("loss", 20, "OWN-001", "Mako", "ownerless", "ownerless"),
            # Captured before it was lost, and never seen in player hands.
            self.event("hit", 13, "CAP-001", "BOR Mako", "player", "khaak"),
            self.event("hit", 14, "CAP-001", "BOR Mako", "khaak", "boron"),
            self.event("loss", 21, "CAP-001", "Mako", "ownerless", "boron"),
            self.event("loss", 22, "OLD-001", "Mako", "ownerless", "boron")])
        desk, owners = self.desk, lambda run: dict(self.desk.db.execute(
            "SELECT code, owner FROM war_log WHERE run=?", (run,)))
        wanted = {"OWN-001": "player", "CAP-001": "ownerless", "OLD-001": "ownerless"}
        # The save keeps the wrong owner. Loading it must repair the new run as well.
        desk.remember_save(desk.run, "old", 60)
        war.recover_owners(desk.db, desk.run)
        self.assertEqual(owners(desk.run), wanted)
        desk.observe(sample(61, session="b"))
        desk.restore_save(desk.run, "old", 60)
        self.assertEqual(owners(desk.run), wanted)
        # The hit can predate the links between saves, as in a history begun by an older version.
        desk.db.execute("UPDATE war_log SET owner='ownerless'")
        desk.db.execute("DELETE FROM collection_parents")
        desk.db.execute("DELETE FROM inherited")
        war.recover_owners(desk.db, desk.run)
        self.assertEqual(owners(desk.run), wanted)

    def test_a_siege_continued_after_loading_keeps_the_value_from_before_the_save(self):
        def siege(kind, t, credits):
            return self.event(kind, t, "STA-001", "PAR Factory", credits=credits, asset="station")
        self.frame(10)
        self.frame(60, [siege("hit", 20, 30_000_000), siege("hit", 50, 9_000_000)])
        desk = self.desk
        desk.remember_save(desk.run, "save", 60)
        self.frame(61, session="b")
        # The loss can arrive before the save is recognised.
        self.frame(75, [siege("hit", 66, 2_000_000), siege("loss", 70, 0)], session="b")
        ledger = lambda: desk.db.execute("SELECT credits FROM war_log WHERE run=?", (desk.run,)).fetchone()[0]
        self.assertEqual(ledger(), 2_000_000)
        desk.restore_save(desk.run, "save", 60)
        self.assertEqual(ledger(), 30_000_000)
        self.frame(120, session="b")
        fight = lambda: json.loads(desk.db.execute("SELECT state FROM engagements WHERE run=?", (desk.run,)).fetchone()[0])
        self.assertEqual(fight()["totals"], {"paranid": 30_000_000})
        report, = self.stories("Losses")
        self.assertIn("30 million Cr", report["body"])
        # An open fight from an older version is corrected with everything that depends on its losses.
        old = fight()
        for e in (old["highest"], old["site"], old["forces"]["paranid"]["lost"][0]):
            e["credits"] = 2_000_000
        old.update(totals={"paranid": 2_000_000}, periodCredits=2_000_000, announced=2_000_000)
        desk.db.execute("UPDATE engagements SET state=?", (json.dumps(old),))
        combat.revalue_fights(desk.db, desk.run)
        wanted = fight()
        self.assertEqual((wanted["totals"]["paranid"], wanted["periodCredits"], wanted["announced"],
                          wanted["highest"]["credits"], wanted["site"]["credits"]), (30_000_000,) * 5)

    def test_top_reports_exclude_covered_losses_without_hiding_third_party_news(self):
        self.frame(10)
        war.log(self.desk.db, self.desk.run, self.event("loss", 20, "TER-001", "TER Osaka",
                                                      "terran", "xenon", 100))
        common = dict(location="Reef", channels=["terran","xenon"], importance="Major", title="Report")
        local = dict(common, id=1, time=30, tag="Losses", facts=dict(start=15, lastContact=20, ships=1,
                     stations=0, credits=100, byOwner={"terran":100}, factions=["terran","xenon","scaleplate"]))
        summary = dict(common, id=2, time=60, tag="War", facts=dict(start=10, lastContact=60, credits=200,
                       sectors=["Reef"], sides={"xenon":{}, "terran":{}}, breakdown={"Reef":{}}))
        joined = war.join_reports(self.desk.db, self.desk.run, [summary, local])
        self.assertEqual(len(joined), 2)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app:
            app.publication = (dict(self.desk.frame, time=61), joined, {})
            page = json.loads(app.response(2, "all", "", True))
            self.assertEqual([i["id"] for i in page["lossReports"]], [2])
            self.assertEqual(len(page["news"]), 2)

    def test_panel_adds_breakdown_only_on_request_and_links_full_archive(self):
        self.fight()
        path = "/snapshot?hours=2&view=front&channel=teladi&losses=1"
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            app.service_actions()
            panel = json.loads(app.response(*server.RANGES[path]))
            plain = json.loads(app.response(2, "front", "teladi"))
            all_news = json.loads(app.response(2, "all", ""))["news"]
        self.assertNotIn("lossReports", plain)
        self.assertNotIn("losses", plain["war"])
        self.assertEqual(plain["news"], panel["news"])
        self.assertEqual(sum(group["count"] for group in panel["war"]["losses"]), 8)
        story, = panel["lossReports"]
        self.assertEqual(story["id"], next(n["id"] for n in all_news if n["tag"] == "Losses"))
        self.assertEqual(story["facts"]["byOwner"], {"paranid": 99_000_000})

    def test_loss_links_keep_the_station_lost_label(self):
        self.frame(10)
        self.frame(20, [self.event("loss", 20, "PAR-101", "Shipyard", asset="station", credits=30_000_000)])
        self.frame(360)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app, patch.object(server, "snapshot", return_value=None):
            app.service_actions()
            story, = json.loads(app.response(2, "all", "", losses=True))["lossReports"]
            self.assertEqual((story["tag"], story["facts"]["stations"]), ("Losses", 1))

    def test_freighters_do_not_make_a_capital_loss(self):
        self.frame(10)
        freighter = self.event("loss", 20, "PAR-001", "PAR Helios E", shipClass="ship_l",
                               purpose="trade", credits=7_300_000)
        self.assertFalse(gamedata.capital(dict(freighter, purpose="other")))
        self.assertFalse(gamedata.capital(dict(freighter, name="Custom vessel")))
        self.assertTrue(gamedata.capital(dict(freighter, name="PAR Odysseus E", purpose="fight")))
        self.frame(30, [freighter])
        self.frame(360)
        story, = self.stories("Losses")
        self.assertEqual((story["facts"]["capitals"], story["importance"]), (0, "Notable"))
        self.assertNotIn("capital ship", story["body"])
        panel = self.desk.war(2)
        self.assertEqual(panel["sectors"]["Reef"]["capitals"], 0)
        self.assertEqual(panel["fronts"][0]["sides"]["paranid"]["capitals"], 0)
        rows = [(20, "paranid", "xenon", "ship", "l", 1, 7_300_000)]
        losses = contest._losses(rows, {"paranid", "xenon"}, 0)
        self.assertEqual(losses["recent"]["capitals"], 0)
        self.assertEqual(losses["sides"]["paranid"]["civil"], 1)
        self.assertEqual(frontpage.importance("Losses", losses["recent"]), "Notable")

    def test_footing_and_war_report(self):
        self.fight()
        self.frame(200, [self.event("loss", 190 + i, f"PAR-9{i}", "PAR Theseus Vanguard", sector="Sol") for i in range(2)]
                   + [self.event("loss", 195, "XEN-000", "XEN M", "xenon", "paranid", 300_000),
                      self.event("loss", 196, "XEN-777", "XEN M", "xenon", "unknown")])
        self.frame(310)
        footing = self.desk.war(2)
        front, = footing["fronts"]
        self.assertEqual((front["sides"]["paranid"]["ships"], front["sides"]["xenon"]["ships"]), (10, 1))
        self.assertEqual(front["sides"]["paranid"]["capitals"], 2)
        self.assertEqual(front["sectors"][0], "Reef")
        self.assertEqual(footing["sectors"]["Sol"]["by"], {"paranid": 2})
        report, = self.stories("War")
        self.assertEqual(report["title"], "Paranid loses Zeus E carrier in war with Xenon")
        self.assertIn("lost 10 ships", report["body"])
        self.assertIn("estimated at 100 million Cr", report["body"])
        self.frame(610)
        self.assertEqual(len(self.stories("War")), 1)

    def test_war_follows_both_battles_and_counterattacks_without_double_counting(self):
        self.frame(50)
        def ships(t, count, owner, other, sector, price):
            return [self.event("loss", t+i, f"{owner[:3].upper()}-{t+i}", "TER Osaka" if owner == "terran" else "XEN M",
                               owner, other, price, sector) for i in range(count)]
        self.frame(115, ships(60, 11, "xenon", "terran", "Cascade", 500_000)
                   + ships(75, 11, "terran", "xenon", "Cascade", 3_000_000)
                   + ships(90, 3, "xenon", "terran", "Getsu Fune", 1_000_000)
                   + ships(100, 1, "terran", "xenon", "Green", 1_000_000)
                   + ships(110, 2, "terran", "scaleplate", "Ore Belt", 2_000_000))
        self.frame(270, ships(250, 4, "terran", "xenon", "Getsu Fune", 25_000_000))
        self.frame(310)
        old, = self.stories("War")
        self.assertEqual([old["facts"]["sides"][f]["ships"] for f in ("terran", "xenon")], [16, 14])
        self.frame(410, ships(400, 4, "terran", "xenon", "Getsu Fune", 30_000_000))
        self.frame(430)
        self.frame(800, ships(750, 3, "xenon", "terran", "Getsu Fune", 500_000))
        latest, = self.stories("War")
        self.assertEqual(latest["id"], old["id"])
        self.assertEqual(latest["facts"]["credits"], 264_000_000)
        self.assertEqual([latest["facts"]["sides"][f]["ships"] for f in ("terran", "xenon")], [20, 17])
        self.assertEqual(set(latest["facts"]["sectors"]), {"Cascade", "Getsu Fune", "Green"})
        self.assertEqual([s["ships"] for s in latest["facts"]["breakdown"]["Cascade"]["sides"].values()], [11, 11])
        self.assertIn("lost 20 ships", latest["body"])
        self.assertTrue(latest["notes"][0].startswith("In Getsu Fune, "))
        self.assertNotIn("wipe", latest["title"])
        self.assertTrue(latest["dispatches"])
        self.assertFalse(any(d["location"] == "Getsu Fune" for d in self.stories("Losses")))
        self.frame(901)
        self.assertEqual(self.stories("War")[0]["time"], latest["time"])

    def test_break_even_and_unpriced_later_losses_retire_the_old_verdict(self):
        self.fight()
        self.frame(310, [self.event("loss", 260, "PAR-998", "PAR Nova", sector="Sol")])
        old, = self.stories("War")
        self.frame(370, [self.event("loss", 330, "XEN-800", "XEN K", "xenon", "paranid", 100_000_000)])
        new, = self.stories("War")
        self.assertEqual(new["id"], old["id"])
        self.assertEqual(new["title"], "Xenon loses K destroyer in war with Paranid")
        self.assertEqual(new["facts"]["sides"]["xenon"]["ships"], 1)
        self.frame(430, [self.event("loss", 390, "XEN-900", "XEN M", "xenon", "paranid", 0)])
        self.assertIn("No estimate", self.stories("War")[0]["body"])

    def test_ledger_follows_the_save(self):
        self.fight()
        saved = self.desk.war(8)["fronts"]
        self.desk.remember_save(self.desk.run, "f", 130)
        self.frame(200, [self.event("loss", 190, "PAR-999", "PAR Zeus E")])
        self.assertNotEqual(self.desk.war(8)["fronts"], saved)
        self.shot += 1
        self.desk.observe(dict(sample(131, session="b", published=self.shot)), now=self.shot)
        self.assertEqual(self.desk.war(8)["fronts"], [])
        self.desk.restore_save(self.desk.run, "f", 130)
        self.assertEqual(self.desk.war(8)["fronts"], saved)

    def test_war_forks_on_reload_and_does_not_absorb_a_third_party(self):
        self.fight()
        self.frame(310, [self.event("loss", 260, "PAR-998", "PAR Nova", sector="Sol")])
        parent, = self.stories("War")
        self.desk.remember_save(self.desk.run, "fork", 310)
        self.desk.observe(sample(311, session="b", published=20), now=20)
        self.desk.restore_save(self.desk.run, "fork", 310)
        self.desk.observe(dict(sample(370, session="b", published=21), watching=True, incidents=[
            dict(self.event("loss", 320, "PAR-900", "PAR Zeus E", credits=50_000_000, sector="Sol"), seq=1),
            dict(self.event("loss", 321, "ARG-100", "ARG Nova", "argon", sector="Sol"), seq=2)]), now=21)
        updated, = self.stories("War")
        self.assertNotEqual(updated["id"], parent["id"])
        self.assertEqual(updated["facts"]["sides"]["paranid"]["ships"], 10)
        self.assertTrue(any("argon" in n["channels"] for n in self.stories("Losses")))
        self.desk.restore_save(self.desk.run, "fork", 310)
        self.assertEqual(len(self.stories("War")), 1)
        self.assertEqual(json.loads(self.desk.db.execute("SELECT original FROM articles WHERE id=?",
                         (parent["id"],)).fetchone()[0])["facts"]["sides"]["paranid"]["ships"], 9)

    def test_invasion_plans(self):
        # Which orders make the news is tested in test_outlook.
        patch = mock.patch.object(self.desk, "_survey", lambda news, clock: news)
        patch.start()
        self.addCleanup(patch.stop)
        plan = lambda phase, sector="Reef": dict(faction="xenon", phase=phase, expedition=False, sector=sector)
        owners = {"Reef": "argon", "Sol": "argon"}
        self.frame(10, sectorOwners=owners)
        self.frame(20, plans=[plan("prepare_for_invasion", "Sol")])
        self.assertFalse(self.stories("Intel"), "the first reading is a baseline")
        self.assertEqual([p["phase"] for p in self.desk.plans], ["preparing"])
        self.frame(60, plans=[plan("prepare_for_invasion", "Sol"), plan("prepare_for_invasion")])
        self.assertFalse(self.stories("Intel"), "most preparations come to nothing")
        self.frame(660, plans=[plan("beachhead")])
        story, = self.stories("Intel")
        self.assertEqual((story["title"], story["importance"]), ("Xenon launches an invasion of Reef", "Major"))
        self.assertIn("reported 10 minutes earlier", story["body"])
        self.assertIn("held by the Argon Federation", story["body"])
        self.assertEqual([p["sector"] for p in self.desk.plans], ["Reef"])
        self.frame(700, plans=[plan("handoff")])
        self.assertEqual(self.desk.plans, [])
        self.assertIn("The reason is not known.", self.stories("Intel")[0]["body"])
        self.frame(760, plans="broken")
        self.frame(800, plans=[], sectorOwners={"Reef": "player"})
        self.frame(860, plans=[plan("prepare_for_invasion")])
        self.assertEqual(self.stories("Intel")[0]["title"], "Xenon prepares to invade Reef")
        self.assertEqual(intel.read_plans([dict(plan("nonsense"))]), {})

    def test_relation_drift(self):
        def scores(t, v):
            self.frame(t, scores={"argon": {"boron": v, "fake": 3}, "boron": {"argon": v}})
        scores(10, 4)
        scores(600, 7)
        self.assertFalse(self.stories("Tension"))
        scores(1200, 9)
        story, = self.stories("Tension")
        self.assertEqual(story["title"], "Argon warms to Boron")
        self.assertIn("from 4 to 9", story["body"])
        scores(1300, 15)
        self.assertEqual(len(self.stories("Tension")), 1)

    def test_capture_and_launches(self):
        self.frame(50)
        self.frame(110, [
            self.event("capture", 60, "XEN-500", "XEN K", "argon", "xenon", 20_000_000, shipClass="ship_xl"),
            self.event("capture", 61, "XEN-501", "XEN N", "argon", "xenon", 200_000, shipClass="ship_s"),
            self.event("built", 62, "ARG-500", "ARG Patrol Carrier Raptor", "argon", "argon", 90_000_000, shipClass="ship_xl"),
            self.event("built", 63, "ARG-501", "ARG Helios E", "argon", "argon", 9_000_000, shipClass="ship_l")])
        self.frame(125, [self.event("built", 121, "ARG-502", "ARG Raptor", "argon", "argon", shipClass="ship_xl"),
                         self.event("built", 122, "ARG-600", "ARG Water Plant I", "argon", "argon", asset="station")])
        self.frame(190)
        seized, = self.stories("Capture")
        self.assertEqual(seized["title"], "Argon acquires Xenon destroyer in Reef")
        self.assertFalse(seized["facts"]["confirmedCapture"])
        self.assertEqual({s["title"] for s in self.stories("Construction")},
                         {"Argon launches 2 Raptor carriers", "Argon opens a station in Reef"})

    def test_stakes(self):
        item = dict(id=1, tag="Losses", location="Reef", facts={"byOwner": {"argon": 5}})
        self.assertEqual(intel.stake(item, "Sol", {}), (None, 0))
        self.assertEqual(intel.stake(item, "Reef", {})[0], "Current sector")
        self.assertEqual(intel.stake(item, "Sol", {"Reef": (2, 1)})[0], "Independent operator · two ships and one station present")
        self.assertEqual(intel.stake(dict(item, facts={"byOwner": {"player": 5}}), "Sol", {})[0], "Independent operator losses")
        near = gamedata.near("Emperor's Pride IV")[0]
        self.assertEqual(intel.stake(dict(item, location="Emperor's Pride IV"), near, {})[0], "One jump away")
        self.assertEqual(intel.read_assets({"Reef": [1, 2], "Sol": [-1, 0], "": [1, 1]}), {"Reef": [1, 2]})


if __name__ == "__main__":
    unittest.main()
