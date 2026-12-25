import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import newsroom
import rewrite
import server


def sample(t, count=8, outbound="N", inbound="N", session="a", sector="Reef", published=None):
    return dict(schema=1, session=session, time=t, published=published or 1000 + t, offers=4,
                mission=None, sector=sector, ship="Private ship name", factions=[
                    dict(id="argon", sectors=count, relations={"boron": outbound}),
                    dict(id="boron", sectors=7, relations={"argon": inbound})])


class NewsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.open()

    def open(self):
        self.desk = newsroom.Newsroom(self.path, window=300, model="test")
        self.db = self.desk.db
        self.addCleanup(self.db.close)

    def stories(self):
        return self.desk.edition()["news"]

    def test_no_change_no_writes(self):
        self.desk.observe(sample(0))
        writes = self.db.total_changes
        for t in range(2, 7200, 2):
            self.desk.observe(sample(t))
        self.assertEqual(self.db.total_changes, writes)
        self.assertEqual(len(self.stories()), 1)
        self.assertFalse(self.desk.observe(sample(500, count=25)))
        self.assertFalse(self.desk.observe(sample(7201, outbound="???")))
        self.assertEqual(self.desk.frame["time"], 7198)

    def test_restart_mid_window(self):
        self.desk.observe(sample(20))
        self.desk.observe(sample(50, count=9))
        self.desk.observe(sample(70, count=11))
        self.assertEqual(len(self.stories()), 1)
        self.assertEqual(self.desk.end, 300)
        self.db.close()
        self.open()
        self.desk.observe(sample(300, count=11))
        self.assertEqual(self.stories()[0]["title"], "Argon gains 3 sectors")
        self.assertEqual(self.stories()[0]["facts"]["changes"], 2)
        self.desk.observe(sample(601, count=11))
        self.assertEqual(len(self.stories()), 2)

    def test_reversals_navigation_and_board_stay_out_of_news(self):
        self.desk.observe(sample(10))
        moved = sample(20, count=9, sector="Second Contact")
        moved.update(offers=1, mission=dict(id="7", title="Private", body="Personal details", reward="55"))
        self.desk.observe(moved)
        self.desk.observe(sample(40))
        self.desk.observe(sample(300))
        self.assertEqual(len(self.stories()), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 6)

    def test_reciprocal_and_directional(self):
        self.desk.observe(sample(10))
        for t in (20, 300):
            self.desk.observe(sample(t, outbound="A", inbound="A"))
        self.assertEqual(len(self.stories()), 2)
        self.assertTrue(self.stories()[0]["facts"]["mutual"])
        for t in (320, 620):
            self.desk.observe(sample(t, outbound="E", inbound="A"))
        self.assertEqual(len(self.stories()), 3)
        self.assertFalse(self.stories()[0]["facts"]["mutual"])

    def test_procedural_history_comes_from_observations(self):
        for t, count in [(0, 8), (60, 9), (300, 9), (3660, 11), (3900, 11)]:
            self.desk.observe(sample(t, count))
        story = self.stories()[0]
        self.assertEqual(story["facts"]["prior_count"], 9)
        self.assertIn("9 sectors 60 minutes earlier", story["body"])

    def test_new_session_and_clock_rewind(self):
        self.desk.observe(sample(10))
        self.desk.observe(sample(80, count=19))
        old = self.desk.run
        self.desk.observe(sample(5, published=5000))
        self.assertNotEqual(self.desk.run, old)
        self.assertEqual(len(self.stories()), 1)
        self.desk.observe(sample(10, session="b"))
        self.assertEqual(len(self.stories()), 1)
        row = self.db.execute("SELECT * FROM articles ORDER BY id DESC LIMIT 1").fetchone()
        packet = rewrite.context(self.db, row)
        self.assertEqual(packet["earlier"], [])
        self.assertEqual(packet["observations"], [])

    def test_windows_clock_moved_back_but_the_game_continues(self):
        self.desk.observe(sample(100, published=7200000), now=7200)
        run = self.desk.run
        self.assertFalse(self.desk.observe(sample(99, published=7199000), now=7201))
        self.assertFalse(self.desk.observe(sample(101, published=7199000), now=3600))
        self.assertTrue(self.desk.observe(sample(101, published=3600000), now=3600))
        self.assertFalse(self.desk.observe(sample(101, published=3600000), now=3600))
        self.assertEqual((self.desk.run, self.desk.frame["time"]), (run, 101))

    def test_incompatible_or_unrelated_database_is_left_intact(self):
        for version in (0, newsroom.ARCHIVE_VERSION + 1):
            path = self.path.parent / f"other-{version}.sqlite3"
            db = sqlite3.connect(path)
            db.execute(f"PRAGMA user_version={version}")
            db.execute("CREATE TABLE unrelated(data)")
            db.close()
            original = path.read_bytes()
            with self.assertRaises(sqlite3.DatabaseError):
                newsroom.Newsroom(path)
            self.assertEqual(path.read_bytes(), original)

    def test_older_archive_reopens_and_newer_archive_is_left_alone(self):
        self.desk.observe(sample(100))
        self.db.execute("PRAGMA user_version=0")
        self.db.close()
        self.open()
        self.assertEqual(self.desk.frame["time"], 100)
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], newsroom.ARCHIVE_VERSION)
        self.db.execute(f"PRAGMA user_version={newsroom.ARCHIVE_VERSION + 1}")
        self.db.close()
        with self.assertRaisesRegex(sqlite3.DatabaseError, "version"):
            self.open()

    def test_a_broken_archive_is_preserved_and_the_connection_released(self):
        path = self.path.parent / "broken.sqlite3"
        content = b"incomplete database" * 80
        path.write_bytes(content)
        handle = sqlite3.connect(path)
        with patch.object(sqlite3, "connect", return_value=handle), self.assertRaises(sqlite3.DatabaseError):
            newsroom.Newsroom(path)
        self.assertEqual(path.read_bytes(), content)
        with self.assertRaises(sqlite3.ProgrammingError):
            handle.execute("SELECT 1")  # The failed open has released the file.

    def test_a_failed_write_can_be_retried_without_losing_the_checkpoint(self):
        self.desk.observe(sample(10))
        run = self.desk.run
        self.db.execute("PRAGMA query_only=ON")
        with self.assertRaises(sqlite3.OperationalError):
            self.desk.observe(sample(20, count=9))
        self.db.execute("PRAGMA query_only=OFF")
        self.assertEqual(self.desk.frame["time"], 10)
        self.assertTrue(self.desk.observe(sample(20, count=9)))
        self.assertEqual(self.desk.run, run)
        self.assertEqual(self.db.execute("PRAGMA quick_check").fetchone()[0], "ok")

    def test_partial_stock_readings_from_abandoned_sessions_age_out(self):
        self.desk.observe(sample(10))
        self.db.executemany("INSERT INTO events(run,kind,pending) VALUES(?,'shortage',2)",
                            [("abandoned",), (self.desk.run,)])
        self.db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<40000)
            INSERT INTO events(run,kind,pending) SELECT 'history','shortage',0 FROM n""")
        self.desk.prune(time.time())
        self.assertEqual([row[0] for row in self.db.execute("SELECT run FROM events WHERE pending=2")], [self.desk.run])

    def test_prune_by_count_but_never_by_age(self):
        with patch.object(newsroom, "EVENT_LIMIT", 3), patch.object(newsroom, "ARTICLE_LIMIT", 2):
            for i in range(8):
                self.desk.observe(sample(i * 300, count=i))
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)
            self.assertEqual(len(self.stories()), 2)
            self.desk.prune(time.time() + 400 * newsroom.DAY)
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)
            self.assertEqual(len(self.stories()), 2)

    def test_full_archive_keeps_the_reports_of_recent_saves(self):
        self.desk.observe(sample(100))
        now = time.time()
        for t in (50, 60):
            self.desk._store(self.desk.run, dict(tag="Diplomacy", time=t, channels=["boron"], facts={}, title=f"Report {t}",
                                                 body="", location="Reef"), now - 9000)
        self.desk.remember_save(self.desk.run, "save", 100)
        self.desk.observe(sample(10, session="b"))
        self.db.executemany("INSERT INTO articles(run,recorded,original,status) VALUES('other',?,?, 'original')",
                            [(now + 1, '{"time":5}')] * 40)
        with patch.object(newsroom, "ARTICLE_LIMIT", 20):
            self.desk.prune(now)
        self.assertEqual(self.db.execute("SELECT count(*) FROM articles").fetchone()[0], 20)
        self.desk.observe(sample(101, session="c"))
        self.desk.restore_save(self.desk.run, "save", 100)
        self.assertEqual({s["title"] for s in self.stories() if s["tag"] == "Diplomacy"}, {"Report 50", "Report 60"})

    def test_eight_hours_survive_a_busy_archive_and_save_reload(self):
        self.desk.observe(sample(28800))
        run = self.desk.run
        now = time.time()
        for t in range(0, 28801, 48):
            self.desk._store(run, dict(tag="Diplomacy", time=t, channels=["boron"], facts={},
                                       title=f"Report {t}", body="", location="Reef"), now)
        self.desk.remember_save(run, "save", 28800)
        self.desk.observe(sample(28800, session="b"))
        self.desk.restore_save(self.desk.run, "save", 28800)
        # A second run published more recently, but none of its reports belong to this save.
        self.db.executemany("INSERT INTO articles(run,recorded,original,status) VALUES('other',?,?, 'original')",
                            [(now + 1, '{"time":28800}')] * newsroom.ARTICLE_LIMIT)
        self.desk.prune(now + 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM articles").fetchone()[0], newsroom.ARTICLE_LIMIT)
        def titles(hours):
            return {a["title"] for a in self.desk.edition(hours, newsroom.ARTICLE_LIMIT)["news"]
                    if a["tag"] == "Diplomacy"}
        self.assertEqual(titles(8), {f"Report {t}" for t in range(0, 28801, 48)})
        self.assertEqual(titles(2), {f"Report {t}" for t in range(21600, 28801, 48)})
        self.desk.prune(now + 400 * newsroom.DAY)
        self.assertEqual(len(titles(8)), 601)

    def test_rewrite_with_history_and_failure(self):
        self.desk.observe(sample(0))
        self.desk.observe(sample(50, count=9, sector="Private sector"))
        self.desk.observe(sample(310, count=9))
        with self.assertLogs(level="WARNING"):
            rewrite.rewrite_one(self.db, "test", lambda *_: {"title": "Fake", "body": "999 destroyed"})
        self.assertEqual(self.stories()[1]["status"], "failed")
        self.assertNotIn("original", self.stories()[1])
        original = self.stories()[0]["title"]

        def generate(model, packet):
            self.assertEqual(model, "test")
            self.assertEqual(len(packet["earlier"]), 1)
            self.assertEqual(packet["observations"][0]["to"], 9)
            self.assertNotIn("Private", json.dumps(packet))
            self.assertEqual(packet["current"]["title"], original)
            return {"title": "Argon expands", "body": "Argon now holds 9 sectors, up from 8."}

        rewrite.rewrite_one(self.db, "test", generate)
        item = self.stories()[0]
        self.assertEqual(item["original"]["title"], original)
        self.assertEqual(item["title"], "Argon expands")
        self.assertFalse(rewrite.rewrite_one(self.db, "test", generate))

    def test_model_offline(self):
        self.desk.observe(sample(10))
        def offline(*_):
            raise ConnectionRefusedError()
        with self.assertLogs(level="WARNING"):
            rewrite.rewrite_one(self.db, "test", offline)
        self.assertEqual(self.stories()[0]["status"], "failed")
        self.assertIn("survey", self.stories()[0]["title"])

    def test_local_chat_protocol(self):
        self.desk.observe(sample(10))
        answer = {"title": "GalNet opening survey", "body": "Argon holds 8 sectors and Boron holds 7."}
        with patch.object(rewrite, "HTTPConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"message": {"content": json.dumps(answer)}}).encode()
            self.assertTrue(rewrite.rewrite_one(self.db, "test"))
            connect.assert_called_once_with("127.0.0.1", 11434, timeout=60)
            method, path, body, _ = connect.return_value.request.call_args.args
            self.assertEqual((method, path), ("POST", "/api/chat"))
            self.assertNotIn("Private ship", body)
            packet = json.loads(json.loads(body)["messages"][1]["content"])
            self.assertEqual(packet["current"]["facts"]["sectors"]["argon"], 8)
            self.assertEqual(self.stories()[0]["title"], answer["title"])
            self.assertEqual(self.stories()[0]["status"], "rewritten")

    def test_editor_ignores_proxies_and_refuses_redirects(self):
        with patch.dict(os.environ, {"HTTP_PROXY": "http://proxy.invalid"}), patch.object(rewrite, "HTTPConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 302
            response.getheader.return_value = "https://example.invalid"
            with self.assertRaisesRegex(ValueError, "302"):
                rewrite.ollama("test", {})
            connect.assert_called_once_with("127.0.0.1", 11434, timeout=60)
            connect.return_value.request.assert_called_once()
            connect.return_value.close.assert_called_once()

    def test_collect_without_viewers_and_pick_up_background_edit(self):
        now = int(time.time() * 1000)
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app:
            app.accept(sample(9, published=now - 2000), now / 1000)
            with patch.object(server, "snapshot", return_value=sample(10, published=now)):
                app.service_actions()
                self.assertFalse(json.loads(app.body)["stale"])
                db = sqlite3.connect(self.path)
                db.row_factory = sqlite3.Row
                self.addCleanup(db.close)
                rewrite.rewrite_one(db, "test", lambda *_: {"title": "Survey", "body": "15 sectors"})
                app.next_sample = 0
                app.service_actions()
                self.assertEqual(json.loads(app.body)["news"][0]["title"], "Survey")
            with patch.object(server, "snapshot", return_value=None), patch.object(time, "time", return_value=now / 1000 + 11):
                app.next_sample = 0
                app.service_actions()
                self.assertTrue(json.loads(app.body)["stale"])

    def test_loading_counts_do_not_generate_territory_news(self):
        with server.Companion(self.desk, ("127.0.0.1", 0)) as app:
            now = time.time()
            for i, count in enumerate([8, 10, 11]):
                app.accept(sample(29315, count=count, published=100 + i), now)
            self.assertIsNone(self.desk.frame)
            app.accept(sample(29318, count=11, published=103), now)
            app.accept(sample(29401, count=11, published=104), now)
            self.assertEqual(len(self.stories()), 1)
            self.assertEqual(self.stories()[0]["facts"]["sectors"]["argon"], 11)
            self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
            app.accept(sample(29405, count=12, published=105), now)
            app.accept(sample(29701, count=12, published=106), now)
            self.assertEqual(self.stories()[0]["title"], "Argon gains 1 sector")
