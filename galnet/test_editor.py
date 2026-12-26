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
                        token = start.call_args.kwargs["env"]["GALNET_RESEARCH_TOKEN"]
                        Path(command[command.index("--output-last-message") + 1]).write_text(json.dumps(answer))
                    else:
                        self.assertIn("--restricted", command)
                        self.assertIn("--strict-mcp-config", command)
                        config = Path(command[command.index("--mcp-config") + 1])
                        token = json.loads(config.read_text())["mcpServers"]["galnet"]["headers"]["Authorization"].split()[1]
                    self.assertNotIn(token, " ".join(command))
                    for tool in research.tools:
                        self.assertIn(tool["name"], " ".join(command))
                    return json.dumps(dict(modelUsage={"opus": {}}, result=json.dumps(answer))).encode(), None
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
                             identity=(provider, "low"), label=provider)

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

    def test_rolling_war_gets_new_copy_even_when_net_losses_barely_change(self):
        with self.writer() as desk:
            self.assertEqual(self.show(desk, 0)["title"], "Edition 1")
            for seconds, n in ((60, 94), (180, 92)):
                self.item = dict(self.item, time=86520 + seconds,
                                 facts=dict(sides=dict(xenon=dict(ships=n), split=dict(ships=11)), credits=165787081))
                self.assertIs(self.show(desk, seconds), self.item)
            self.assertIs(self.show(desk, 299), self.item)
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
            self.assertIs(self.show(desk, 305), self.item)
            self.frame["stale"] = False
            self.assertEqual(self.show(desk, 305)["title"], "Edition 3")

    def test_cache_is_specific_to_provider(self):
        for name, count in (("claude", 1), ("claude", 1), ("codex", 2)):
            with self.writer(name) as desk:
                self.assertEqual(self.show(desk, 0)["editor"], name)
                self.assertEqual(len(self.calls), count)

    def test_research_refuses_writes_private_tables_and_save_switches(self):
        research = editor_research.Research(self.path, "a", self.item, threading.Event())
        for sql in ("DELETE FROM checkpoint", "SELECT * FROM checkpoint"):
            self.assertTrue(research.call("query", dict(sql=sql))[1])
        with self.db:
            self.db.execute("UPDATE checkpoint SET run='b'")
        self.assertTrue(research.call("query", dict(sql="SELECT 1"))[1])
        self.assertTrue(research.changed_run)
