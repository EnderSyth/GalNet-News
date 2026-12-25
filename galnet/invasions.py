"""What each invasion still needs, how earlier ones ended and what they put at risk for the player.

The launch threshold is one condition among several. A claiming station
and a recorded transfer of control are separate observations."""
from collections import defaultdict
import json
import re

if __package__:
    from . import battle, collection, intel, threats
    from .angles import ordinal
    from .voice import _verb, faction_name, prose_name, sentence
    from .figures import money
else:
    import battle, collection, intel, threats
    from angles import ordinal
    from voice import _verb, faction_name, prose_name, sentence
    from figures import money

HOUR, DAY = 3600, 86400
PREPARING, ATTACKING, RETREATING, ENDING = "prepare_for_invasion", "beachhead", "retreat", "handoff"
LABELS = {PREPARING: "preparing", ATTACKING: "attacking", RETREATING: "retreating"}
# md/factiongoal_invade_space.xml, $PhaseParams.$MaxTime: normal and long-range forces.
LIMITS = {PREPARING: (HOUR, 2 * HOUR), ATTACKING: (600, HOUR)}
# The log's own words: a run's first reading, and a plan that vanished between two readings.
OPENING, GONE = "opening", "gone"
# A start time is only known when the reading before it is recent.
STEP = 120
# Surveys and force readings older than this say nothing about now.
FRESH = 600
# MD timestamps the force before the bridge publishes its next two-second
# snapshot. Only an explicit match for the new phase can cross that boundary.
PUBLISH_SKEW = 5
MIN_PREP = 600
HEAVY_LOSSES = 10  # Ships lost by the attacker before withdrawal.
FIGHT = 5  # Ships destroyed on both sides during an attack. Fewer are stragglers.
PATIENCE = 3  # Attacks in a row without a fight, after which another order says nothing.
KEEP = 20000
SIZES = ("s", "m", "l", "xl")
NOBODY = (None, "", "ownerless", "unknown")


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS invasion_log (
            run TEXT, time REAL, faction TEXT, sector TEXT, phase TEXT, reason TEXT, expedition INTEGER, timed INTEGER,
            PRIMARY KEY(run, time, faction, sector));
    """)


def record(db, run, plans, clock, timed):
    """Append every change of phase. The plan table keeps only the current one."""
    known, opened = {}, False
    for faction, sector, phase in db.execute(
            "SELECT faction, sector, phase FROM invasion_log WHERE run=? ORDER BY time", (run,)):
        opened = True
        known[faction, sector] = phase
    rows = [] if opened else [("", "", OPENING, None, 0)]
    for (faction, sector), (phase, expedition, reason) in plans.items():
        if known.pop((faction, sector), None) != phase:
            rows.append((faction, sector, phase, reason, int(expedition)))
    rows += [(faction, sector, GONE, None, 0) for (faction, sector), phase in known.items()
             if phase not in (GONE, OPENING)]
    db.executemany("INSERT OR REPLACE INTO invasion_log VALUES(?,?,?,?,?,?,?,?)",
                   ((run, clock, *row, int(timed and opened)) for row in rows))


def seed(db, run):
    """On upgrade, recover phases from the minute-by-minute force surveys."""
    far = {(f, s) for f, s in db.execute("SELECT faction, sector FROM war_plans WHERE run=? AND expedition=1", (run,))}
    # X4 allows only one way into each of these phases, apart from a timeout that also needs a ready force.
    why = {ATTACKING: "ready", RETREATING: "expired"}
    chain = list(collection.sources(db, run, 1e18))
    for i, (source, cutoff) in enumerate(chain):
        if db.execute("SELECT 1 FROM invasion_log WHERE run=?", (source,)).fetchone():
            continue
        before = None
        # A run's history starts where its parent stopped.
        start = chain[i + 1][1] + .001 if i + 1 < len(chain) else 0
        for survey in reversed(list(collection.history(db, source, "forces", start, cutoff))):
            plans = {(a["faction"], a["sector"]): (a["phase"], (a["faction"], a["sector"]) in far, why.get(a["phase"]))
                     for a in survey["data"]["attacks"]}
            record(db, source, plans, survey["finished"], before is not None and survey["finished"] - before <= STEP)
            before = survey["finished"]


def prune(db):
    db.execute("""DELETE FROM invasion_log WHERE rowid <= (
        SELECT rowid FROM invasion_log ORDER BY rowid DESC LIMIT 1 OFFSET ?)""", (KEEP,))


def chronicle(db, run, end, aliases=None):
    """Steps of every plan by faction and sector, following loaded saves back to the runs they came from."""
    steps, live = defaultdict(list), {}
    for source, cutoff in reversed(list(collection.sources(db, run, end))):
        rows = db.execute("""SELECT time, faction, sector, phase, reason, expedition, timed FROM invasion_log
                             WHERE run=? AND time<=? AND time>? ORDER BY time, phase!=?""",
                          (source, cutoff, end - 7 * DAY, OPENING)).fetchall()
        missing = set()
        for i, (time, faction, sector, phase, reason, expedition, timed) in enumerate(rows):
            if phase == OPENING:
                # The same save can no longer hold a plan that its first reading does not show.
                present = {(r[1], r[2]) for r in rows[i + 1:] if r[0] == time}
                missing = live.keys() - present
                for key in missing:
                    steps[key].append(dict(time=time, phase=GONE, reason=None, expedition=False, timed=False))
                    del live[key]
                continue
            key = faction, sector
            if key in missing:
                # Only bridge a gap created by the opening survey. An observed
                # withdrawal or a real disappearance must separate two launches.
                missing.remove(key)
                if phase != GONE and time - steps[key][-1]["time"] <= STEP:
                    steps[key].pop()
                    live[key] = steps[key][-1]["phase"]
            if live.get(key) == phase:
                if aliases is not None and phase == ATTACKING:
                    aliases[faction, sector, time] = steps[key][-1]["time"]
                continue  # Read again after a reload. The earlier run knows when it began.
            steps[key].append(dict(time=time, phase=phase, reason=reason, expedition=bool(expedition), timed=bool(timed)))
            if phase == GONE:
                live.pop(key, None)
            else:
                live[key] = phase
    return steps


def resumed(db, run, plans, clock):
    """Plans that were already in this phase when the save was made. Listing them late is not news."""
    opening, = db.execute("SELECT min(time) FROM invasion_log WHERE run=? AND phase=?", (run, OPENING)).fetchone()
    if opening is None or clock - opening > STEP:
        return {}
    steps = chronicle(db, run, clock)
    return {key: steps[key][-1]["time"] for key, (phase, *_) in plans.items()
            if steps.get(key) and steps[key][-1]["phase"] == phase and steps[key][-1]["time"] < opening}


def _control(db, run, end):
    """Sector transfers are independent events, including after a withdrawal."""
    found = defaultdict(list)
    for source, cutoff in collection.sources(db, run, end):
        for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND kind='control'
                                  AND game_time<=? AND game_time>?""", (source, cutoff, end - DAY)):
            e = json.loads(raw)
            found[e["sector"]].append(dict(time=e["time"], previous=e.get("previous"), current=e["current"]))
    for rows in found.values():
        rows.sort(key=lambda e: e["time"])
    return found


