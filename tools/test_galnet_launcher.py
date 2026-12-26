"""Windows integration checks for the staged DLL and frozen companion, without X4."""
import _winapi
from contextlib import closing, contextmanager
import ctypes
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import unittest
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "mods/galnet_bridge"
HOST = ROOT / "build/galnet/Release/launcher_test.exe"


class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The default build leaves the test programs out, so an old one could test code that is gone.
        if HOST.stat().st_mtime < (ROOT / "native/galnet/launcher_test.cpp").stat().st_mtime:
            raise AssertionError("launcher_test.exe is older than its source. Build the launcher_test target.")

    @staticmethod
    def cleanup_bundle(temp):
        # Windows can briefly keep image sections mapped after process exit.
        for _ in range(20):
            try:
                temp.cleanup()
                return
            except PermissionError:
                time.sleep(.1)
        temp.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="GalNet test ü ", dir=ROOT / "build")
        self.addCleanup(self.cleanup_bundle, temp)
        self.base = Path(temp.name)
        mod = self.base / "extensions/galnet_bridge"
        self.dll = mod / "native/galnet_bridge_live.dll"
        self.dll.parent.mkdir(parents=True)
        shutil.copyfile(MOD / "native/galnet_bridge.dll", self.dll)
        self.folder = mod / "companion"
        shutil.copytree(MOD / "companion", self.folder, ignore=shutil.ignore_patterns("manual-only.txt"))
        self.data = self.base / "profile/GalNet"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.env = dict(os.environ, GALNET_PORT=str(port), LOCALAPPDATA=str(self.data.parent),
                        GALNET_OLLAMA_MODEL="")

    @contextmanager
    def host(self):
        with subprocess.Popen([HOST, self.dll], env=self.env, cwd=self.base, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as host:
            try:
                yield host
            finally:
                if host.poll() is None:
                    host.communicate("exit\n", timeout=5)

    def command(self, host, command="load"):
        host.stdin.write(command + "\n")
        host.stdin.flush()
        lines = []
        while (line := host.stdout.readline()) != "ready\n":
            self.assertTrue(line, f"host exited {host.poll()}: {lines}")
            lines.append(line.strip())
        return "\n".join(lines)

    def launched(self, host, command="load"):
        message = self.command(host, command)
        match = re.search(r"Started GalNet.exe pid (\d+)", message)
        self.assertIsNotNone(match, message)
        pid = int(match[1])
        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | 0x1000, False, pid)
        self.addCleanup(_winapi.CloseHandle, handle)
        self.addCleanup(_winapi.WaitForSingleObject, handle, 10000)
        return pid, handle

    def ready(self):
        for _ in range(100):
            try:
                with urllib.request.urlopen(self.url + "/map", timeout=1) as response:
                    self.assertIn("<title>GalNet News · Galaxy map</title>".encode(), response.read())
                with urllib.request.urlopen(self.url + "/industry.mjs", timeout=1) as response:
                    self.assertEqual(response.headers.get_content_type(), "text/javascript")
                    self.assertIn(b"export function industryPage", response.read())
                    return
            except OSError:
                time.sleep(.1)
        log = self.data / "companion.log"
        self.fail(log.read_text(encoding="utf-8") if log.exists() else "No companion log")

    def stopped(self, handle):
        self.assertEqual(_winapi.WaitForSingleObject(handle, 10000), _winapi.WAIT_OBJECT_0)
        self.assertEqual(_winapi.GetExitCodeProcess(handle), 0)

    def test_reload_and_exit(self):
        with self.host() as host:
            pid, handle = self.launched(host)
            self.assertEqual(ctypes.windll.kernel32.GetPriorityClass(handle), 0x4000)  # Below normal.
            for _ in range(4):  # Include the bootloader window before HTTP starts.
                self.assertIn("already reserved", self.command(host))
            self.ready()
            self.command(host, "unload")
            self.assertEqual(_winapi.WaitForSingleObject(handle, 1100), _winapi.WAIT_TIMEOUT)
            self.ready()
            self.assertIn("already reserved", self.command(host))
            self.ready()
            self.assertEqual(_winapi.WaitForSingleObject(handle, 0), _winapi.WAIT_TIMEOUT)
        self.stopped(handle)
        log = (self.data / "companion.log").read_text(encoding="utf-8")
        self.assertEqual(log.count("GalNet News listening"), 1)
        self.assertIn(f"GalNet News listening on http://localhost:{self.env['GALNET_PORT']}/", log)
        self.assertIn(f"PID {pid}", log)
        self.assertIn("GalNet News stopped", log)
        self.assertNotIn("Debug logging on", log)
        self.assertFalse((self.folder / "_internal/data").exists())
        with closing(sqlite3.connect(self.data / "galnet.sqlite3")) as db:
            self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
        with self.host() as host:
            _, second = self.launched(host, "load debug")
            self.ready()
        self.stopped(second)
        log = (self.data / "companion.log").read_text(encoding="utf-8")
        self.assertIn("Debug logging on", log)
        self.assertNotIn("open to your network", log)

    def test_abrupt_game_exit(self):
        with self.host() as host:
            _, handle = self.launched(host)
            self.ready()
            host.kill()
            host.wait(timeout=5)
        self.stopped(handle)

    def test_exit_during_boot(self):
        with self.host() as host:
            _, handle = self.launched(host)
        self.stopped(handle)

    def test_existing_manual_companion_is_left_running(self):
        with subprocess.Popen([self.folder / "GalNet.exe", "--no-history"], env=self.env, cwd=self.base) as manual:
            try:
                self.ready()
                with self.host() as host:
                    self.assertIn("in use", self.command(host))
                self.ready()
                self.assertIsNone(manual.poll())
            finally:
                manual.terminate()
                manual.wait(timeout=5)

    def test_manual_mode_and_missing_bundle(self):
        marker = self.folder / "manual-only.txt"
        marker.touch()
        with self.host() as host:
            self.assertIn("manual startup", self.command(host))
            marker.unlink()
            (self.folder / "GalNet.exe").rename(self.folder / "missing.exe")
            self.assertIn("No bundled", self.command(host))
        self.assertFalse(self.data.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
