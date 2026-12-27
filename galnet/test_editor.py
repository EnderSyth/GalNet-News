"""Exercise front-page editing with synthetic game data and no provider account."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

if __package__:
    from . import editor, editor_cli, editor_research, server
else:
    import editor, editor_cli, editor_research, server


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.config = self.folder / "editor.txt"

    def test_default_and_explicit_off_never_look_up_a_provider(self):
        for chosen in (False, True):
            args = ["server.py", "--db", str(self.folder / "game.sqlite3"), "--no-history"]
            if chosen:
                self.config.write_text("claude")
                args.extend(["--editor", "off"])
            with patch("sys.argv", args), patch.dict(os.environ, {"GALNET_OLLAMA_MODEL": ""}), \
                    patch.object(server, "Companion") as companion, patch.object(editor_cli, "executable") as find, \
                    patch("builtins.print") as output:
                instance = companion.return_value.__enter__.return_value
                instance.editor = None
                self.assertEqual(server.main(), 0)
                instance.serve_forever.assert_called_once()
                self.assertIn("(procedural)", output.call_args.args[0])
                find.assert_not_called()

    def test_only_one_named_provider_can_opt_in(self):
        for content, expected in (("Claude\n", "claude"), (" CODEX ", "codex"), ("off", "off"),
                                  ("claude\ncodex", "off"), ("codex --extra", "off"), (" " * 65 + "codex", "off")):
            self.config.write_text(content, encoding="utf-8-sig")
            self.assertEqual(editor_cli.selected(self.folder), expected)
        self.config.write_bytes(b"\xff")
        self.assertEqual(editor_cli.selected(self.folder), "off")

    def test_executable_override_must_be_an_absolute_provider_binary(self):
        for provider in editor_cli.LABELS:
            name = provider + ".exe"
            path = self.folder / name
            path.touch()
            for value, expected in ((name, None), (str(path), path), (str(self.config), None)):
                with patch.dict(os.environ, {"GALNET_" + provider.upper() + "_EXE": value}):
                    self.assertEqual(editor_cli.executable(provider), expected)

    def test_provider_arguments_restrict_tools_and_keep_token_off_command_line(self):
        answer = dict(title="Battle in Reef", body="Argon lost a fighter.")
        research = editor_research.Research(self.folder, "a", {}, threading.Event())
        for provider in editor_cli.LABELS:
            with patch.object(editor_cli.subprocess, "Popen") as start:
                proc = start.return_value.__enter__.return_value
                proc.returncode = 0
                def reply(*args, **kwargs):
                    command = start.call_args.args[0]
                    if provider == "codex":
                        self.assertIn("--ignore-user-config", command)
                        self.assertIn("read-only", command)
                        schema = json.loads(Path(command[command.index("--output-schema")+1]).read_text())
                        token = start.call_args.kwargs["env"]["GALNET_RESEARCH_TOKEN"]
                        Path(command[command.index("--output-last-message") + 1]).write_text(json.dumps(answer))
                    else:
                        self.assertIn("--restricted", command)
                        self.assertIn("--strict-mcp-config", command)
                        self.assertEqual(command[command.index("--model")+1], "claude-opus-5-6")
                        self.assertEqual(command[command.index("--effort")+1], "low")
                        schema = json.loads(command[command.index("--json-schema")+1])
                        config = Path(command[command.index("--mcp-config") + 1])
                        token = json.loads(config.read_text())["mcpServers"]["galnet"]["headers"]["Authorization"].split()[1]
                    self.assertNotIn(token, " ".join(command))
                    self.assertEqual(schema["properties"], {k: {"type":"string"} for k in answer})
                    self.assertCountEqual(schema["required"], ["title", "body"])
                    self.assertFalse(schema["additionalProperties"])
                    for tool in research.tools:
                        self.assertIn(tool["name"], " ".join(command))
                    # The free-form response can be fenced even when the article is valid.
                    return json.dumps(dict(modelUsage={editor_cli.CLAUDE_MODEL: {}}, structured_output=answer,
                                           result="```json\n{}\n```")).encode(), None
                proc.communicate.side_effect = reply
                result = editor_cli.generate(provider, provider, {}, threading.Event(), research)
                self.assertEqual(result, answer)


class FrontPageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "game.sqlite3"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""CREATE TABLE checkpoint(run,frame);
            INSERT INTO checkpoint VALUES('a','{"time":86520}');""")
        self.frame = dict(time=86520, run="a", stale=False)
        self.item = dict(id=1, tag="War", time=86520, channels=["split", "xenon"], status="original",
                         title="War report", body="First tally", location="Reef",
                         facts=dict(sides=dict(xenon=dict(ships=95), split=dict(ships=10)), credits=166185126))
        self.calls = []
        record = patch.object(editor.editor_evidence, "record", return_value={})
        record.start()
        self.addCleanup(record.stop)

    def writer(self, provider="claude"):
        def generate(packet, *_):
            self.calls.append(packet)
            return dict(title=f"Edition {len(self.calls)}", body="The fighting continued.")
        return editor.Editor(self.path, selector=lambda frame, pool: (pool[:1], {}), generate=generate,
                             identity=editor_cli.identity(provider), label=provider)

    def show(self, desk, seconds):
        self.frame["time"] = 86520 + seconds
        pool = [self.item, dict(self.item, id=2)]
        until = time.monotonic() + 3
        while time.monotonic() < until:
            desk.update(self.frame, pool)
            if not desk.jobs:
                first, second = desk.display("a", pool)
                self.assertIs(second, pool[1])
                return first
            time.sleep(.01)
        self.fail("editor still working")

    def test_rolling_war_keeps_its_article_and_figures_until_the_next_one(self):
        with self.writer() as desk:
            written = self.item
            self.assertEqual(self.show(desk, 0)["title"], "Edition 1")
            for seconds, n in ((60, 94), (180, 92), (299, 92)):
                self.item = dict(self.item, time=86520 + seconds, title="Newer report", thread=[seconds],
                                 facts=dict(sides=dict(xenon=dict(ships=n), split=dict(ships=11)), credits=165787081))
                shown = self.show(desk, seconds)
                self.assertEqual((shown["title"], shown["status"]), ("Edition 1", "rewritten"))
                # The words, figures and time all come from the same moment. Links stay current.
                self.assertEqual((shown["facts"], shown["time"]), (written["facts"], written["time"]))
                self.assertEqual(shown["original"]["title"], "War report")
                self.assertEqual(shown["thread"], [seconds])
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.show(desk, 300)["title"], "Edition 2")
            self.assertEqual(self.show(desk, 660)["title"], "Edition 2")
            self.assertEqual(len(self.calls), 2)

    def test_major_change_immediate_and_pending_change_waits_while_stale(self):
        with self.writer() as desk:
            self.show(desk, 0)
            self.item = dict(self.item, facts=dict(ships=130))
            self.assertEqual(self.show(desk, 1)["title"], "Edition 2")
            self.item = dict(self.item, facts=dict(ships=131))
            self.frame["stale"] = True
            self.assertEqual(self.show(desk, 305)["title"], "Edition 2")
            self.frame["stale"] = False
            self.assertEqual(self.show(desk, 305)["title"], "Edition 3")

    def test_article_is_shown_while_its_replacement_is_written(self):
        with self.writer() as desk:
            self.show(desk, 0)
            write, gate = desk.generate, threading.Event()
            self.addCleanup(gate.set)
            desk.generate = lambda *a: gate.wait(3) and write(*a)
            self.item = dict(self.item, facts=dict(ships=130))
            desk.update(self.frame, [self.item])
            self.assertTrue(desk.jobs)
            self.assertEqual(desk.display("a", [self.item])[0]["title"], "Edition 1")
            # Another edition arrives before the writer is done. The article still counts.
            newer = dict(self.item, facts=dict(ships=131))
            desk.update(self.frame, [newer])
            gate.set()
            self.item = newer
            shown = self.show(desk, 1)
            self.assertEqual((shown["title"], shown["facts"]), ("Edition 2", dict(ships=130)))
            self.assertEqual(desk.stats["discarded"], 0)
            self.assertEqual(len(self.calls), 2)

    def test_reversed_outcome_or_lost_sector_removes_the_article_at_once(self):
        for before, after in ((dict(sectorOwner="argon"), dict(sectorOwner="xenon")),
                              (dict(outcome=dict(winner="argon")), dict(outcome=dict(winner="xenon"))),
                              (dict(ongoing=True), dict(ongoing=False)),
                              (dict(outcome=dict(kind="one-sided")), dict(outcome=dict(kind="costly"))),
                              (dict(recovered=False), dict(recovered=True))):
            with self.subTest(after=after), self.writer() as desk:
                self.frame["stale"] = False
                self.item = dict(self.item, facts=dict(before, ships=len(self.calls)))
                self.assertEqual(self.show(desk, 0)["status"], "rewritten")
                self.item = dict(self.item, facts=dict(after, ships=len(self.calls)))
                self.frame["stale"] = True  # Nothing can be written now.
                self.assertIs(self.show(desk, 1), self.item)
                self.frame["stale"] = False
                self.assertEqual(self.show(desk, 2)["status"], "rewritten")

    def test_ownership_and_retreat_override_the_hold_even_without_new_losses(self):
        for tag, before, after in (
            ("Territory", dict(current="argon"), dict(current="xenon")),
            ("Contest", dict(assaults=[dict(attacker="argon", start=500, outcome=None)]),
                         dict(assaults=[dict(attacker="argon", start=500, outcome="retreat")])),
        ):
            with self.subTest(tag=tag), self.writer() as desk:
                self.item = dict(self.item, tag=tag, facts=before)
                self.assertEqual(self.show(desk, 0)["status"], "rewritten")
                self.item = dict(self.item, facts=after)
                self.frame["stale"] = True
                self.assertIs(self.show(desk, 1), self.item)
                self.frame["stale"] = False
                self.assertEqual(self.show(desk, 2)["status"], "rewritten")

    def test_article_expires_when_no_replacement_arrives(self):
        with self.writer() as desk, self.assertLogs("frontpage", "INFO"):
            self.show(desk, 0)
            def fail(*args):
                raise editor_cli.Unavailable("CLI timeout")
            desk.generate = fail
            self.item = dict(self.item, facts=dict(ships=130))
            self.assertEqual(self.show(desk, 60)["title"], "Edition 1")
            self.assertEqual(self.show(desk, 659)["title"], "Edition 1")
            self.assertIs(self.show(desk, 660), self.item)

    def test_article_does_not_return_with_old_figures_after_a_long_absence(self):
        with self.writer() as desk:
            self.show(desk, 0)
            desk.update(dict(self.frame, time=86580), [])
            self.item = dict(self.item, facts=dict(ships=130))
            self.frame["stale"] = True
            self.assertIs(self.show(desk, 3600), self.item)

    def test_organization_rename_never_shows_the_old_name(self):
        with self.writer() as desk:
            self.frame["playerOrganization"] = "Old Name"
            self.show(desk, 0)
            self.frame.update(playerOrganization="New Name", stale=True)
            self.assertIs(self.show(desk, 1), self.item)
            self.frame["stale"] = False
            self.assertEqual(self.show(desk, 2)["title"], "Edition 2")

    def test_rename_discards_a_completed_draft_awaiting_publication(self):
        with self.writer() as desk:
            self.frame["playerOrganization"] = "Old Name"
            desk.update(self.frame, [self.item])
            next(iter(desk.jobs)).result(timeout=3)
            self.frame.update(playerOrganization="New Name", stale=True)
            self.assertIs(self.show(desk, 1), self.item)
            self.assertEqual(desk.stats["discarded"], 1)
            self.frame["stale"] = False
            self.assertEqual(self.show(desk, 2)["title"], "Edition 2")
            self.assertNotIn("previous_coverage", self.calls[-1])

    def test_held_article_drops_links_that_left_the_edition(self):
        with self.writer() as desk:
            self.item["thread"] = [dict(id=3, time=86400)]
            self.assertIn("thread", self.show(desk, 0))
            self.item = dict(self.item, time=86580)
            del self.item["thread"]
            held = self.show(desk, 60)
            self.assertEqual(held["title"], "Edition 1")
            self.assertNotIn("thread", held)

    def test_cache_is_specific_to_provider(self):
        with self.writer() as old:
            old.identity = ("claude", "low")
            self.show(old, 0)
        self.calls.clear()
        for name, count in (("claude", 1), ("claude", 1), ("codex", 2)):
            with self.writer(name) as desk:
                self.assertEqual(self.show(desk, 0)["editor"], name)
                self.assertEqual(len(self.calls), count)

    def test_provider_failures_retry_an_unchanged_story_only_three_times(self):
        for error in ("unexpected model", "CLI timeout", "request failed", "CLI failure"):
            with self.subTest(error=error), self.writer() as desk, patch.object(editor, "time") as clock, \
                    self.assertLogs("frontpage", "INFO"):
                def fail(*args):
                    raise editor_cli.Unavailable(error)
                desk.generate = fail
                for elapsed in range(0, 1801, 60):
                    clock.monotonic.return_value = 100 + elapsed
                    self.assertIs(self.show(desk, elapsed), self.item)
                self.assertEqual(desk.stats["scheduled"], 3)
                self.assertEqual(desk.stats["unavailable"], 3)

    def test_one_failed_request_does_not_leave_a_finished_story_unwritten(self):
        with self.writer() as desk, patch.object(editor, "time") as clock, self.assertLogs("frontpage", "INFO"):
            write = desk.generate
            def fail(*args):
                raise editor_cli.Unavailable("request failed")
            desk.generate = fail
            clock.time.return_value = clock.monotonic.return_value = 100
            self.assertIs(self.show(desk, 0), self.item)
            desk.generate = write
            clock.monotonic.return_value = 159
            self.assertIs(self.show(desk, 59), self.item)
            clock.monotonic.return_value = 160
            self.assertEqual(self.show(desk, 60)["title"], "Edition 1")

    def test_repeated_failures_back_off_until_a_new_revision_succeeds(self):
        with self.writer() as desk, patch.object(editor, "time") as clock, self.assertLogs("frontpage", "INFO"):
            success = desk.generate
            clock.time.return_value = 100
            def fail(*args):
                raise editor_cli.Unavailable("CLI timeout")
            desk.generate = fail
            now = 0
            for i, delay in enumerate((60, 120, 240, 480, 960, 1800, 1800)):
                clock.monotonic.return_value = now
                self.item = dict(self.item, facts=dict(ships=200 + 20*i))
                self.assertIs(self.show(desk, now), self.item)
                self.assertEqual(desk.pause_until, now + delay)
                now += delay
            desk.generate = success
            self.item = dict(self.item, facts=dict(ships=400))
            clock.monotonic.return_value = now - 1
            self.assertIs(self.show(desk, now - 1), self.item)
            clock.monotonic.return_value = now
            self.assertEqual(self.show(desk, now)["status"], "rewritten")
            desk.generate = fail
            self.item = dict(self.item, facts=dict(ships=420))
            self.show(desk, now + 1)
            self.assertEqual(desk.pause_until, now + 60)

    def test_missing_structured_output_and_other_models_never_publish_free_text(self):
        raw = dict(title="private headline", body="private response")
        with patch.object(editor_cli.subprocess, "Popen") as start:
            proc = start.return_value.__enter__.return_value
            proc.returncode = 0
            for model, reason in ((editor_cli.CLAUDE_MODEL, "missing_structured_output"),
                                  ("opus", "unexpected_model"), ("different-model", "unexpected_model")):
                reply = dict(modelUsage={model: {}}, result=json.dumps(raw), session_id="private session")
                if reason == "unexpected_model":
                    reply["structured_output"] = raw
                proc.communicate.return_value = json.dumps(reply).encode(), None
                with self.subTest(model=model), self.assertLogs("frontpage", "INFO") as logs, self.writer() as desk:
                    desk.generate = lambda *a: editor_cli.generate("claude", "claude.exe", *a)
                    self.assertIs(self.show(desk, 0), self.item)
                    self.assertIn("reason=" + reason, str(logs.output))
                    self.assertNotIn("private", str(logs.output))
                    self.assertFalse(desk.accepted)

    def test_rejection_reasons_are_specific_and_keep_draft_data_out_of_logs(self):
        cases = [("unexpected_fields", dict(title="title", body="text", private=1)),
                 ("missing_title", dict(body="private")),
                 ("empty_body", dict(title="private", body=" ")),
                 ("body_not_text", dict(title="private", body=42)),
                 ("title_contains_nul", dict(title="private\0", body="text")),
                 ("body_invalid_unicode", dict(title="private", body="\ud800")),
                 ("invalid_json line=2 column=1", None)]
        for reason, draft in cases:
            def generate(*_):
                if draft is None:
                    return json.loads('{"title":"private"\n')
                return draft
            with self.subTest(reason=reason), self.assertLogs("frontpage", "INFO") as logs, self.writer() as desk:
                desk.generate = generate
                self.assertIs(self.show(desk, 0), self.item)
                self.assertEqual(desk.stats["rejected"], 1)
                self.assertIn("Editor rejected story=1", str(logs.output))
                self.assertIn("reason=" + reason, str(logs.output))
                self.assertNotIn("private", str(logs.output))
                self.assertFalse(desk.accepted)

    def test_research_refuses_writes_private_tables_and_save_switches(self):
        research = editor_research.Research(self.path, "a", self.item, threading.Event())
        for sql in ("DELETE FROM checkpoint", "SELECT * FROM checkpoint"):
            self.assertTrue(research.call("query", dict(sql=sql))[1])
        with self.db:
            self.db.execute("UPDATE checkpoint SET run='b'")
        self.assertTrue(research.call("query", dict(sql="SELECT 1"))[1])
        self.assertTrue(research.changed_run)