def _assignments(db, run, start, end, cache):
    """Only explicit defence assignments identify allies. Keep the compact index across polls."""
    assignments, used = defaultdict(list), set()
    for source, cutoff in collection.sources(db, run, end):
        for stamp, in db.execute("""SELECT finished FROM collection_history
                WHERE run=? AND kind='forces' AND finished BETWEEN ? AND ?""", (source, start, cutoff)):
            key = source, stamp
            used.add(key)
            if key not in cache:
                survey = next(collection.history(db, source, "forces", stamp, stamp))
                cache[key] = {(d["against"], d["sector"], d["faction"], d["time"])
                              for d in survey["data"]["defences"]}
            for foe, sector, faction, time in cache[key]:
                assignments[foe, sector].append((time, time, faction))
    for key in cache.keys() - used:
        del cache[key]
    for sector, against, faction, first, last in db.execute("""SELECT sector, against, faction, first, ended
            FROM defence_plans WHERE run=? AND first<=? AND (ended IS NULL OR ended>=?)""", (run, end, start)):
        for foe in against.split("+"):
            assignments[foe, sector].append((first, last if last is not None else end, faction))
    return assignments


def _toll():
    return dict(ships=0, stations=0, credits=0, unpriced=0)


def _losses(db, run, attacks, end):
    """Track the two sides separately. An attacker's kills can include third parties."""
    by = defaultdict(list)
    for attack in attacks:
        attack.update(lost=_toll(), destroyed=_toll(), defenderLost=_toll(), shipsDestroyedByOwner={}, lastFight=None)
        by[attack["sector"]].append(attack)
    if not attacks:
        return
    for time, owner, other, sector, asset, credits in db.execute("""SELECT time, owner, other, sector, asset, credits
            FROM war_log WHERE run=? AND time>=? AND time<=?""", (run, min(a["launched"] for a in attacks), end)):
        for attack in by.get(sector, ()):
            if owner == other or not attack["launched"] <= time <= (attack["ended"] or end):
                continue
            attacker = attack["faction"]
            sides = []
            if owner == attacker:
                sides.append("lost")
            if other == attacker:
                sides.append("destroyed")
                if asset == "ship":
                    victims = attack["shipsDestroyedByOwner"]
                    victims[owner] = victims.get(owner, 0) + 1
            if owner in attack["defenders"]:
                sides.append("defenderLost")
            if attacker in (owner, other) and (owner in attack["defenders"] or other in attack["defenders"]):
                attack["lastFight"] = max(time, attack["lastFight"] or 0)
            for side in sides:
                toll = attack[side]
                toll["ships" if asset == "ship" else "stations"] += 1
                toll["credits"] += credits
                toll["unpriced"] += int(not credits)
    # A direct hit can establish fighting before the first confirmed destruction.
    if any(a["ended"] is None for a in attacks):
        for source, cutoff in collection.sources(db, run, end):
            for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND kind='hit'
                    AND game_time BETWEEN ? AND ?""", (source, end - 120, cutoff)):
                hit = json.loads(raw)
                for attack in by.get(hit["sector"], ()):
                    if attack["ended"] is not None or hit["time"] < attack["launched"]:
                        continue
                    pair = {hit["owner"], hit["other"]}
                    if attack["faction"] in pair and pair.intersection(attack["defenders"]):
                        attack["lastFight"] = max(hit["time"], attack["lastFight"] or 0)


def attacks(db, run, steps, end, owners=None, cache=None, control=None):
    """Resolve one attempt per beachhead within the verified save lineage."""
    if control is None:
        control = _control(db, run, end)
    if owners is None:
        owners = dict(db.execute("SELECT sector, owner FROM sector_owners WHERE run=?", (run,)))
    starts = [b["time"] for beats in steps.values() for b in beats
              if b["phase"] == ATTACKING and end - DAY < b["time"] <= end]
    if not starts:
        return []
    guards = _assignments(db, run, min(starts), end, cache if cache is not None else {})
    found = []
    for (faction, sector), beats in steps.items():
        for i, beat in enumerate(beats):
            start = beat["time"]
            if beat["phase"] != ATTACKING or not end - DAY < start <= end:
                continue
            after = beats[i + 1] if i + 1 < len(beats) else None
            ended = after["time"] if after else None
            stop = ended if ended is not None else end
            # Reverse later transfers to recover the owner at launch.
            changes = [e for e in control.get(sector, ()) if e["time"] > start]
            holder = changes[0]["previous"] if changes else owners.get(sector)
            defenders = {f for first, last, f in guards[faction, sector] if first <= stop and last >= start}
            defenders.add(holder)
            defenders.difference_update((*NOBODY, faction))
            won = any(e["current"] == faction and e["time"] <= stop for e in changes)
            outcome = ("withdrew" if after and after["phase"] == RETREATING else
                       "captured" if won else "active" if not after else
                       {"claimed": "foothold", "invalid": "cancelled"}.get(after["reason"], "unknown"))
            found.append(dict(faction=faction, sector=sector, launched=start, timed=beat["timed"],
                              holder=holder, defenders=sorted(defenders), ended=ended, outcome=outcome))
    found.sort(key=lambda a: a["launched"])
    _losses(db, run, found, end)
    return found


def muster(data):
    """Warships by faction and size, and builder ships by faction, for each sector in a fleet survey."""
    sectors = {}
    for row in data.values():
        place = sectors.setdefault(row["name"], dict(time=row["time"], ships={}, builders={}))
        place["time"] = min(place["time"], row["time"])
        for key, n in row["counts"].items():
            owner, size, role = key.split("/")
            if role == "fight":
                fleet = place["ships"].setdefault(owner, dict.fromkeys(SIZES, 0))
                fleet[size] += n
            elif role == "build":
                place["builders"][owner] = place["builders"].get(owner, 0) + n
    return sectors


def _forces(db, run, end):
    return next(collection.history(db, run, "forces", end - FRESH, end), None)


def _matches(force, phase, since, previous=None):
    if force["phase"] != phase:
        return False
    stamp = force["time"]
    return stamp >= since or (stamp >= since - PUBLISH_SKEW and (previous is None or stamp > previous))


def _local_surveys(db, run, start, end):
    """Completed sectors can arrive ahead of a full census. Respect save boundaries."""
    local = defaultdict(list)
    for source, cutoff in collection.sources(db, run, end):
        for stamp, name, priority, raw in db.execute("""SELECT time,sector,priority,counts FROM invasion_survey
                WHERE run=? AND time BETWEEN ? AND ?""", (source, start - PUBLISH_SKEW, cutoff)):
            row = dict(name=name, time=stamp, counts=json.loads(raw))
            local[name].append(dict(muster({name: row})[name], priority=bool(priority)))
    return local


def _sightings(surveys, local, sector, since):
    """A regular scan may also appear later in a complete census. Count it once."""
    by_time = {p["time"]: p for s in surveys if (p := s["sectors"].get(sector)) and p["time"] >= since}
    for p in local.get(sector, ()):
        if p["time"] >= since or p["priority"] and p["time"] >= since - PUBLISH_SKEW:
            by_time[p["time"]] = p
    return sorted(by_time.values(), key=lambda p: p["time"], reverse=True)


def ready(force):
    """Only the strength criterion. X4 can still be waiting on other objectives."""
    return bool(force) and force["ready"] is not None and (force["minimum"] or 0) > 0 and force["ready"] >= force["minimum"]


def _standing(db, run, end):
    row = db.execute("SELECT relations FROM standings WHERE run=? AND stamp BETWEEN ? AND ?",
                     (run, end - threats.STANDINGS_AGE, end)).fetchone()
    return threats.foes(json.loads(row[0])) if row else None


def _add_strength(row, key, value):
    row[key] = None if value is None or row[key] is None else row[key] + value


def report(db, run, end, plans, surveys, owners, assets, cache=None, stale=False):
    """The state of every plan, the strength behind each faction and the last day's attacks."""
    steps = chronicle(db, run, end)
    control = _control(db, run, end)
    launched = attacks(db, run, steps, end, owners, cache, control)
    survey = None if stale else _forces(db, run, end)
    local = _local_surveys(db, run, end - HOUR - FRESH, end)
    modes = _standing(db, run, end)
    groups, guards = {}, defaultdict(dict)
    committed = defaultdict(lambda: dict(attack=0, defence=0, attackShips=0, defenceShips=0))
    for a in survey["data"]["attacks"] if survey else ():
        key = a["faction"], a["sector"]
        history = steps.get(key, [])
        previous = history[-2]["time"] if len(history) > 1 else None
        if not 0 <= end - a["time"] <= FRESH:
            continue
        if history and not _matches(a, history[-1]["phase"], history[-1]["time"], previous):
            continue
        groups[key] = a
        _add_strength(committed[a["faction"]], "attack", a["strength"])
        committed[a["faction"]]["attackShips"] += a["ships"]
    for d in survey["data"]["defences"] if survey else ():
        key = d["against"], d["sector"]
        if key not in groups or not 0 <= end - d["time"] <= FRESH:
            continue
        guard = guards[key].setdefault(d["faction"], dict(faction=d["faction"], ships=0, strength=0))
        guard["ships"] += d["ships"]
        _add_strength(guard, "strength", d["strength"])
        _add_strength(committed[d["faction"]], "defence", d["strength"])
        committed[d["faction"]]["defenceShips"] += d["ships"]
    platforms = defaultdict(int)
    for sector, against in db.execute("""SELECT sector, against FROM defence_plans
            WHERE run=? AND code IS NOT NULL AND ended IS NULL""", (run,)):
        for faction in against.split("+"):
            platforms[faction, sector] += 1

    current = surveys[-1] if surveys and not stale and 0 <= end - surveys[-1]["time"] <= FRESH else None
    fleet = current["sectors"] if current else {}
    operations = []
    for plan in plans:
        faction, sector = plan["faction"], plan["sector"]
        beats = steps.get((faction, sector)) or [dict(time=plan["since"], timed=False)]
        phase = next((k for k, label in LABELS.items() if label == plan["phase"]), PREPARING)
        since, timed = beats[-1]["time"], beats[-1]["timed"]
        limit = LIMITS.get(phase)
        deadline = since + limit[plan["expedition"]] if limit and timed and not stale else None
        if phase == PREPARING and deadline and deadline <= end:
            deadline = None
        holder = owners.get(sector)
        force = groups.get((faction, sector))
        if force and not _matches(force, phase, since):
            force = None
        guard = sorted(guards[faction, sector].values(), key=lambda g: -(g["strength"] or 0)) if force else []
        attack = next((a for a in reversed(launched) if (a["faction"], a["sector"]) == (faction, sector)
                       and (a["ended"] is None or phase == RETREATING and a["ended"] == since)), None)
        sides = {faction, *(g["faction"] for g in guard)} | ({holder} if holder not in NOBODY else set())
        field, builder = None, None
        place = fleet.get(sector)
        if phase == ATTACKING:
            seen = _sightings(surveys, local, sector, since)
            place = seen[0] if seen else None
            builder = dict(surveys=len(seen), last=max((p["time"] for p in seen if p["builders"].get(faction)), default=None))
        if place and not stale and 0 <= end - place["time"] <= FRESH:
            field = dict(time=place["time"], ships={f: v for f, v in place["ships"].items() if f in sides},
                         priority=place.get("priority", False), builders=place["builders"],
                         others=sum(sum(v.values()) for f, v in place["ships"].items() if f not in sides))
        ships, stations = (assets or {}).get(sector, (0, 0))
        operations.append(dict(
            faction=faction, sector=sector, phase=plan["phase"], expedition=plan["expedition"], holder=holder,
            since=since, timed=timed, deadline=deadline, earliest=since + MIN_PREP if phase == PREPARING and timed else None,
            force=force, guard=guard, platforms=platforms[faction, sector], field=field, builder=builder,
            lost=attack and attack["lost"], destroyed=attack and attack["destroyed"],
            defenderLost=attack and attack["defenderLost"], lastFight=attack and attack["lastFight"],
            stake=dict(ships=ships, stations=stations, mode=modes.get(faction, "none") if modes is not None else None) if ships or stations else None,
            steps=[dict(time=b["time"], phase=LABELS.get(b["phase"], "ended"), reason=b["reason"], timed=b["timed"])
                   for b in steps.get((faction, sector), ())]))

    fleets = defaultdict(lambda: dict(small=0, large=0, away=0))
    complete = current and all(0 <= end - p["time"] <= FRESH for p in fleet.values())
    for sector, place in fleet.items():
        for faction, sizes in place["ships"].items():
            large = sum(n for size, n in sizes.items() if size != "s")
            fleets[faction]["small"] += sizes["s"]
            fleets[faction]["large"] += large
            fleets[faction]["away"] += large if owners.get(sector) != faction else 0
    involved = {*committed, *(o["holder"] for o in operations), *(o["faction"] for o in operations)} - {*NOBODY, "player"}
    for op in operations:
        if op["force"] is None:
            committed[op["faction"]]["attack"] = None
            if op["holder"] in involved:
                committed[op["holder"]]["defence"] = None
    first = min((beat["time"] for beats in steps.values() for beat in beats), default=None)
    return dict(
        operations=operations, attacks=launched, since=max(first, end - DAY) if first is not None else None,
        transfers={s: control[s] for s in {a["sector"] for a in launched} if s in control},
        surveyed=current and current["time"], measured=survey and survey["finished"],
        factions=[dict(committed[f], id=f, fleet=fleets[f] if complete else None) for f in sorted(involved)])


