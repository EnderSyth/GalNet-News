"""Write galnet/atlas.json, the sector layouts for the GalNet map, from the newest unpacked game version.

Run after tools/build_galaxy_map.py when a game update changes the galaxy:
    python tools/build_sector_map.py
Only positions, sector names, gate links and highway routes are kept. Distances inside a sector are in km,
with north up (the game's +z axis).
"""
from collections import Counter
import json
import math
import re
import xml.etree.ElementTree as ET

from build_galaxy_map import GALAXY, ROOT, SCALE, corners, game_files, offset, texts

STEPS = 6  # Straight pieces per highway segment.
FLOOR = 100  # Smallest half-width of a sector in km, so an almost empty one is not magnified.
WIDE = 400  # A sector that reaches further than this is centred on its contents instead of its origin.


def macros(base, pattern, kind):
    for path in game_files(base, GALAXY + "/" + pattern):
        for macro in ET.parse(path).getroot().iter("macro"):
            if macro.get("class") == kind:
                yield macro.get("name").lower(), macro


def km(connection):
    """Offsets inside a sector, in km with north up. offset() already flips z for the screen."""
    x, y = offset(connection)
    return x / 1000, -y / 1000


def children(macro, ref):
    return [c for c in macro.findall("connections/connection") if c.get("ref") == ref]


def curve(points):
    """Sample a highway's spline. Each segment is a cubic Bezier with handles of a third of its length."""
    def number(p, key):
        return float(p.get(key, 0))
    knots = [((number(p, "x"), number(p, "z")), (number(p, "tx"), number(p, "tz")),
              number(p, "inlength"), number(p, "outlength")) for p in points]
    line = []
    for (a, ta, _, out), (b, tb, into, _) in zip(knots, knots[1:]):
        c = [a[i] + ta[i] * out / 3 for i in (0, 1)]
        d = [b[i] - tb[i] * into / 3 for i in (0, 1)]
        for k in range(STEPS):
            t = k / STEPS
            line.append([(1 - t) ** 3 * a[i] + 3 * (1 - t) ** 2 * t * c[i] + 3 * (1 - t) * t * t * d[i] + t ** 3 * b[i]
                         for i in (0, 1)])
    return line + [list(knots[-1][0])] if knots else []


def frame(points):
    """Center and half-width in km of the area to draw."""
    reach = max((math.hypot(*p) for p in points), default=0)
    if reach <= WIDE:
        return [0, 0], round(max(FLOOR, reach))
    center = [round((min(p[i] for p in points) + max(p[i] for p in points)) / 2) for i in (0, 1)]
    return center, round(max(math.dist(p, center) for p in points))


def anchor(path):
    """The sector and gate connection at one end of a link."""
    parts = path.lower().split("/")
    return next(p for p in parts if re.search(r"_sector\d+_connection$", p) and not p.startswith(("zone", "tzone"))), parts[-2], parts[-1]


