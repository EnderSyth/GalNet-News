import gzip
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import history as saves
import server
from history import DebugLog, SaveHistory, latest_profile, read_save, loaded_save, ui_reload
from server import Companion
from test_incidents import signal
from newsroom import Newsroom, DESK_LIMIT
from test_newsroom import sample


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folder = self.root / "save"
        folder.mkdir()
        self.path = folder / "save_010.xml.gz"
        self.bridge = self.root / "x4native/galnet_bridge/galnet_bridge.log"
        self.bridge.parent.mkdir(parents=True)
        self.bridge.write_text("GalNet publisher started for session a\n")
        (self.root / "debuglog.txt").write_text("[Init   ] 9000.00 Loading saved game 'save_010', second pass\n")
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.desk.observe(sample(9010))

    def save(self, entries, path=None, guid="campaign", stamp=9000):
        with gzip.open(path or self.path, "wt", encoding="utf-8") as f:
            f.write(f'<savegame><info><game time="{stamp}" guid="{guid}"/></info>{entries}</savegame>')

    def test_public_only_and_in_game_clock(self):
        self.save("""<log>
            <entry category="news" time="4000" title="News update: " text="Argon Federation mounting defence in Frontier Edge"/>
            <entry category="news" time="4000" title="Argon Federation names new sector" text="Frontier Edge"/>
            <entry category="news" time="4000" title="News update: " text="Argon Federation mounting defence in Frontier Edge"/>
            <entry category="tips" time="8990" text="Private"/>
            <entry category="missions" time="8900" text="Private"/>
            <entry category="news" time="9050" title="Future" text="Future"/>
            </log><messages>
            <entry time="8500" source="Galaxy Network" title="GalNet - An update" text="Boron fleet"/>
            <entry time="8991" source="Other" title="Private" text="Private"/>
            </messages>""")
        saved = read_save(self.path, saved_at=9000)
        stories = saved.stories
        self.assertEqual(saved.campaign, "campaign")
        self.assertEqual(len(stories), 2)
        self.assertEqual(stories[0]["channels"], ["argon"])
        self.assertEqual(stories[0]["title"], "Argon Federation names new sector")
        self.assertNotIn("mobilizes", json.dumps(stories))
        self.assertNotIn("Private", json.dumps(stories))
        self.desk.import_news(self.desk.run, stories)
        self.desk.import_news(self.desk.run, stories)
        self.assertEqual([n["time"] for n in self.desk.edition()["news"]], [9010, 8500, 4000])
        self.assertEqual([n["time"] for n in self.desk.edition(1)["news"]], [9010, 8500])
        self.assertEqual(len(self.desk.edition(4)["news"]), 3)
        self.assertEqual(self.desk.edition()["news"][1]["title"], "An update")

    def test_verify_save_and_reject_other_sessions(self):
        self.save('<messages><entry time="8800" source="Galaxy Network" title="News" text="Text"/></messages>')
        self.assertIsNone(loaded_save(self.root, "different"))
        self.assertIsNone(read_save(self.path, saved_at=5000))
        self.assertIsNone(read_save(self.path, campaign="other"))
        self.bridge.touch()
        history = SaveHistory(self.root)
        self.addCleanup(history.close)
        since, saved = history._read("a", None, None, 9010)
        guid, stories = saved.campaign, saved.stories
        self.assertEqual(len(stories), 1)
        self.desk.import_news("wrong run", stories)
        self.assertEqual(len(self.desk.edition()["news"]), 1)
        later = self.path.parent / "autosave_02.xml.gz"
        self.save('<log><entry time="9050" category="news" title="Update" text="Details"/></log>',
                  later, stamp=9060)
        now = time.time()
        os.utime(later, (now - 5, now - 5))
        since = (since[0], now - 10, since[2])
        self.assertIsNone(history._read("a", guid, since, 9040)[1])
        self.assertEqual(history._read("a", guid, since, 9070)[1].stories[0]["time"], 9050)

    def test_debug_log_is_read_once_as_it_grows(self):
        path, log = self.root / "debuglog.txt", DebugLog()
        line = "[Init   ] {}.00 Loading saved game '{}', second pass\n"
        def last():
            match = log.last_load(path, "a")
            return match and match[2].decode()
        path.write_text("Noise\n" * 100, newline="\n")
        self.assertIsNone(last())
        self.assertEqual(log.read, 600)
        text = line.format(9000, "save_010")
        with path.open("a", newline="\n") as f:
            f.write(text[:30])  # X4 is still writing this line.
            f.flush()
            self.assertIsNone(last())
            self.assertEqual(log.read, 600)
            f.write(text[30:] + "Noise\n")
        self.assertEqual(last(), "save_010")
        self.assertEqual(log.read, path.stat().st_size)
        self.assertEqual(last(), "save_010")
        path.write_text(line.format(20, "save_001"), newline="\n")  # A shorter log is a new one.
        self.assertEqual(last(), "save_001")
        path.write_text("Noise\n" * 100, newline="\n")  # So is any log in a new session.
        self.assertIsNone(log.last_load(path, "b"))

    def test_debug_summaries_cannot_move_the_load_time_past_an_autosave(self):
        started = int(time.time()) - 90
        stamp = datetime.fromtimestamp(started, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        self.save("")
        os.utime(self.path, (started - 10, started - 10))
        later = self.path.parent / "autosave_01.xml.gz"
        self.save("", later, stamp=9060)
        os.utime(later, (started + 40, started + 40))
        self.bridge.write_text(f"[{stamp}.1234567] [info] GalNet publisher started for session a\n"
                               "[debug] Bridge {}\n[debug] Map {}\n")
        history = SaveHistory(self.root)
        self.addCleanup(history.close)
        since, first = history._read("a", None, None, 9070)
        self.assertAlmostEqual(since[1], started + .123456, places=5)
        self.assertEqual(history._read("a", first.campaign, since, 9070)[1].stamp, 9060)
        # A later write must not make an overwritten slot look like the original save.
        os.utime(self.path, (started + 45, started + 45))
        self.assertIsNone(history._read("a", None, None, 9070)[1])

    def test_reuse_exact_save_and_branch_without_copying_articles(self):
        self.save("")
        now = time.time()
        os.utime(self.path, (now - 20, now - 20))
        os.utime(self.bridge, (now - 15, now - 15))
        history = SaveHistory(self.root)
        self.addCleanup(history.close)

        def poll():
            history.next_check = 0
            history.poll(self.desk)
            history.job.result(timeout=3)
            history.poll(self.desk)

        poll()
        self.desk.observe(sample(9020, count=10))
        self.desk.observe(sample(9300, count=10))
        first = self.desk.edition()["news"][0]
        self.save("", stamp=9300)
        os.utime(self.path, (now - 6, now - 6))
        poll()
        self.desk.observe(sample(9310, count=11))
        self.desk.observe(sample(9600, count=11))
        self.assertEqual(len(self.desk.edition()["news"]), 3)
        self.bridge.write_text("GalNet publisher started for session b\n")
        (self.root / "debuglog.txt").write_text("[Init   ] 9300.00 Loading saved game 'save_010', second pass\n")
        self.desk.observe(sample(9301, count=10, session="b"))
        poll()
        self.desk.observe(sample(9700, count=10, session="b"))
        # No old survey, duplicate copy or future article, even after passing its game time.
        self.assertEqual(self.desk.edition()["news"][1:], [first])
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM articles").fetchone()[0], 4)
        self.assertEqual(self.desk.frame["incidentSeq"], 0)
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM events WHERE run=?",
                                              (self.desk.run,)).fetchone()[0], 0)
        # A different branch in the same slot at the exact same time has a different fingerprint.
        self.save("<other/>", stamp=9300)
        self.bridge.write_text("GalNet publisher started for session c\n")
        self.desk.observe(sample(9301, count=10, session="c"))
        poll()
        self.assertEqual([s["tag"] for s in self.desk.edition()["news"]], ["Briefing"])

    def session(self, name, source="savegame"):
        """The bridge starts a session. Its log carries the time, like X4Native's own."""
        now = datetime.now(timezone.utc).strftime("[%Y-%m-%d %H:%M:%S.%f]")
        self.bridge.write_text(f"{now} [info] GalNet publisher started for session {name}\n")
        (self.bridge.parent.parent / "x4native.log").write_text(f"{now} [info] Save data ready ({source})\n")

    def watch(self):
        history = SaveHistory(self.root)
        self.addCleanup(history.close)
        return history

    def poll(self, history, times=1):
        for _ in range(times):
            history.next_check = 0
            history.poll(self.desk)
            history.job.result(timeout=3)
            history.next_check = float("inf")
            history.poll(self.desk)

    def play(self, t, *events, session="a"):
        self.desk.observe(dict(sample(t, session=session, published=int(time.time() * 1000) + int(t)), watching=True,
                               incidents=list(events)))

    def reports(self):
        return [s for s in self.desk.edition()["news"] if s["tag"] != "Briefing"]

    def aged(self, path, seconds, stamp, **extra):
        self.save(extra.pop("entries", ""), path, stamp=stamp, **extra)
        os.utime(path, (time.time() - seconds,) * 2)

    def test_game_time_finds_the_loaded_save_without_the_debug_log(self):
        (self.root / "debuglog.txt").unlink()
        folder = self.path.parent
        self.aged(self.path, 60, 9000)
        self.aged(folder / "save_001.xml.gz", 50, 9005)  # Later than the first frame.
        self.aged(folder / "save_002.xml.gz", 40, 8950)  # Too early to be this one.
        (folder / "save_003.xml.gz").write_bytes(b"not a save")
        os.utime(folder / "save_003.xml.gz", (time.time() - 30,) * 2)
        self.session("a")
        self.desk.observe(sample(9001, session="z"))
        self.play(9001)
        history = self.watch()
        self.poll(history)
        self.assertEqual((history.campaign, history.since[2]), ("campaign", 9000))

    def test_no_guess_when_galnet_joined_late_or_the_game_is_new(self):
        (self.root / "debuglog.txt").unlink()
        self.aged(self.path, 60, 9000)
        self.session("a")
        now = time.time()
        self.assertIsNone(saves.find_save(self.root, "a", 9010, (9001, now + 300)))
        self.assertIsNone(saves.find_save(self.root, "b", 9010, (9001, now)))
        self.assertEqual(saves.find_save(self.root, "a", 9010, (9001, now)).stamp, 9000)
        self.session("a", source="new game")
        self.assertIsNone(saves.find_save(self.root, "a", 9010, (9001, now)))

    def test_new_game_ignores_a_previous_debug_log(self):
        self.aged(self.path, 60, 9000)
        self.session("a", source="new game")
        self.assertIsNone(saves.find_save(self.root, "a", 9010, (9001, time.time())))
        self.assertIsNone(saves.find_save(self.root, "a", 9010))

    def test_old_debug_log_does_not_override_the_loaded_campaign(self):
        self.aged(self.path, 60, 9000, guid="old")
        self.aged(self.path.parent / "save_002.xml.gz", 50, 18000, guid="current")
        self.session("a")
        found = saves.find_save(self.root, "a", 18002, (18001, time.time()))
        self.assertEqual(found.campaign, "current")

    def test_different_saves_at_the_same_game_time_need_a_slot_name(self):
        self.aged(self.path, 60, 9000)
        self.aged(self.path.parent / "save_002.xml.gz", 50, 9000, guid="different")
        self.session("a")
        first = 9001, time.time()
        self.assertEqual(saves.find_save(self.root, "a", 9001, first).campaign, "campaign")
        os.utime(self.root / "debuglog.txt", (time.time() - 86400,) * 2)
        self.assertIsNone(saves.find_save(self.root, "a", 9001, first))
        (self.root / "debuglog.txt").unlink()
        self.assertIsNone(saves.find_save(self.root, "a", 9001, first))

    def test_empty_profile_and_direct_documents_folder(self):
        root = self.root / "Documents ü" / "Egosoft" / "X4"
        self.assertIsNone(latest_profile(root))
        log = root / "x4native/galnet_bridge/galnet_bridge.log"
        log.parent.mkdir(parents=True)
        log.write_text("GalNet publisher started for session a\n")
        self.assertEqual(latest_profile(root), root)
        self.assertIsNone(saves.find_save(root, "a", 9001, (9001, time.time())))

    def test_paused_quicksave_then_slot_save_uses_the_last_file(self):
        (self.root / "debuglog.txt").unlink()
        self.aged(self.path.parent / "quicksave.xml.gz", 90, 9000)
        self.aged(self.path, 40, 9000, entries="<saved/>")
        self.session("a")
        found = saves.find_save(self.root, "a", 9001, (9001, time.time()))
        self.assertEqual(found.fingerprint, read_save(self.path).fingerprint)

    def test_manual_save_five_seconds_after_an_autosave(self):
        (self.root / "debuglog.txt").unlink()
        self.aged(self.path.parent / "autosave_01.xml.gz", 60, 8995)
        self.aged(self.path, 50, 9000)
        self.session("a")
        found = saves.find_save(self.root, "a", 9001, (9001, time.time()))
        self.assertEqual(found.stamp, 9000)

    def test_same_clock_on_two_old_branches_is_ambiguous(self):
        (self.root / "debuglog.txt").unlink()
        self.aged(self.path.parent / "save_002.xml.gz", 7200, 9000)
        self.aged(self.path, 40, 9000, entries="<saved/>")
        self.session("a")
        self.assertIsNone(saves.find_save(self.root, "a", 9001, (9001, time.time())))

    def test_new_game_keeps_its_history_from_the_first_save(self):
        (self.root / "debuglog.txt").unlink()
        self.session("a", source="new game")
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.play(5)
        history = self.watch()
        self.poll(history, 3)
        self.play(10, signal(1, 10, credits=40_000_000))
        self.play(60)
        saved, = self.reports()
        self.aged(self.path, 5, 65)
        # The session began before that file was written.
        history.since = (history.since[0], time.time() - 10, history.since[2])
        self.play(70)
        self.poll(history)
        self.assertEqual(history.campaign, "campaign")
        self.session("b")
        self.play(66, session="b")
        self.poll(history)
        self.assertEqual(self.reports(), [saved])

    def test_save_from_the_last_seconds_counts_when_the_session_ends(self):
        self.aged(self.path, 60, 9000)
        self.session("a")
        self.desk = Newsroom(":memory:")
        self.addCleanup(self.desk.db.close)
        self.play(9001)
        history = self.watch()
        with Companion(self.desk, ("127.0.0.1", 0), history=history) as app:
            self.poll(history)
            self.play(9010, signal(1, 9010, credits=40_000_000))
            self.play(9060)
            report, = self.reports()
            quick = self.path.parent / "quicksave.xml.gz"
            self.save("", quick, stamp=9062)
            self.poll(history)
            self.assertEqual(self.desk.db.execute("SELECT count(*) FROM save_editions").fetchone()[0], 0)
            (self.root / "debuglog.txt").write_text("[Init   ] 9062.00 Loading saved game 'quicksave', second pass\n")
            time.sleep(.01)
            self.session("b")
            for t in (9062.5, 9063):
                app.accept(dict(sample(t, session="b", published=int(time.time() * 1000)), watching=True, incidents=[]),
                           time.time())
            self.assertEqual(self.reports(), [])
            self.poll(history)
            self.assertEqual(self.reports(), [report])

    def test_companion_takes_a_last_look_before_it_closes_with_the_game(self):
        self.aged(self.path, 60, 9000)
        self.session("a")
        start, frames = time.time(), iter(range(9001, 9100))

        def snapshot():
            t = next(frames)
            if t == 9010:
                self.save("", self.path.parent / "quicksave.xml.gz", stamp=9009.5)
            return dict(sample(t, published=int(time.time() * 1000) + t), watching=True, incidents=[])

        def check_game(_):
            if (self.path.parent / "quicksave.xml.gz").exists():
                raise server.GameExited

        def serve(app):
            while time.time() < start + 20:
                app.next_sample = app.history.next_check = 0
                app.service_actions()
                if app.history.job:
                    app.history.job.result(timeout=3)

        db = self.root / "last.sqlite3"
        with patch.object(server, "snapshot", snapshot), patch.object(server, "check_game", check_game), \
                patch.object(Companion, "serve_forever", serve), \
                patch("sys.argv", ["server.py", "--db", str(db), "--profile", str(self.root), "--port", "8497"]):
            server.main()
        found = Newsroom(db)
        self.addCleanup(found.db.close)
        self.assertEqual([t for t, in found.db.execute("SELECT game_time FROM save_editions")], [9009.5])

    def test_session_end_ignores_a_save_that_galnet_never_saw_being_played(self):
        self.aged(self.path, 60, 9000)
        self.session("a")
        self.play(9011)
        history = self.watch()
        self.poll(history)
        self.play(9900)
        self.save("", self.path.parent / "save_001.xml.gz", stamp=9400)
        os.utime(self.path.parent / "save_001.xml.gz", (time.time() + 60,) * 2)
        history.finish(self.desk)
        self.assertEqual(self.desk.db.execute("SELECT count(*) FROM save_editions").fetchone()[0], 0)

    def test_unreadable_save_does_not_hide_later_ones(self):
        self.aged(self.path, 60, 9000)
        os.utime(self.bridge, (time.time() - 50,) * 2)
        history = self.watch()
        self.desk.observe(sample(9020))
        self.poll(history)
        folder = self.path.parent
        self.aged(folder / "save_001.xml.gz", 20, 9012, entries="<log>" + "x" * 5000 + os.urandom(3000).hex() + "</log>")
        whole = (folder / "save_001.xml.gz").read_bytes()
        (folder / "save_001.xml.gz").write_bytes(whole[:-1500])
        os.utime(folder / "save_001.xml.gz", (time.time() - 20,) * 2)
        self.aged(folder / "save_002.xml.gz", 10, 9015)
        found = lambda: [t for t, in self.desk.db.execute("SELECT game_time FROM save_editions")]
        self.poll(history, 2)
        self.assertEqual(found(), [])  # X4 could still be writing the first one.
        with self.assertLogs(level="WARNING") as log:
            self.poll(history)
        self.assertIn("save_001.xml.gz", log.output[0])
        self.assertEqual(found(), [9015])

    def test_huge_or_broken_logbook_still_identifies_the_save(self):
        news = '<messages><entry time="8800" source="Galaxy Network" title="News" text="Text"/></messages>'
        with patch.object(saves, "SECTION", 300_000):
            self.save("<log>" + '<entry category="misc" time="1" title="Trade"/>' * 20_000 + "</log>" + news)
            saved = read_save(self.path, saved_at=9000)
        self.assertEqual((saved.campaign, len(saved.stories)), ("campaign", 1))
        self.save("<log><entry title='&broken;'/></log>" + news)
        self.assertEqual(len(read_save(self.path, saved_at=9000).stories), 1)

    def test_latest_of_several_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(latest_profile(root))
            for name, age in (("111", 50), ("222", 5), ("333", 90)):
                log = root / name / "x4native/galnet_bridge/galnet_bridge.log"
                log.parent.mkdir(parents=True)
                log.write_text("")
                os.utime(log, (time.time() - age,) * 2)
            self.assertEqual(latest_profile(root), root / "222")

    def test_saved_links_survive_restart_chain_and_a_long_break(self):
        path = self.root / "history.sqlite3"
        desk = Newsroom(path)
        desk.observe(sample(10))
        desk.observe(sample(20, count=9))
        desk.observe(sample(300, count=9))
        story = desk.edition()["news"][0]
        desk.remember_save(desk.run, "first", 300)
        desk.observe(sample(301, count=9, session="b"))
        desk.restore_save(desk.run, "first", 300)
        desk.restore_save(desk.run, "first", 300)
        desk.db.close()
        desk = Newsroom(path)
        self.addCleanup(desk.db.close)
        self.assertEqual(desk.edition()["news"][1:], [story])
        desk.remember_save(desk.run, "second", 301)
        desk.observe(sample(302, count=9, session="c"))
        desk.restore_save(desk.run, "second", 301)
        self.assertEqual(desk.edition()["news"][1:], [story])
        desk.observe(sample(7221, count=9, session="c"))
        self.assertEqual(len(desk.edition()["news"]), 1)
        desk.prune(time.time() + 400*86400)
        desk.observe(sample(303, count=9, session="d"))
        desk.restore_save(desk.run, "second", 301)
        self.assertEqual(desk.edition()["news"][1:], [story])

    def test_rolling_cutoff_no_new_writes(self):
        self.desk.observe(sample(9020, count=10))
        self.desk.observe(sample(9300, count=10))
        self.desk.observe(sample(9310, count=11))
        self.desk.observe(sample(9600, count=11))
        writes = self.desk.db.total_changes
        self.desk.observe(sample(16220, count=11))
        self.assertEqual([s["time"] for s in self.desk.edition()["news"]], [9310, 9020])
        self.desk.observe(sample(16221, count=11))
        self.assertEqual([s["time"] for s in self.desk.edition()["news"]], [9310])
        self.assertEqual(self.desk.db.total_changes, writes)
        self.assertEqual(len(self.desk.edition(4)["news"]), 3)

    def test_ui_restart_preserves_fight_but_reload_save_resets(self):
        native = self.bridge.parent.parent / "x4native.log"
        self.bridge.write_text("[2026-12-22 23:48:47.17] [info] GalNet publisher started for session 42-200\n")
        native.write_text("[2026-12-22 23:48:47.29] [info] Save data ready (/reloadui)\n")
        first = dict(sample(9100, session="42-100"), incidents=[signal(24, 9100, credits=2_000_000)])
        self.desk.observe(first)
        run = self.desk.run
        next_frame = dict(sample(9110, session="42-200"), incidents=[signal(1, 9110, credits=4_000_000, code="X")])
        self.assertTrue(ui_reload(self.root, first, next_frame))
        self.assertFalse(ui_reload(self.root, first, dict(next_frame, session="41-200")))
        self.assertFalse(ui_reload(self.root, first, dict(next_frame, time=9099)))
        history = SaveHistory(self.root)
        self.addCleanup(history.close)
        with Companion(self.desk, ("127.0.0.1", 0), history=history) as app:
            app.accept(dict(next_frame, time=9109), time.time())
            app.accept(next_frame, time.time())
            self.assertEqual(self.desk.run, run)
            self.assertEqual(self.desk.frame["incidentSeq"], 1)
            self.assertEqual(self.desk.frame["missedIncidents"], 23)
            app.accept(sample(9420, session="42-200"), time.time())
            self.assertEqual(self.desk.edition()["news"][0]["facts"]["credits"], 6_000_000)
            native.write_text("[2026-12-22 23:48:47.29] [info] Save data ready (savegame)\n")
            self.assertFalse(ui_reload(self.root, first, next_frame))
            app.accept(sample(9430, session="42-300"), time.time())
            app.accept(sample(9432, session="42-300"), time.time())
            self.assertNotEqual(self.desk.run, run)
            self.assertEqual(len(self.desk.edition()["news"]), 1)

    def test_new_reports_push_oldest_off_the_desk(self):
        for i in range(1, DESK_LIMIT + 4):
            self.desk.observe(sample(9010 + 300 * i, count=i))
        items = self.desk.edition()["news"]
        self.assertEqual(len(items), DESK_LIMIT)
        self.assertEqual(items[0]["facts"]["to"], DESK_LIMIT + 2)
        self.assertEqual(items[-1]["facts"]["to"], 3)
        self.assertGreater(self.desk.db.execute("SELECT COUNT(*) FROM articles").fetchone()[0], DESK_LIMIT)