class Board:
    """Fleet surveys are slow to unpack, so each is read once and kept while an attack could still need it."""

    def __init__(self):
        self.run, self.surveys, self.stamp = None, [], object()
        self.assignments = {}

    def read(self, desk, stale=False):
        db, run, end = desk.db, desk.run, desk.frame["time"]
        stamp = (desk.frame.get("collection") or {}).get("fleetTime")
        if (run, stamp) != (self.run, self.stamp):
            self.surveys = [dict(time=s["finished"], sectors=muster(s["data"]))
                            for s in collection.history(db, run, "fleet", end - HOUR - FRESH, end)][::-1]
            self.run, self.stamp = run, stamp
        return report(db, run, end, desk.plans, self.surveys, desk.owners,
                      desk.assets if desk.inventory_ready else None, self.assignments, stale)


def join_campaigns(news):
    """Show the latest dispatch for a repeated attack. Keep the original attempts for the record."""
    leads, kept = {}, []
    for item in news:  # newest first, from one save's edition
        f = item.get("facts", {})
        if (item["tag"] == "Intel" and f.get("kind") != "warning" and f.get("attacker")
                and f.get("phase") in (ATTACKING, RETREATING, ENDING)
                and any(step[0] == ATTACKING for step in f.get("steps") or ())):
            key = f["attacker"], item["location"], f.get("victim")
            lead = leads.get(key)
            if lead and item["time"] > lead["time"] - DAY:
                lead.setdefault("dispatches", []).append(item)
                continue
            if f.get("attempt", 0) >= 3:
                leads[key] = item
        kept.append(item)
    return kept


