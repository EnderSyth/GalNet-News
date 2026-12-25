"""Which sectors are dangerous to the player, by the player's own standings rather than anyone else's."""
from collections import defaultdict
import gzip
import json
import re
import xml.etree.ElementTree as ET

if __package__:
    from . import collection, war
    from .combat import UNKNOWN
else:
    import collection, war
    from combat import UNKNOWN

HOUR = 3600
CHUNK = 1 << 20
# X4's fixed relation ranges, in libraries/factions.xml. Standings of -25 and -20 on the player's screen.
# An enemy above both, such as a faction at -15, does not open fire.
KILL, KILL_WARSHIPS, FRIEND = -.32, -.1, .01
# Factions with Plunder jobs in libraries/jobs.xml. That order robs anyone short of a friend, then turns hostile.
ROBBERS = {"scaleplate", "buccaneers", "fallensplit", "freesplit", "hatikvah", "loanshark"}
CIVILIANS = {"trade", "mine", "build", "salvage"}
# A sweep spans multiple minutes. Expire each sector independently, even on a cache hit.
FLEET_AGE = 600
HIT_AGE = 120
STANDINGS_AGE = 15 * 60


def setup(db):
    db.execute("CREATE TABLE IF NOT EXISTS standings (run TEXT PRIMARY KEY, stamp REAL, relations TEXT)")


def read_standings(path):
    """The player's relations from a save. The factions come early, so this reads only the first few megabytes."""
    opener = gzip.open if path.suffix == ".gz" else open
    marker = b'<faction id="player"'
    with opener(path, "rb") as stream:
        buf = b""
        while marker not in buf:
            chunk = stream.read(CHUNK)
            if not chunk:
                return None
            buf = buf[-len(marker):] + chunk
        buf = buf[buf.index(marker):] + stream.read(CHUNK)
    found = re.search(rb"<relations\b[^>]*>.*?</relations>", buf.split(b"</faction>")[0], re.S)
    if not found:
        return None
    standings = defaultdict(float)
    for entry in ET.fromstring(found[0]):
        # Boosters are recent changes on top of the lasting relation. They fade slowly.
        if entry.tag in ("relation", "booster") and entry.get("faction"):
            standings[entry.get("faction")] += float(entry.get("relation", 0))
    return dict(standings)


def remember(db, run, stamp, standings):
    if standings is None:
        return
    with db:
        # A restarted companion identifies the loaded save again. Keep any later reading.
        db.execute("""INSERT INTO standings VALUES(?,?,?) ON CONFLICT(run) DO UPDATE
                      SET stamp=excluded.stamp, relations=excluded.relations WHERE excluded.stamp>=stamp""",
                   (run, stamp, json.dumps(standings)))
        db.execute("DELETE FROM standings WHERE run!=?", (run,))


def foes(standings):
    """How each faction treats the player: 'all' ships, 'warships' only, or 'robs' traders."""
    found = {}
    for faction in {*standings, *ROBBERS} - {"player"}:
        # Sums of decimals can miss a threshold by a hair.
        value = round(standings.get(faction, 0), 6)
        if value <= KILL:
            found[faction] = "all"
        elif value <= KILL_WARSHIPS:
            found[faction] = "warships"
        elif faction in ROBBERS and value < FRIEND:
            found[faction] = "robs"
    return found


def latest(db, run, end):
    """Cache raw observations only. Freshness depends on the reporting clock."""
    survey = next(collection.history(db, run, "fleet", end - HOUR, end), None)
    if not survey:
        return None
    sectors = {}
    for sector in survey["data"].values():
        place = sectors.setdefault(sector["name"], dict(time=sector["time"], roles={}, warships={}))
        place["time"] = min(place["time"], sector["time"])
        for key, n in sector["counts"].items():
            owner, _, role = key.split("/")
            if owner == "player":
                counts, group = place["roles"], role
            elif role == "fight":
                counts, group = place["warships"], owner
            else:
                continue
            counts[group] = counts.get(group, 0) + n
    return dict(time=survey["finished"], sectors=sectors)


