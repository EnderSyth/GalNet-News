"""Write galnet/iconnames.json from the newest unpacked game version.

Run after tools/Extract-Reference.ps1 when a game update changes ships, wares or stations:
    python tools/build_icon_names.py
It keeps only English names and the icon the game assigns to each, so the map can choose an icon when
the bridge does not send one. The artwork itself stays in the game folder: see galnet/icons.py.
"""
import json
import re
import xml.etree.ElementTree as ET

from build_galaxy_map import ROOT, game_files


def reader(base):
    found = {}
    for path in game_files(base, "t/0001-l044.xml"):
        for page in ET.parse(path).getroot().iter("page"):
            for t in page.iter("t"):
                # Bare parentheses hold translator notes. Escaped ones are part of the name.
                text = re.sub(r"(?<!\\)\((?:\\.|[^)\\])*\)", "", t.text or "")
                found[page.get("id"), t.get("id")] = text

    def resolve(value, depth=0):
        if depth < 8:
            value = re.sub(r"\{(\d+),\s*(\d+)\}", lambda m: resolve(found.get((m[1], m[2]), ""), depth + 1), value)
        return value if depth else re.sub(r"\\(.)", r"\1", value).strip()
    return resolve


def labels(base, pattern, resolve):
    """Every named macro with an icon of its own."""
    found = {}
    for path in game_files(base, pattern):
        for macro in ET.parse(path).getroot().iter("macro"):
            label = macro.find("properties/identification")
            if label is not None and label.get("icon") and resolve(label.get("name", "")):
                found.setdefault(resolve(label.get("name")), []).append((macro.get("class"), label.get("icon")))
    return found


def main():
    base = max((ROOT / "reference").iterdir(), key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)])
    resolve = reader(base)
    ships = {}
    for name, uses in labels(base, "assets/units/size_*/macros/*_macro.xml", resolve).items():
        choices = {icon for kind, icon in uses if kind in ("ship_s", "ship_m", "ship_l", "ship_xl")}
        if len(choices) == 1:
            ships[name] = choices.pop()
        elif choices:
            print("skipped", name, sorted(choices))
    stations = {name: uses[0][1] for name, uses in labels(base, "assets/structures/**/*_macro.xml", resolve).items()
                if any(kind == "station" for kind, _ in uses)}
    groups = {}
    for path in game_files(base, "libraries/waregroups.xml"):
        for group in ET.parse(path).getroot().iter("group"):
            if group.get("factorymapicon"):
                groups[group.get("id")] = group.get("factorymapicon")
                stations[resolve(group.get("factoryname", ""))] = group.get("factorymapicon")
    for path in game_files(base, "libraries/wares.xml"):
        for ware in ET.parse(path).getroot().iter("ware"):
            if ware.get("factoryname") and ware.get("group") in groups:
                stations[resolve(ware.get("factoryname"))] = groups[ware.get("group")]
    stations.pop("", None)
    data = {key: dict(sorted(value.items())) for key, value in dict(ships=ships, stations=stations, groups=groups).items()}
    (ROOT / "galnet/iconnames.json").write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n", encoding="utf-8", newline="\n")
    print({key: len(value) for key, value in data.items()})


if __name__ == "__main__":
    main()