def reports(pool, start, end):
    """Everything published about a sector, including reports now folded into a longer story."""
    found = {}
    for item in pool:
        for i in (item, *item.get("dispatches", ())):
            if start <= i["time"] <= end and i["tag"] in ("Intel", "Territory", "Construction", "Capture", "Losses", "Battle", "Contest"):
                found[i["id"]] = dict(id=i["id"], title=i["title"], time=i["time"], tag=i["tag"],
                                      location=i.get("location"), channels=i.get("channels", []))
    return sorted(found.values(), key=lambda i: (-i["time"], -i["id"]))


def _count(toll):
    parts = [battle.count(toll[k], w) for k, w in (("ships", "ship"), ("stations", "station")) if toll[k]]
    return battle.listing(parts) if parts else ""


def history(beats, clock):
    """Every attack order for one target in the last day, with how and when each ended."""
    found = []
    for i, beat in enumerate(beats):
        if beat["phase"] != ATTACKING or not clock - DAY < beat["time"] <= clock:
            continue
        after = beats[i + 1] if i + 1 < len(beats) and beats[i + 1]["time"] <= clock else None
        found.append(dict(start=beat["time"], end=after and after["time"], phase=after and after["phase"],
                          reason=after and after.get("reason"),
                          timed=beat["timed"] and bool(after and after["timed"])))
    return found