def _hits(db, run, start, end):
    # One hit is reported per sector visit. It establishes neither ongoing fire nor survival.
    for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND kind='hit'
            AND game_time>? AND game_time<=? AND json_extract(after_value,'$.owner')='player'
            ORDER BY game_time DESC""", (run, max(start, end - HIT_AGE), end)):
        yield json.loads(raw)


def report(db, run, start, end, survey, owners, assets, stale=False, here=None):
    """Separate what happened to us, local traffic losses and the last patrol sighting."""
    row = db.execute("SELECT stamp, relations FROM standings WHERE run=? AND stamp<=?", (run, end)).fetchone()
    stamp = row[0] if row else None
    modes = foes(json.loads(row[1])) if row else {}
    places = defaultdict(lambda: dict(kills={}, lastTradeLoss=None, lost=0, credits=0, unpriced=0, losses=[], hits=[]))
    lost = set()
    for time, code, owner, other, sector, asset, civil, credits, model in db.execute("""
            SELECT time, code, owner, other, sector, asset, civil, credits, model FROM war_log
            WHERE run=? AND time>? AND time<=? AND (owner='player' OR civil=1)
            ORDER BY time DESC""", (run, start, end)):
        if owner == "player":
            place = places[sector]
            lost.add(code)
            place["lost"] += 1
            place["credits"] += credits
            place["unpriced"] += int(not credits)
            place["losses"].append(dict(time=time, code=code, asset=asset, model=model,
                                        attacker=other, credits=credits))
        elif sector != UNKNOWN and war._trade_loss(owner, other):
            if places[sector]["lastTradeLoss"] is None:
                places[sector]["lastTradeLoss"] = time
            kills = places[sector]["kills"]
            kills[other] = kills.get(other, 0) + 1

    if not stale:
        seen = set()
        for hit in _hits(db, run, start, end):
            code = hit["code"]
            if code not in lost and code not in seen:
                seen.add(code)
                places[hit["sector"]]["hits"].append(dict(code=code, asset=hit["asset"],
                    time=hit["time"], attacker=hit["other"], name=hit.get("name")))

    fleet = survey["sectors"] if survey else {}
    sectors = []
    # The ownership sweep can include docked ships. Never add the census to it or
    # infer the role of an unclassified hull. Until the sweep arrives, show census only.
    names = set(places) | set(assets or {}) | {s for s, v in fleet.items() if v["roles"]}
    if here and here != UNKNOWN:
        names.add(here)
    for name in sorted(names):
        place = places[name]
        local = fleet.get(name)
        observed = local["time"] if local else None
        fresh = not stale and observed is not None and 0 <= end - observed <= FLEET_AGE
        roles = local["roles"] if fresh else {}
        surveyed = sum(roles.values()) if fresh else None
        ships, stations = assets.get(name, (0, 0)) if assets is not None else (surveyed or 0, 0)
        if not (name == here or ships or stations or place["lost"] or place["hits"] or place["kills"]):
            continue
        there = {f: n for f, n in local["warships"].items()
                 if modes.get(f) in ("all", "warships")} if fresh else {}
        owner = owners.get(name)
        sectors.append(dict(place, name=name, here=name == here, owner=owner, enemy=modes.get(owner) == "all",
                            ships=ships, stations=stations, roles=roles, surveyedShips=surveyed,
                            traders=sum(n for role, n in roles.items() if role in CIVILIANS),
                            observed=observed, fresh=fresh, there=there))
    return dict(time=end, stamp=stamp, standingsOld=stamp is not None and end - stamp > STANDINGS_AGE,
                surveyed=survey["time"] if survey else None, inventory=assets is not None,
                stale=stale, sectors=sectors, foes=modes)
