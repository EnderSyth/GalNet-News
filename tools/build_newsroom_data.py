"""Write galnet/gamedata.json from the newest unpacked game version.

Run after tools/Extract-Reference.ps1 when a game update changes ships, wares or sectors:
    python tools/build_newsroom_data.py
It keeps hull sizes and roles, ware uses and average prices, and which sectors
are one jump apart.
"""
from collections import Counter, defaultdict
import json
import re
import xml.etree.ElementTree as ET

from build_galaxy_map import GALAXY, ROOT, game_files, texts

# Drones, deployables and personal craft are never news.
SKIP = {"personalvehicle", "xsdrone", "smalldrone", "lasertower", "escapepod", "distressdrone"}
# Finished goods are not wares themselves, so group them.
BUILDS = {"ship": "ship hulls", "module": "station modules", "equipment": "ship equipment"}


def nodes(path, tag):
    return ET.parse(path).getroot().iter(tag)


def ships(base, resolve):
    found = {}
    for path in game_files(base, "assets/units/size_*/macros/ship_*_macro.xml"):
        for macro in nodes(path, "macro"):
            label, kind = macro.find("properties/identification"), macro.find("properties/ship")
            size = (macro.get("class") or "").removeprefix("ship_")
            if label is None or kind is None or kind.get("type") in SKIP or size not in ("s", "m", "l", "xl"):
                continue
            name = resolve(label.get("name", ""))
            if name:
                found[name] = [size, kind.get("type")]
    return dict(sorted(found.items()))


def macros(base):
    """The bridge reports a new ship by its macro. The purpose tells a warship from a trader."""
    found = {}
    for path in game_files(base, "assets/units/size_*/macros/ship_*_macro.xml"):
        for macro in nodes(path, "macro"):
            kind, purpose = macro.find("properties/ship"), macro.find("properties/purpose")
            if kind is not None and purpose is not None and kind.get("type") not in SKIP:
                found[macro.get("name").lower()] = purpose.get("primary")
    return dict(sorted(found.items()))


def wares(base, resolve):
    names, prices, uses = {}, {}, defaultdict(list)
    for path in game_files(base, "libraries/wares.xml"):
        for ware in nodes(path, "ware"):
            if ware.get("id") and ware.get("name"):
                names[ware.get("id")] = resolve(ware.get("name"))
            # Raw Scrap is traded without an economy tag. Station modules
            # also use container transport but are not cargo deliveries.
            tags = ware.get("tags", "").split()
            if (ware.get("id") and "module" not in tags and
                    ware.get("transport") in {"container", "solid", "liquid", "condensate"}):
                price = ware.find("price")
                if price is not None and (average := int(price.get("average", 0))) > 0:
                    prices[ware.get("id")] = average
    for path in game_files(base, "libraries/wares.xml"):
        for ware in nodes(path, "ware"):
            tags = set((ware.get("tags") or "").split())
            product = next((label for tag, label in BUILDS.items() if tag in tags), None)
            if "economy" in tags:
                product = names[ware.get("id")]
            if not product:
                continue
            for method in ware.findall("production"):
                if method.get("method") == "xenon":
                    continue  # Xenon build straight from ore and silicon.
                for part in method.findall("primary/ware"):
                    if product not in uses[part.get("ware")]:
                        uses[part.get("ware")].append(product)
    # A ware that feeds everything, such as Energy Cells, needs no explanation.
    demand = Counter(p for products in uses.values() for p in products)
    products = {k: sorted(v, key=lambda p: (p not in BUILDS.values(), demand[p], p))[:4]
                for k, v in sorted(uses.items()) if len(v) <= 15}
    return products, dict(sorted(prices.items())), {k: names[k] for k in sorted(prices) if names.get(k)}


def neighbours(base, resolve):
    names, sectors, gates = {}, defaultdict(list), defaultdict(set)
    for path in game_files(base, "libraries/mapdefaults.xml"):
        for data in nodes(path, "dataset"):
            label = data.find("properties/identification")
            if label is not None and label.get("name"):
                names[data.get("macro").lower()] = resolve(label.get("name"))
    for path in game_files(base, GALAXY + "/*clusters.xml"):
        for macro in nodes(path, "macro"):
            if macro.get("class") == "cluster":
                for c in macro.iter("connection"):
                    if c.get("ref") == "sectors":
                        name = names.get(c.find("macro").get("ref").lower())
                        if name and name != "Unknown System":
                            sectors[macro.get("name").lower()].append(name)
    for path in game_files(base, GALAXY + "/galaxy.xml"):
        for c in nodes(path, "connection"):
            if c.get("ref") == "destination":
                a, b = (re.search(r"cluster_\d+", p.lower())[0] + "_macro"
                        for p in (c.get("path"), c.find("macro").get("path")))
                gates[a].add(b)
                gates[b].add(a)
    return {name: sorted({*members, *(n for g in gates[cluster] for n in sectors[g])} - {name})
            for cluster, members in sorted(sectors.items()) for name in members}


def main():
    base = max((ROOT / "reference").iterdir(), key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)])
    resolve = texts(base)
    uses, prices, labels = wares(base, resolve)
    data = dict(version=base.name, ships=ships(base, resolve), macros=macros(base), uses=uses,
                averagePrices=prices, wareNames=labels, near=neighbours(base, resolve))
    (ROOT / "galnet" / "gamedata.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print({k: len(v) for k, v in data.items()})


if __name__ == "__main__":
    main()