def repeated(story, beats, clock, names):
    """From the third attempt on, the pattern is the story."""
    facts, sector = story["facts"], story["location"]
    past = history(beats, clock)
    if facts["phase"] not in (ATTACKING, RETREATING) or len(past) < 3:
        return story
    faction, n = facts["attacker"], len(past)
    earlier = past[:-1]
    failed = all(a["phase"] == RETREATING for a in earlier)
    facts.update(angle="repeat", attempt=n)
    who, nth = faction_name(faction, names), ordinal(n)
    span = battle.elapsed(past[-1]["start"] - past[0]["start"])
    lead, *rest = re.split(r"(?<=\.) ", story["body"])
    if facts["phase"] == ATTACKING:
        story["title"] = f"{who} {_verb(faction, 'orders', 'order')} {nth} assault on {sector}"
        text = f"It is the {nth} attack order GalNet News has recorded there in {span}."
        rest = []  # Reaching the required strength is why every attempt begins.
    else:
        story["title"] = f"{battle.adjective(faction, names)} forces pull back from {sector} for the {nth} time" if failed else story["title"]
        text = f"It was the {nth} attack GalNet News has recorded there in {span}."
    if failed:
        lengths = [a["end"] - a["start"] for a in earlier if a["timed"]]
        each = ""
        if len(lengths) == len(earlier) and max(lengths) - min(lengths) <= 120:
            each = f", each after about {battle.elapsed(sum(lengths) / len(lengths)).removeprefix('about ')}"
        text += f" The previous {battle.number(len(earlier))} all ended in withdrawal{each}."
    story["body"] = " ".join([lead, text, *rest])
    return story


