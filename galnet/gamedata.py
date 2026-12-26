"""Names, average prices and relationships from X4. Rebuild with tools/build_newsroom_data.py."""
import json
from pathlib import Path
import re

try:
    DATA = json.loads((Path(__file__).resolve().parent / "gamedata.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    DATA = {"ships": {}, "macros": {}, "uses": {}, "near": {}, "averagePrices": {}}

CIVIL_TYPES = {"transporter", "courier", "freighter", "miner", "largeminer", "builder", "tug", "compactor"}
CIVIL_PURPOSES = {"trade", "mine", "build", "salvage", "dismantling"}
# The most newsworthy hull first.
CAPITALS = ("battleship", "carrier", "destroyer", "resupplier", "expeditionary", "scavenger",
            "builder", "freighter", "largeminer")
WARSHIPS = {"battleship", "carrier", "destroyer"}
WORDS = {"resupplier": "resupply ship", "builder": "construction ship", "largeminer": "mining ship",
         "expeditionary": "expedition ship", "scavenger": "scavenger", "heavyfighter": "heavy fighter",
         "miner": "mining ship", "compactor": "salvage ship"}


def base_name(name):
    """X4 prefixes generated names with the owner, as in PAR Zeus E."""
    match = re.fullmatch(r"[A-Z]{3} (.+)", name or "")
    return match[1] if match else name or ""


def hull_name(name):
    """The ship model, without a leading job: Patrol Destroyer Odysseus E is an Odysseus E."""
    if base_name(name) == name:
        return name  # Without an owner prefix, the player chose this name.
    words = base_name(name).split(" ")
    models = (" ".join(words[i:]) for i in range(len(words)))
    return next((m for m in models if m in DATA["ships"]), base_name(name))


def hull(event):
    """The size and type of a ship. The bridge's own size reading wins."""
    size, kind = DATA["ships"].get(hull_name(event.get("name")), (None, None))
    return (event.get("shipClass") or "").removeprefix("ship_") or size, kind


def capital_hull(asset, size, civilian):
    """Class-only reports from older bridges have no duty. Exclude known civilian ships."""
    return asset == "ship" and size in ("l", "xl") and not civilian


def capital(event):
    return capital_hull(event["asset"], hull(event)[0], civil(event))


def rank(event):
    """Sort key for the ship that should lead a story."""
    kind = hull(event)[1]
    return CAPITALS.index(kind) if kind in CAPITALS else len(CAPITALS), -event["credits"]


def word(kind):
    return WORDS.get(kind, kind)


def role(full, name):
    """Recover the job from a full name: PAR Expeditionary Force Zeus E, less PAR Zeus E."""
    full, name = base_name(full), base_name(name)
    if name and full != name and full.endswith(" " + name):
        return full[:-len(name)].strip()
    return None


def civil(event):
    if event["asset"] != "ship":
        return False
    if event.get("purpose") and event["purpose"] != "other":
        return event["purpose"] in CIVIL_PURPOSES
    return hull(event)[1] in CIVIL_TYPES


def duty(macro):
    """What a ship macro is for, in the terms of the loss ledger."""
    purpose = DATA["macros"].get(macro.lower())
    return ("military" if purpose in ("fight", "auxiliary") else
            "civilian" if purpose in CIVIL_PURPOSES else "unknown")


def near(sector):
    return DATA["near"].get(sector, [])
