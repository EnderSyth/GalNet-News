"""Faction war plans, relation drift and the player's stake in a story. These need bridge 1.09, and defences 1.10."""
import json
import re

if __package__:
    from . import battle, gamedata
    from .combat import _verb, faction_name, prose_name, sentence
else:
    import battle, gamedata
    from combat import _verb, faction_name, prose_name, sentence

PHASES = ("prepare_for_invasion", "beachhead", "retreat", "handoff")
LABELS = {"prepare_for_invasion": "preparing", "beachhead": "attacking", "retreat": "retreating", "handoff": "ending"}
# Why X4's faction logic last moved an invasion to another phase.
REASONS = ("ready", "weak", "invalid", "claimed", "expired")
HOUR = 3600
LAPSE = 600
DRIFT, DRIFT_WINDOW = 5, 2 * HOUR
_ID = re.compile(r"[A-Za-z0-9_.-]{1,80}")


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS war_plans (
            run TEXT, faction TEXT, sector TEXT, phase TEXT, expedition INTEGER, first REAL, changed REAL,
            PRIMARY KEY(run, faction, sector));
        CREATE TABLE IF NOT EXISTS relation_scores (
            run TEXT, pair TEXT, stamp REAL, score INTEGER, PRIMARY KEY(run, pair, stamp));
        CREATE TABLE IF NOT EXISTS defence_plans (
            run TEXT, faction TEXT, sector TEXT, mark TEXT, against TEXT, code TEXT, ships INTEGER,
            first REAL, timed INTEGER, ended REAL, PRIMARY KEY(run, faction, sector, mark, first));
    """)


def _sector(name):
    return isinstance(name, str) and 0 < len(name) <= 512 and name.strip() and not name.startswith("Unknown S")


def read_plans(raw):
    """None means that this bridge, or this moment after a reload, has no reading."""
    if not isinstance(raw, list):
        return None
    return {(p["faction"], p["sector"]): (p["phase"], bool(p.get("expedition")),
                                          p["reason"] if p.get("reason") in REASONS else None) for p in raw[:96]
            if isinstance(p, dict) and p.get("phase") in PHASES and _sector(p.get("sector")) and _id(p.get("faction"))}


def _id(value):
    return isinstance(value, str) and _ID.fullmatch(value)


def read_defences(raw):
    """Forces that X4 itself ties to an invasion. A fleet is known by its opponent and a station by its code."""
    if not isinstance(raw, list):
        return None
    found = {}
    for d in raw[:64]:
        if not (isinstance(d, dict) and _id(d.get("faction")) and _sector(d.get("sector"))
                and isinstance(d.get("against"), list) and d["against"] and all(map(_id, d["against"]))):
            continue
        # X4 can list a station against its own faction's invasion. That is not a defence.
        against = [f for f in dict.fromkeys(d["against"]) if f != d["faction"]]
        if not against:
            continue
        code, ships = d.get("code"), d.get("ships")
        if _id(code):
            found[d["faction"], d["sector"], code] = against, code, 0
        elif type(ships) is int and 0 < ships < 1e5:
            found[d["faction"], d["sector"], "@" + against[0]] = against, None, ships
    return found


def defences(db, run, current, clock, baseline):
    """Keep finished defences too. X4 forgets them, but the sector's story still needs the reason."""
    for (faction, sector, mark), (against, code, ships) in current.items():
        row = db.execute("""SELECT first FROM defence_plans WHERE run=? AND faction=? AND sector=? AND mark=?
                            AND (ended IS NULL OR ended>?) ORDER BY first DESC LIMIT 1""",
                         (run, faction, sector, mark, clock - LAPSE)).fetchone()
        if row:
            db.execute("""UPDATE defence_plans SET ended=NULL, ships=max(ships,?)
                          WHERE run=? AND faction=? AND sector=? AND mark=? AND first=?""",
                       (ships, run, faction, sector, mark, row[0]))
        else:
            # Whatever was under way at the first reading started at an unknown time.
            db.execute("INSERT INTO defence_plans VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                       (run, faction, sector, mark, "+".join(against), code, ships, clock, int(not baseline)))
    for faction, sector, mark in db.execute("""SELECT faction, sector, mark FROM defence_plans
                                               WHERE run=? AND ended IS NULL""", (run,)).fetchall():
        if (faction, sector, mark) not in current:
            db.execute("""UPDATE defence_plans SET ended=? WHERE run=? AND faction=? AND sector=? AND mark=?
                          AND ended IS NULL""", (clock, run, faction, sector, mark))


def read_scores(raw, factions):
    if not isinstance(raw, dict):
        return {}
    return {(a, b): v for a, row in raw.items() if a in factions and isinstance(row, dict)
            for b, v in row.items() if b in factions and a != b and type(v) is int and -30 <= v <= 30}


def read_assets(raw):
    if not isinstance(raw, dict):
        return {}
    return {s: v for s, v in list(raw.items())[:400] if _sector(s) and isinstance(v, list) and len(v) == 2
            and all(type(n) is int and 0 <= n < 1e6 for n in v)}


def _story(faction, sector, phase, before, expedition, since, clock, holder, names, reason, steps):
    who, verb = faction_name(faction, names), lambda one, many: _verb(faction, one, many)
    target = sector
    if holder == "ownerless":
        target = f"the unclaimed sector of {sector}"
    elif holder and holder != "unknown":
        target += ", " + ("one of its own sectors" if holder == faction else f"held by {prose_name(holder, names)}")
    subject = sentence(prose_name(faction, names))
    if phase == "prepare_for_invasion":
        title = f"{who} {verb('prepares', 'prepare')} to invade {sector}"
        body = f"{subject} {verb('is', 'are')} gathering warships for an attack on {target}."
        if expedition:
            body += " It appears to be a long-range expedition."
    elif phase == "beachhead":
        again = any(step[0] == "beachhead" for step in steps[:-1])
        title = (f"{who} {verb('renews', 'renew')} assault on {sector}" if again else
                 f"{who} {verb('launches', 'launch')} an invasion of {sector}")
        body = f"{subject} ordered warships {'back ' if again else ''}into {target}."
        if reason == "ready":
            body += " The fleet had reached the strength required for the assault."
        if before and not again:
            minutes = max(1, round((clock - since) / 60))
            delay = "an hour" if minutes == 60 else battle.count(minutes, "minute")
            body += f" The buildup was first reported {delay} earlier."
    elif phase == "retreat":
        title = f"{who} {verb('pulls', 'pull')} back from {sector}"
        body = f"{subject} ordered a withdrawal from {sector}."
        if reason == "expired":
            body += " The fleet failed to establish a station in time."
    elif reason == "claimed":
        title = f"{who} {verb('gains', 'gain')} a foothold in {sector}"
        body = f"{subject} now {verb('has', 'have')} a station in {sector} capable of claiming the sector."
    else:
        title = f"{who} {verb('ends', 'end')} the operation in {sector}"
        body = (f"{subject} stood down the invasion force in {sector}." if before in ("beachhead", "retreat")
                else f"{subject} called off the planned attack on {sector}.")
        body += " The sector is no longer a target." if reason == "invalid" else " The reason is not known."
    return dict(tag="Intel", location=sector, time=clock, title=title, body=body,
                channels=[f for f in dict.fromkeys((faction, holder)) if f in names],
                facts=dict(topic=f"plan/{faction}/{sector}/{since:.0f}", phase=phase, attacker=faction, victim=holder,
                           sectorOwner=holder, expedition=expedition, first=since, reason=reason, steps=steps))


def plans(db, run, current, clock, owners, names, baseline, resumed=()):
    """Store the reading and report changes. The first reading after a load is not news, nor is a plan it missed."""
    known = {(f, s): (phase, first, bool(e)) for f, s, phase, first, e in
             db.execute("SELECT faction, sector, phase, first, expedition FROM war_plans WHERE run=?", (run,))}
    # An invasion can end between two readings. Report it as ended for an unknown reason.
    gone = {k: ("handoff", e, None) for k, (phase, _, e) in known.items() if k not in current and phase == "beachhead"}
    for (faction, sector), (phase, expedition, reason) in sorted({**current, **gone}.items()):
        before, since, _ = known.get((faction, sector), (None, clock, False))
        if (faction, sector) not in gone:
            known.pop((faction, sector), None)
        if before == phase:
            continue
        continued = before is None and (faction, sector) in resumed
        changed = resumed[faction, sector] if continued else clock
        db.execute("INSERT OR REPLACE INTO war_plans VALUES(?,?,?,?,?,?,?)",
                   (run, faction, sector, phase, int(expedition), min(since, changed), changed))
        # The withdrawal already told the end of a failed attack.
        if baseline or continued or phase == "handoff" and before in (None, "retreat"):
            continue
        # Every faction prepares several invasions at once and drops most of them.
        # Only an attack is news, unless the target belongs to the player.
        if owners.get(sector) != "player" and "beachhead" not in (phase, before):
            continue
        topic = f"plan/{faction}/{sector}/{since:.0f}"
        row = db.execute("""SELECT id, json_extract(original,'$.facts.steps') FROM articles
                            WHERE run=? AND json_extract(original,'$.facts.topic')=?
                            ORDER BY id DESC LIMIT 1""", (run, topic)).fetchone()
        steps = [*(json.loads(row[1]) if row and row[1] else []), [phase, clock, reason]]
        yield row[0] if row else None, _story(faction, sector, phase, before, expedition, since, clock,
                                              owners.get(sector), names, reason, steps)
    db.executemany("DELETE FROM war_plans WHERE run=? AND faction=? AND sector=?", ((run, f, s) for f, s in known))


def published(db, run):
    return [dict(faction=f, sector=s, phase=LABELS[p], expedition=bool(e), since=since) for f, s, p, e, since in
            db.execute("SELECT faction, sector, phase, expedition, changed FROM war_plans WHERE run=? ORDER BY changed DESC",
                       (run,)) if p != "handoff"]


def drift(db, run, scores, relations, clock, names):
    """Report a clear trend before it becomes a change of status, once per pair in two hours."""
    for (a, b), score in scores.items():
        pair = f"{a}/{b}"
        rows = db.execute("SELECT stamp, score FROM relation_scores WHERE run=? AND pair=? ORDER BY stamp",
                          (run, pair)).fetchall()
        if rows and rows[-1][1] == score:
            continue
        db.execute("INSERT OR REPLACE INTO relation_scores VALUES(?,?,?,?)", (run, pair, clock, score))
        # A stable score has one old row. Use the value that applied when the window opened.
        old = next((r for r in reversed(rows) if r[0] <= clock - DRIFT_WINDOW), rows[0] if rows else None)
        if not old or abs(score - old[1]) < DRIFT:
            continue
        if a > b and scores.get((b, a)) == score:
            continue  # The same change seen from the other side.
        topic = f"standing/{pair}"
        if db.execute("""SELECT 1 FROM articles WHERE run=? AND json_extract(original,'$.facts.topic')=?
                         AND json_extract(original,'$.time')>?""", (run, topic, clock - DRIFT_WINDOW)).fetchone():
            continue
        better, status = score > old[1], relations.get(a, {}).get(b)
        minutes = max(1, round((clock - max(old[0], clock - DRIFT_WINDOW)) / 60))
        yield None, dict(
            tag="Tension", location="GalNet", time=clock,
            title=f"{faction_name(a, names)} {'warms to' if better else 'turns colder toward'} {faction_name(b, names)}",
            body=f"{battle.adjective(b, names)} standing with {faction_name(a, names)} has {'risen' if better else 'fallen'} "
                 f"from {old[1]} to {score} in about {battle.count(minutes, 'minute')}. The scale runs from -30 to 30.",
            channels=[a, b], facts=dict(topic=topic, score=score, previousScore=old[1], status=status))
    db.execute("""DELETE FROM relation_scores WHERE run=? AND stamp<? AND EXISTS (
        SELECT 1 FROM relation_scores n WHERE n.run=relation_scores.run AND n.pair=relation_scores.pair
        AND n.stamp>relation_scores.stamp AND n.stamp<?)""", (run, clock - DRIFT_WINDOW, clock - DRIFT_WINDOW))


def stake(item, here, assets, organization=None):
    """Why a story matters to the player, strongest reason first, with a ranking bonus."""
    facts = item.get("facts", {})
    operator = facts.get("playerOrganization", organization) or "Independent operator"
    if "player" in facts.get("byOwner", {}) or facts.get("previous") == "player" or facts.get("victim") == "player":
        return f"{operator} losses", 40
    if "player" in (*(facts.get("factions") or []), *(facts.get("operators") or []), facts.get("attacker")):
        return f"{operator} involved", 12
    if item["tag"] in ("Dispatch", "Briefing", "Diplomacy", "Tension"):
        return None, 0
    sectors = facts.get("sectors")
    sectors = {item.get("location"), *(sectors if isinstance(sectors, list) else [])}
    ships, stations = (sum(assets.get(s, (0, 0))[i] for s in sectors) for i in (0, 1))
    if stations or ships:
        have = battle.listing([battle.count(n, w) for n, w in ((ships, "ship"), (stations, "station")) if n])
        return f"{organization or 'Independent operator'} · {have} present", 10 if stations else 7
    if here in sectors:
        return "Current sector", 4
    if sectors & set(gamedata.near(here)):
        return "One jump away", 2
    return None, 0