def reconcile(db, run, clock, names):
    """Join re-reported launches once the save ancestry is known, even after publication.

    Only exact log transitions identify an assault. A sector and a short time
    interval alone would also match real withdrawals followed by new orders.
    """
    aliases = {}
    timeline = chronicle(db, run, clock, aliases)
    for (faction, sector), beats in timeline.items():
        last = beats[-1]
        db.execute("""UPDATE war_plans SET changed=?, first=min(first,?)
                      WHERE run=? AND faction=? AND sector=? AND phase=? AND changed>?""",
                   (last["time"], last["time"], run, faction, sector, last["phase"], last["time"]))

    groups = defaultdict(list)
    for article_id, local, raw in db.execute("""
            SELECT e.id, a.run=e.run, e.original FROM edition_articles e JOIN articles a ON a.id=e.id
            WHERE e.run=? AND e.status!='source' AND json_extract(e.original,'$.tag')='Intel'
            AND json_extract(e.original,'$.facts.topic') LIKE 'plan/%'""", (run,)):
        item = json.loads(raw)
        facts = item["facts"]
        key = facts["attacker"], item["location"]
        phase, stamp = facts["phase"], item["time"]
        if phase == ATTACKING:
            start = aliases.get((*key, stamp), stamp)
        elif phase in (RETREATING, ENDING):
            # A withdrawal may already have replaced the local duplicate.
            beats = timeline.get(key, [])
            start = next((a["time"] for a, b in zip(beats, beats[1:])
                          if a["phase"] == ATTACKING and b["time"] == stamp and b["phase"] == phase), None)
        else:
            continue
        if start is not None:
            groups[key, start].append((article_id, local, item))

    for ((faction, sector), start), rows in groups.items():
        rows.sort(key=lambda r: (r[2]["time"], r[0]))
        original, latest = rows[0][2], rows[-1][2]
        end = latest["facts"]["phase"] != ATTACKING
        recorded = [t for p, t, _ in latest["facts"].get("steps", []) if p == ATTACKING]
        if len(rows) == 1 and (not recorded or recorded[-1] == start):
            continue
        beats = timeline.get((faction, sector), [])
        launch = next((b for b in beats if b["time"] == start and b["phase"] == ATTACKING), None)
        if not launch:
            continue
        # Reuse the original plan's preparation and earlier attempts, and
        # preserve a genuine later outcome even if it arrived before restore.
        first = original["facts"]
        steps = [s for s in first.get("steps", []) if s[1] < start]
        steps.append([ATTACKING, start, launch["reason"]])
        stamp = latest["time"] if end else start
        facts = latest["facts"] if end else first
        if end:
            steps.append([facts["phase"], stamp, facts.get("reason")])
        story = intel._story(faction, sector, facts["phase"], ATTACKING if end else None,
                             facts.get("expedition", False), min(first.get("first", start), start),
                             stamp, facts.get("victim"), names, facts.get("reason"), steps)
        story = debrief(db, run, story, stamp, names)
        # Never change another save's article. Fork its corrected copy here.
        local_ids = [i for i, local, _ in rows if local]
        db.executemany("DELETE FROM inherited WHERE run=? AND article_id=?",
                       ((run, i) for i, local, _ in rows if not local))
        db.executemany("DELETE FROM articles WHERE run=? AND id=?", ((run, i) for i in local_ids[:-1]))
        yield local_ids[-1] if local_ids else None, story


