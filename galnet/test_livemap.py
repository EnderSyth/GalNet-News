import json
import struct
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import livemap
import server

ROOT = Path(__file__).resolve().parent


def page(payload="", revision=2, age=0):
    raw = payload.encode()
    head = struct.pack("<IIQd", revision, len(raw), int((time.time() - age) * 1000), 50.0)
    return (head + b"one").ljust(livemap.HEADER, b"\0") + raw


class PageTests(unittest.TestCase):
    def test_map_appearance(self):
        frame = livemap.parse("#contacts|10|0\nXEN-123|m|fight:hostile:-90|xenon|S|3|1||0|N | 2\n"
                              "TEL-123|s|mine:neutral:bad|teladi|S|0|0||0|Miner\n"
                              "#stations|10|0\nBOR-123|wharf:neutral|boron|S|2|0|Wharf\n")
        ship, miner = frame["ships"]
        self.assertEqual((ship["role"], ship["stance"], ship["name"]), ("fight", "hostile", "N | 2"))
        self.assertAlmostEqual(ship["heading"], 4.71238898)
        self.assertNotIn("heading", miner)
        self.assertEqual(frame["stations"][0]["kind"], "wharf")
        self.assertEqual(frame["stations"][0]["stance"], "neutral")

    def test_game_icons(self):
        frame = livemap.parse("#own|10|0\nABC-123|s|fight:own:90:ship_s_heavyfighter_01|player|S|0|0||0|Misfit\n"
                              "ABC-124|s|fight:own:0:null|player|S|0|0||0|A: B\n"
                              "#stations|10|0\nFAC-123|factory:neutral:null:hightech:0|argon|S|2|0|Chips\n"
                              "HQQ-123|wharf:neutral:mapob_wharf:null:1|argon|S|2|0|Wharf\n")
        ships = {s["id"]: s for s in frame["ships"]}
        self.assertEqual((ships["ABC-123"]["icon"], ships["ABC-123"]["stance"]), ("ship_s_heavyfighter_01", "own"))
        self.assertAlmostEqual(ships["ABC-123"]["heading"], 1.5707963)
        self.assertNotIn("icon", ships["ABC-124"])
        factory, wharf = frame["stations"]
        self.assertEqual((factory["group"], "icon" in factory, "hq" in factory), ("hightech", False, False))
        self.assertEqual((wharf["icon"], "group" in wharf, wharf["hq"]), ("mapob_wharf", False, True))

    def test_news_from_another_load_or_ahead_of_map_is_suppressed(self):
        now = int(time.time() * 1000)
        live = dict(session="321-9876", time=9000, loaded=now - 1500)
        frame = dict(session="321-9875", published=now, stale=False, time=8999, run="current",
                     ship="Scout", sector="Prime", owners={"Prime": "argon"}, plans=[{"sector": "Prime"}])
        publication = frame, [dict(time=t) for t in [9001, 8999, 100]], {}
        self.assertEqual(livemap.overlay(publication, live)["news"], [dict(time=8999)])
        for change in (dict(session="456-9876"), dict(time=9001), dict(published=now - 1600), dict(stale=True)):
            self.assertIsNone(livemap.overlay((frame | change, *publication[1:]), live))
        self.assertIsNone(livemap.overlay(publication, live | dict(loaded=None)))
        self.assertIsNone(livemap.overlay(None, live))
        # A closed game leaves the last edition, marked as old, over the range that was asked for.
        closed = livemap.overlay((frame | dict(stale=True), [dict(time=100, title="Old", body="Long")], {}), None, 4)
        self.assertEqual((closed["stale"], closed["hours"], closed["news"]), (True, 4, [dict(time=100, title="Old")]))
        self.assertFalse(livemap.overlay(publication, None)["stale"])

    def test_incomplete_or_stale(self):
        for revision, age in [(0, 0), (1, 0), (2, 30)]:
            self.assertIsNone(livemap.read_page(page(revision=revision, age=age)))
        session, _, clock, payload = livemap.read_page(page("#own|1|0\n"))
        self.assertEqual((session, clock, payload), ("one", 50.0, "#own|1|0\n"))

    def test_nothing_running(self):
        with patch.object(livemap, "CHANNEL", r"Local\X4Mods.GalNet.Map.none"):
            self.assertEqual(livemap.body(), b"null")

    def test_rows(self):
        found = livemap.parse("\n".join([
            "#contacts|10.5|1", "AAA-111|s|fight|xenon|Sol_macro|15|-20||0|N", "bad row",
            "BBB-222|s|fight|argon|sol_macro|oops|0||0|Broken", "CCC-333|m|trade|argon|sol_macro|0|0||0|Sold ship",
            "#own|11|0", "CCC-333|m|trade|player|sol_macro|1.2e+02|0|AAA-000|1|\x1b[ship_icon]Mine | all \x1b#FF00FF00#mine\x1bX",
            "#space|9|0", "s|SOL_macro", "g|sol_macro|10|-10", "g|sol_macro|x|1", ""]))
        self.assertEqual([s["id"] for s in found["ships"]], ["AAA-111", "CCC-333"])
        raider, mine = found["ships"]
        self.assertEqual((raider["sector"], raider["x"], raider["y"], raider["docked"]), ("sol_macro", 1.5, -2.0, False))
        self.assertEqual((mine["owner"], mine["x"], mine["docked"], mine["leader"]), ("player", 12.0, True, "AAA-000"))
        self.assertEqual(mine["name"], "Mine | all mine")
        self.assertEqual((found["sectors"], found["gates"]), (["sol_macro"], [["sol_macro", 1.0, -1.0]]))
        self.assertEqual((found["truncated"], found["surveyed"]["own"]), (["contacts"], 11.0))
        self.assertIsNone(found["player"])

    @patch.object(livemap, "CHANNEL", r"Local\X4Mods.GalNet.Map.test")
    @patch.object(server, "CHANNEL", r"Local\X4Mods.GalNet.test")
    def test_native_publisher(self):
        exe = ROOT.parent / "build/galnet/Release/bridge_test.exe"
        if not exe.exists():
            self.skipTest("Build the native tests first, see Data and checks in README.md")
        with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as test:
            try:
                self.assertEqual(test.stdout.readline().strip(), b"published")
                frame = json.loads(livemap.body())
                self.assertEqual(frame["time"], 230)
                self.assertEqual(frame["session"], server.snapshot()["session"])
                self.assertLessEqual(frame["loaded"], frame["published"])
                perf = frame["performance"]
                self.assertEqual(perf["sections"]["own"], dict(rows=2, seconds=0, maxBatch=2))
                self.assertGreater(perf["withBatch"]["frames"], 0)
                self.assertEqual([perf["queries"][q][0][0] for q in ("control", "visible", "bulk")], [0, 22, 8500])
                self.assertEqual(frame["player"], dict(sector="cluster_14_sector001_macro", x=0.1, y=0.2, id="PLY-001", name="Behemoth"))
                self.assertEqual(sorted(s["id"] for s in frame["ships"]), ["PLY-001", "PLY-002", "XEN-001"])
                self.assertEqual([s["name"] for s in frame["stations"]], ["ARG Wharf | East", "Satellite"])
                self.assertEqual(frame["stations"][0]["x"], -25.0)
                self.assertEqual(frame["gates"], [["cluster_14_sector001_macro", 50.0, -110.0]])
                self.assertEqual(frame["truncated"], [])
            finally:
                test.communicate(input=b"\n", timeout=5)
        self.assertEqual(test.returncode, 0)
        self.assertIsNone(livemap.snapshot())


class AtlasTests(unittest.TestCase):
    def test_server_has_every_file(self):
        for path in ("/map", "/map.mjs", "/map.css", "/atlas.mjs", "/atlas.json"):
            self.assertTrue((ROOT / server.FILES[path][0]).is_file(), path)

    def test_links_match_gates(self):
        atlas = json.loads((ROOT / "atlas.json").read_text(encoding="utf-8"))
        sectors = {s["id"]: s for s in atlas["sectors"]}
        self.assertEqual(len(sectors), len({s["name"] for s in atlas["sectors"]}))
        for link in atlas["links"]:
            (a, *here), (b, *there) = link["ends"]
            self.assertNotEqual(a, b)
            if link["kind"] == "gate":
                self.assertIn(b, [g.get("to") for g in sectors[a]["gates"] if [g["x"], g["y"]] == here])
                self.assertIn(a, [g.get("to") for g in sectors[b]["gates"] if [g["x"], g["y"]] == there])
        # The panel and the full map have to agree about every sector.
        panel = (ROOT / "galaxy.mjs").read_text(encoding="utf-8")
        for sector in sectors.values():
            self.assertIn(json.dumps(sector["name"], ensure_ascii=False) + "]", panel)


if __name__ == "__main__":
    unittest.main()