def main():
    base = max((ROOT / "reference").iterdir(), key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)])
    resolve = texts(base)
    names = {}
    for path in game_files(base, "libraries/mapdefaults.xml"):
        for data in ET.parse(path).getroot().iter("dataset"):
            label = data.find("properties/identification")
            if label is not None and label.get("name"):
                names[data.get("macro").lower()] = resolve(label.get("name"))

    zones = dict(macros(base, "*zones.xml", "zone"))
    routes = dict(macros(base, "*zonehighways.xml", "highway"))
    layouts, gates, homes = {}, {}, {}
    for macro, node in macros(base, "*sectors.xml", "sector"):
        layout = layouts[macro] = {"gates": [], "roads": []}
        for c in children(node, "zones"):
            x, y = km(c)
            homes[macro, c.get("name").lower()] = (x, y)
            zone = zones.get(c.find("macro").get("ref").lower())
            for gate in children(zone, "gates") if zone is not None else []:
                dx, dy = km(gate)
                ref = gate.find("macro")
                kind = "accelerator" if ref is not None and "accelerator" in ref.get("ref", "") else "gate"
                spot = {"x": round(x + dx, 1), "y": round(y + dy, 1), "kind": kind}
                gates[macro, c.get("name").lower(), gate.get("name").lower()] = spot
                layout["gates"].append(spot)
        for c in children(node, "zonehighways"):
            road = routes.get(c.find("macro").get("ref").lower())
            if road is None:
                continue
            x, y = km(c)
            line = [[round(x + px / 1000, 1), round(y + pz / 1000, 1)]
                    for px, pz in curve(road.findall("properties/boundaries/boundary/splineposition"))]
            layout["roads"].append(line)

    places, clusters, sector_of = {}, {}, {}
    links = []
    for path in game_files(base, GALAXY + "/galaxy.xml"):
        for c in ET.parse(path).getroot().iter("connection"):
            if c.get("ref") == "clusters":
                places[c.find("macro").get("ref").lower()] = tuple(v / SCALE for v in offset(c))
            elif c.get("ref") == "destination":
                links.append((c.get("path"), c.find("macro").get("path")))
    highways = []
    for cluster, node in macros(base, "*clusters.xml", "cluster"):
        clusters[cluster] = [(c.find("macro").get("ref").lower(), *offset(c)) for c in children(node, "sectors")]
        for c in children(node, "sectors"):
            sector_of[c.get("name").lower()] = c.find("macro").get("ref").lower()
        for c in children(node, "sechighways"):
            ends = {e.get("ref"): e.find("macro").get("path").lower().split("/")
                    for e in c.findall("macro/connections/connection")}
            if {"entrypoint", "exitpoint"} <= ends.keys():
                highways.append([ends[k][-2:] for k in ("entrypoint", "exitpoint")])

    sectors = []
    for cluster, (x, y) in places.items():
        for (macro, *_), (dx, dy, size) in zip(clusters[cluster], corners(clusters[cluster])):
            sectors.append({"id": macro, "name": names.get(macro, ""), "cluster": cluster,
                            "x": round(x + dx, 2), "y": round(y + dy, 2), "r": size, **layouts[macro]})
    # Unnamed placeholders cannot be reached. The galaxy panel leaves out the same ones.
    counts = Counter(s["name"] for s in sectors)
    sectors = [s for s in sectors if s["name"] and s["name"] != "Unknown System" and counts[s["name"]] == 1]
    kept = {s["id"] for s in sectors}

    joined, missing = [], 0
    for pair in links:
        ends = []
        for path in pair:
            sector, zone, gate = anchor(path)
            macro = sector_of.get(sector)
            spot = gates.get((macro, zone, gate))
            if macro in kept and spot:
                ends.append((macro, spot))
        if len(ends) == 2:
            for (_, spot), (other, _) in zip(ends, reversed(ends)):
                spot["to"] = other
            joined.append({"kind": "gate", "ends": [[m, s["x"], s["y"]] for m, s in ends]})
        else:
            missing += 1
    for pair in highways:
        ends = [(sector_of.get(sector), zone) for sector, zone in pair]
        spots = [homes.get(e) for e in ends]
        if all(spots) and all(m in kept for m, _ in ends):
            joined.append({"kind": "highway", "ends": [[m, round(x, 1), round(y, 1)] for (m, _), (x, y) in zip(ends, spots)]})
        else:
            missing += 1

    # Distant empty zones would shrink everything else, so only count what the map draws.
    drawn = {s["id"]: [(g["x"], g["y"]) for g in s["gates"]] + [p for road in s["roads"] for p in road] for s in sectors}
    for link in joined:
        for macro, x, y in link["ends"]:
            drawn[macro].append((x, y))
    for s in sectors:
        s["center"], s["extent"] = frame(drawn[s["id"]])

    out = ROOT / "galnet" / "atlas.json"
    body = ",\n".join(json.dumps(s, ensure_ascii=False, separators=(",", ":")) for s in sectors)
    tail = ",\n".join(json.dumps(j, separators=(",", ":")) for j in joined)
    out.write_text(f'{{"version":"{base.name}",\n"sectors":[\n{body}\n],\n"links":[\n{tail}\n]}}\n', encoding="utf-8", newline="\n")
    print(f"{len(sectors)} sectors, {sum(len(s['gates']) for s in sectors)} gates, {sum(len(s['roads']) for s in sectors)} "
          f"local highways and {len(joined)} links from X4 {base.name}. {missing} links lead to sectors that are left out.")


if __name__ == "__main__":
    main()