def debrief(db, run, story, clock, names):
    """Use the same attempt and the same save boundaries as Record."""
    facts = story["facts"]
    if facts["phase"] in (ATTACKING, RETREATING):
        story = repeated(story, chronicle(db, run, clock).get((facts["attacker"], story["location"]), []), clock, names)
    if facts["phase"] not in (RETREATING, ENDING):
        return story
    attacker, sector = facts["attacker"], story["location"]
    key = attacker, sector
    beats = chronicle(db, run, clock).get(key, [])
    if len(beats) < 2 or beats[-2]["phase"] != ATTACKING or beats[-1]["time"] != clock:
        return story
    attempts = attacks(db, run, {key: beats[-2:]}, clock)
    if not attempts:
        return story
    attack = attempts[0]
    start = attack["launched"]
    if not any(phase == ATTACKING and when == start for phase, when, _ in facts["steps"]):
        # A reload gives war_plans a new local start. Fork the inherited dispatch
        # under its original topic so the contested-sector story counts one launch.
        prior = db.execute("""SELECT original FROM edition_articles WHERE run=?
            AND json_extract(original,'$.tag')='Intel' AND json_extract(original,'$.location')=?
            AND json_extract(original,'$.facts.attacker')=? AND json_extract(original,'$.facts.phase')=?
            AND json_extract(original,'$.time')=? LIMIT 1""", (run, sector, attacker, ATTACKING, start)).fetchone()
        if prior:
            saved = json.loads(prior[0])["facts"]
            facts.update(topic=saved["topic"], first=saved.get("first", start),
                         steps=[*saved.get("steps", []), facts["steps"][-1]])
        else:
            facts["steps"].insert(-1, [ATTACKING, start, beats[-2]["reason"]])
    facts["defenders"] = attack["defenders"]
    facts["defenderLost"] = attack["defenderLost"]
    surveys = (dict(sectors=muster(s["data"])) for s in collection.history(db, run, "fleet", start, clock))
    seen = _sightings(surveys, _local_surveys(db, run, start, clock), sector, start)
    if seen:
        field = seen[0]["ships"]
        ours = sum(field.get(attacker, {}).values())
        defenders = attack["defenders"]
        theirs = sum(sum(field.get(f, {}).values()) for f in defenders)
        facts["field"] = dict(time=seen[0]["time"], attackers=ours, defenders=theirs if defenders else None)
        if facts["phase"] == RETREATING:
            facts["builder"] = any(p["builders"].get(attacker) for p in seen)
    if _count(attack["lost"]) or _count(attack["destroyed"]):
        facts.update(lost=attack["lost"], destroyed=attack["destroyed"],
                     shipsDestroyedByOwner=attack["shipsDestroyedByOwner"])
    return after_action(story, names)


def after_action(story, names):
    facts = story["facts"]
    attacker = facts["attacker"]
    who, adjective = sentence(prose_name(attacker, names)), battle.adjective(attacker, names)
    field, defenders = facts.get("field"), facts["defenders"]
    text, notes = [], []
    if field:
        ours, theirs = field["attackers"], field["defenders"]
        against = "" if not defenders else (
            f" and {battle.number(theirs) if theirs else 'none'} from {battle.listing([prose_name(f, names) for f in defenders])}")
        if ours:
            text.append(f"The last fleet survey of the attack counted {battle.count(ours, adjective + ' warship')} there{against}.")
        if "builder" in facts:
            (notes if facts.get("attempt") or facts.get("lost", {}).get("ships", 0) >= HEAVY_LOSSES else text).append(
                f"{'An' if adjective[0] in 'AEIOU' else 'A'} {adjective} construction ship was seen in the sector."
                if facts["builder"] else f"No {adjective} construction ship was seen in the sector.")
    if "lost" in facts:
        lost, destroyed = facts["lost"], facts["destroyed"]
        victims = facts.get("shipsDestroyedByOwner", {})
        # Defender losses can also include kills by a third party.
        direct = sum(victims.get(f, 0) for f in defenders)

        def worth(toll):
            prefix = "at least" if toll["unpriced"] else "an estimated"
            return f", worth {prefix} {money(toll['credits'])}" if toll["credits"] else ""

        # The scale of a withdrawal depends on the attacker's own losses.
        if facts["phase"] == RETREATING and not facts.get("attempt") and lost["ships"] >= HEAVY_LOSSES:
            story["title"] += f" after losing {battle.count(lost['ships'], 'ship')}"
            start = next((when for phase, when, _ in reversed(facts["steps"]) if phase == ATTACKING), None)
            if start is not None and start < story["time"]:
                span = battle.elapsed(story["time"] - start)
                story["body"] = story["body"].replace(f"from {story['location']}.", f"from {story['location']} after {span}.")
        if _count(lost) and _count(destroyed):
            detail = f"{who} lost {_count(lost)}{worth(lost)}, and destroyed {_count(destroyed)}{worth(destroyed)}."
            if not destroyed["stations"] and 0 < direct < destroyed["ships"]:
                sides = battle.listing([prose_name(f, names) for f in defenders if victims.get(f)])
                others = [f for f in victims if f not in defenders and f not in ("ownerless", "unknown")]
                remainder = (f" and {battle.number(victims[others[0]])} from {prose_name(others[0], names)}"
                             if len(others) == 1 and victims[others[0]] + direct == destroyed["ships"] else "")
                text.insert(0, f"{who} lost {_count(lost)} and destroyed {_count(destroyed)}, "
                               f"including {battle.number(direct)} from {sides}{remainder}.")
                notes.append(detail)
            else:
                text.append(detail)
        else:
            side, verb = (lost, "lost") if _count(lost) else (destroyed, "destroyed")
            text.append(f"{who} {verb} {_count(side)}{worth(side)}.")
    if text:
        story["body"] += "\n\n" + " ".join(text)
    if notes:
        story.setdefault("notes", []).extend(notes)
    return story


def fought(attack):
    lost, destroyed = attack["lost"], attack["destroyed"]
    return lost["ships"] + destroyed["ships"] >= FIGHT or bool(lost["stations"] + destroyed["stations"])


def uneventful(attempts):
    """The latest attempts all ended in withdrawal without a fight."""
    recent = attempts[-PATIENCE:]
    return len(recent) == PATIENCE and all(a["outcome"] == "withdrew" and not fought(a) for a in recent)


def _track_record(db, run, faction, sector, clock):
    """How many assaults came before, if nothing came of the latest ones."""
    beats = chronicle(db, run, clock).get((faction, sector), [])
    past = attacks(db, run, {(faction, sector): beats}, clock)
    return len(past) if uneventful(past) else 0


def warnings(db, run, clock, owners, assets, names):
    """A force at the strength threshold targets a sector where the player has property. Repelled fleets
    often regroup for the same target within the hour, so say it once in two."""
    if not any(ships or stations for ships, stations in assets.values()):
        return
    survey = _forces(db, run, clock)
    if not survey or clock - survey["finished"] > 180:
        return
    modes = _standing(db, run, clock)
    for a in survey["data"]["attacks"]:
        faction, sector = a["faction"], a["sector"]
        ships, stations = assets.get(sector, (0, 0))
        if a["phase"] != PREPARING or not ready(a) or not (ships or stations):
            continue
        # The survey can be a minute behind the plans.
        row = db.execute("SELECT phase, changed FROM war_plans WHERE run=? AND faction=? AND sector=?", (run, faction, sector)).fetchone()
        if not row or row[0] != PREPARING or not _matches(a, PREPARING, row[1]) or clock - a["time"] > 180:
            continue
        topic = f"ready/{faction}/{sector}"
        if db.execute("""SELECT 1 FROM edition_articles WHERE run=? AND json_extract(original,'$.facts.topic')=?
                         AND json_extract(original,'$.time')>?""", (run, topic, clock - 2 * HOUR)).fetchone():
            continue
        mode = modes and modes.get(faction)
        earlier = _track_record(db, run, faction, sector, clock)
        holder = owners.get(sector)
        have = battle.listing([battle.count(n, w) for n, w in ((ships, "ship"), (stations, "station")) if n])
        target = "the unclaimed sector of " + sector if holder == "ownerless" else sector
        if holder not in (*NOBODY, "player"):
            target += ", held by " + prose_name(holder, names)
        operator = sentence(prose_name("player", names))
        body = f"{sentence(prose_name(faction, names))} now {_verb(faction, 'has', 'have')} enough strength in position for an assault on {target}. Other launch conditions may still be pending. {operator} has {have} there."
        if mode == "all":
            body += f" {battle.adjective(faction, names)} warships attack all of its ships on sight."
        elif mode == "warships":
            body += f" {battle.adjective(faction, names)} warships attack its military ships on sight."
        elif modes is not None:
            body += f" {battle.adjective(faction, names)} warships do not currently attack its ships on sight."
        if earlier:
            body += f" GalNet News has recorded {battle.number(earlier)} assaults there today. The latest ones all ended in withdrawal without a fight."
        yield None, dict(
            tag="Intel", location=sector, time=survey["finished"], title=f"{battle.adjective(faction, names)} fleet ready to strike {sector}",
            body=body, channels=[f for f in dict.fromkeys((faction, holder)) if f in names],
            facts=dict(kind="warning", topic=topic, phase=PREPARING, attacker=faction, sectorOwner=holder,
                       playerOrganization=names.get("player"), hostile=modes is None or mode in ("all", "warships"),
                       strength=a["ready"], minimum=a["minimum"], ships=ships, stations=stations))
