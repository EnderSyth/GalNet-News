"""Aggregate sector engagements independently of the short raw-event retention limit."""
from collections import Counter
import json
import re
import zlib

if __package__:
    from . import angles, battle, gamedata
    from .figures import clock, money, units
    from .voice import _verb, faction_name, prose_name, sentence
else:
    import angles, battle, gamedata
    from figures import clock, money, units
    from voice import _verb, faction_name, prose_name, sentence

QUIET = 300
INTERVAL = 1800
REOPEN = 1800
SHIP_ALERT = 20
PLAYER_ALERT = 5
ESCALATION = 50_000_000
UNKNOWN = "Unknown Sector"


def _start(e):
    return dict(sector=e["sector"], start=e["time"], periodStart=e["time"], last=e["time"],
                topic=f"combat/{e['sector']}/{e['time']}/{e['seq']}", ships=0, stations=0, unpriced=0,
                totals={}, highest=None, site=None, factions=[], targets={}, recent={}, peak=0,
                periodCredits=0, periodAssets=0, periodUnpriced=0, fallen={}, forces={}, underFire={},
                waves=1, pairs=[], playerKills=0)


def _pair(event):
    """Match actual opponents, even if the next shot goes the other way."""
    sides = {event["owner"], event["other"]}
    if len(sides) == 2 and not sides.intersection(("unknown", "ownerless", "")):
        return sorted(sides)


def _participation(state, e, loss):
    pair = _pair(e)
    if pair and pair not in state.setdefault("pairs", []):
        state["pairs"].append(pair)
    if pair and loss and e["asset"] == "ship" and e["other"] == "player":
        state["playerKills"] = state.get("playerKills", 0) + 1


def _add(state, e):
    stamp, value, code = e["time"], e["credits"], e["code"]
    if e["kind"] == "loss" and code:
        lost = state.get("lossCodes")
        if lost is None:
            lost = state["lossCodes"] = {x["code"]: True for s in state.get("forces", {}).values() for x in s["lost"]}
        if code in lost:
            return
        lost[code] = True
    state["last"] = stamp
    _participation(state, e, e["kind"] == "loss")
    if e.get("sectorOwner"):
        state["sectorOwner"] = e["sectorOwner"]
    for faction in (e["owner"], e["other"]):
        if faction != "unknown" and faction not in state["factions"]:
            state["factions"].append(faction)
    # Fights that began before 1.09 have no order of battle. Never describe a partial one.
    if "forces" in state:
        battle.join(state["forces"], e)
    # Keep unique hit targets in this interval, excluding actual losses.
    if "underFire" in state:
        if e["kind"] == "hit":
            state["underFire"][code] = e["owner"]
        else:
            state["underFire"].pop(code, None)
    if e["asset"] == "station" and _pair(e):
        site = state.setdefault("besieged", {}).setdefault(code, dict(name=e["name"], owner=e["owner"], by={}, first=stamp))
        site["last"] = stamp
        site["by"][e["other"]] = site["by"].get(e["other"], 0) + 1
    if e["kind"] == "hit":
        state["targets"][code] = value or state["targets"].get(code, 0)
        recent = {k: t for k, t in state["recent"].items() if stamp - t <= 120}
        recent[code] = stamp
        state["recent"] = recent
        state["peak"] = max(state["peak"], len(recent))
        return

    capital = gamedata.capital(e)
    if capital:
        state["capitals"] = state.get("capitals", 0) + 1
    if e["asset"] == "station" or capital or value >= 20_000_000:
        state["urgent"] = True
    state[e["asset"] + "s"] += 1
    state["unpriced"] += not value
    if capital and (not state.get("capital") or gamedata.rank(e) < gamedata.rank(state["capital"])):
        state["capital"] = e
    if "sameAttacker" not in state:
        state["sameAttacker"] = e["other"] if state["ships"] + state["stations"] == 1 else None
    elif state["sameAttacker"] != e["other"]:
        state["sameAttacker"] = None
    state["periodAssets"] += 1
    state["periodCredits"] += value
    state["periodUnpriced"] += not value
    totals = state["totals"]
    totals[e["owner"]] = totals.get(e["owner"], 0) + value
    # Fights that began before 1.08 have no breakdown. Never publish a partial one.
    if "fallen" in state:
        fallen = state["fallen"].setdefault(e["owner"], {"ships": 0, "stations": 0, "killers": {}})
        fallen[e["asset"] + "s"] += 1
        fallen["killers"][e["other"]] = fallen["killers"].get(e["other"], 0) + 1
    if not state["highest"] or value > state["highest"]["credits"]:
        state["highest"] = e
    if e["asset"] == "station" and not state["site"]:
        state["site"] = e


def _tag(state, threshold):
    if state["sector"] == UNKNOWN:
        # Never pool unrelated unidentified ships to reach an alert threshold.
        enough = state["highest"] and state["highest"]["credits"] >= threshold
    else:
        enough = (sum(state["totals"].values()) >= threshold or state["ships"] >= SHIP_ALERT
                  or state.get("playerKills", 0) >= PLAYER_ALERT)
    if state["stations"] or state.get("capitals") or enough:
        return "Losses"
    if state["peak"] >= 5:
        return "Battle"


def _mark_announced(state):
    state["updated"] = "announcedShips" in state
    state.update(announced=sum(state["totals"].values()), announcedShips=state["ships"],
                 announcedKills=state.get("playerKills", 0), urgent=False)


def _announce(state, stamp, ongoing, candidates):
    # At most one revision of a topic per edition, including a lull and a
    # reopening in the same minute.
    _mark_announced(state)
    candidates[state["topic"]] = (state, stamp, ongoing)


def _roll_period(state, stamp):
    state.update(periodStart=stamp, periodCredits=0, periodAssets=0, periodUnpriced=0,
                 peakExposure=max(state.get("peakExposure", 0), sum(state["targets"].values())),
                 targets={}, underFire={})


def _due(state, clock, candidates, threshold):
    """Finish before accepting a hit after a lull. Use half-open intervals for updates."""
    if not state:
        return None
    if "closedAt" in state:
        return state if clock <= state["closedAt"] + REOPEN else None
    quiet = state["last"] + QUIET
    deadline = state["periodStart"] + INTERVAL
    if quiet <= clock:
        if _tag(state, threshold):
            _announce(state, quiet, False, candidates)
            if state["sector"] != UNKNOWN and state.get("pairs") and clock <= quiet + REOPEN:
                state["closedAt"] = quiet
                return state
        return None
    if deadline <= clock:
        if _tag(state, threshold):
            _announce(state, deadline, True, candidates)
            state = json.loads(json.dumps(state))
        _roll_period(state, deadline)
    return state


def _accept(state, event, candidates, threshold):
    stamp = event["time"]
    state = _due(state, stamp, candidates, threshold)
    if state and "closedAt" in state:
        if _pair(event) in state["pairs"]:
            # Retain the original half-hour boundaries. Do not publish empty
            # editions for deadlines that passed while the sector was quiet.
            del state["closedAt"]
            while stamp >= state["periodStart"] + INTERVAL:
                _roll_period(state, state["periodStart"] + INTERVAL)
            state.update(waves=state.get("waves", 1) + 1, waveStart=stamp,
                         lull=stamp - state["last"], priorShips=state["ships"],
                         priorCredits=sum(state["totals"].values()), pairs=[], urgent=True)
        else:
            state = None
    state = state or _start(event)
    _add(state, event)
    return state


def _alert(state):
    def crossed(total, previous, step):
        return previous < step <= total or total - previous >= step

    return (state.get("urgent") or sum(state["totals"].values()) - state.get("announced", 0) >= ESCALATION
            or crossed(state["ships"], state.get("announcedShips", 0), SHIP_ALERT)
            or crossed(state.get("playerKills", 0), state.get("announcedKills", 0), PLAYER_ALERT))


def resume(db, run, clock):
    """On upgrade, recover recent activity once, without reissuing past editions."""
    states = {}
    cutoff = clock // 60 * 60
    for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND pending=0
            AND kind IN ('hit','loss') AND game_time>=? AND game_time<?
            ORDER BY game_time,id""", (run, cutoff - INTERVAL, cutoff)):
        event = json.loads(raw)
        sector = event["sector"]
        if sector == UNKNOWN and event["kind"] == "hit":
            continue
        if sector not in states or event["time"] - states[sector]["last"] >= QUIET:
            states[sector] = _start(event)
        _add(states[sector], event)
    for sector, state in states.items():
        if state["last"] + QUIET > cutoff:
            db.execute("INSERT INTO engagements VALUES (?,?,?)", (run, sector, json.dumps(state)))


def _hull(e):
    """X4 prefixes generated names with the owner, as in XEN K. Other names may be private."""
    match = re.fullmatch(r"[A-Z]{3} (.+)", e["name"] or "")
    if not match:
        return None
    # A trader's job says more than its hull. A warship's hull needs its type.
    if gamedata.civil(e) and e.get("role"):
        return e["role"].lower()
    kind = gamedata.hull(e)[1]
    return f"{match[1]} {gamedata.word(kind)}" if kind else match[1]


def _label(e):
    return e.get("fullName") or e["name"]


def _ship_name(e, names):
    """Prefer the hull and role to a raw game label such as ARG Patrol Destroyer Syn."""
    if e["asset"] == "ship" and gamedata.hull(e)[1]:
        return f"the {battle.adjective(e['owner'], names)} {gamedata.hull_name(e['name'])} {gamedata.word(gamedata.hull(e)[1])}"
    return _label(e)


_and = battle.listing


def linked(db, run, state):
    """Find other sectors where at least three of the same ships fought in the last hour."""
    codes = {code: f for f, side in state.get("forces", {}).items() for code in side["hulls"]}
    if len(codes) < 3 or state["sector"] == UNKNOWN:
        return []
    found = {}
    for code, raw in db.execute(f"""SELECT subject, after_value FROM events WHERE run=? AND kind IN ('hit','loss')
            AND game_time BETWEEN ? AND ? AND subject IN ({','.join('?' * min(len(codes), 400))})""",
            (run, state["start"] - 3600, state["last"], *list(codes)[:400])):
        e = json.loads(raw)
        if e["sector"] not in (state["sector"], UNKNOWN) and e["owner"] == codes[code]:
            place = found.setdefault((e["sector"], e["owner"]), {"ships": set(), "last": 0})
            place["ships"].add(code)
            place["last"] = max(place["last"], e["time"])
    return sorted((dict(sector=s, faction=f, ships=len(p["ships"]), earlier=p["last"] < state["start"])
                   for (s, f), p in found.items() if len(p["ships"]) >= 3), key=lambda x: -x["ships"])[:3]


def recover_chart(db, sources, item):
    """Recover exact counts from older engagements without editing saved copy."""
    facts = item.get("facts", {})
    if not all(k in facts for k in ("start", "lastContact", "targets", "byOwner")):
        return
    hits, lost = {}, {}
    period = facts.get("periodStart", facts["start"])
    for source, limit in sources:
        end = min(limit, facts["lastContact"])
        if end < facts["start"]:
            continue
        for kind, code, raw in db.execute("""SELECT kind,subject,after_value FROM events
                WHERE run=? AND kind IN ('hit','loss') AND json_extract(after_value,'$.sector')=?
                AND game_time BETWEEN ? AND ? ORDER BY game_time,id""",
                (source, item["location"], facts["start"], end)):
            e = json.loads(raw)
            if kind == "hit":
                if e["time"] >= period:
                    hits[code] = e["owner"]
            else:
                lost[code] = e
    # A missing history slice must never turn a partial breakdown into a full one.
    totals, counts = Counter(), {}
    for e in lost.values():
        totals[e["owner"]] += e["credits"]
        counts.setdefault(e["owner"], {"ships": 0, "stations": 0})[e["asset"] + "s"] += 1
    if dict(totals) != facts["byOwner"] or any(
            sum(row[k] for row in counts.values()) != facts.get(k, 0) for k in ("ships", "stations")):
        return
    facts.setdefault("lossesByOwner", counts)
    if len(hits) == facts["targets"]:
        facts["underFireByOwner"] = dict(Counter(owner for code, owner in hits.items() if code not in lost))


def _asset(e):
    return dict(code=e["code"], owner=e["owner"], model=gamedata.hull_name(e["name"]) if e["asset"] == "ship" else e["name"],
                attacker=e["other"] if _pair(e) else None, credits=e["credits"], time=e["time"], asset=e["asset"])


def _story(state, stamp, ongoing, tag, names, flash=False, links=(), previous=None):
    sector = state["sector"]
    unknown = sector == UNKNOWN
    place = "unidentified space" if unknown else sector
    totals = Counter(state["totals"])
    credits = sum(totals.values())
    targets = len(state["targets"])
    exposed = max(state.get("peakExposure", 0), sum(state["targets"].values()))
    ships, stations = state["ships"], state["stations"]
    parties = state["factions"]
    first_period = state["periodStart"] == state["start"]
    facts = dict(topic=state["topic"], start=state["start"], lastContact=state["last"],
                 periodStart=state["periodStart"], periodEnd=stamp, ongoing=ongoing,
                 periodCredits=state["periodCredits"], periodAssets=state["periodAssets"],
                 credits=credits if tag == "Losses" else exposed, destroyedCredits=credits,
                 targetCredits=exposed, ships=ships, stations=stations, unpriced=state["unpriced"],
                 byOwner=dict(totals), targets=targets, peakTargets=state["peak"], factions=parties,
                 capitals=state.get("capitals", 0), sectorOwner=state.get("sectorOwner"), flash=flash,
                 waves=state.get("waves", 1), playerKills=state.get("playerKills", 0))
    if "player" in parties:
        facts["playerOrganization"] = names.get("player")
    def owner(faction):
        return faction_name(faction, names)

    # Restored fights keep their totals, so compare the two before trusting the order of battle.
    forces = state.get("forces") or {}
    complete = sum(len(s["lost"]) for s in forces.values()) == ships + stations
    if complete and not unknown:
        # Resumed fights can still have a pre-upgrade count that included L freighters.
        facts["capitals"] = sum(gamedata.capital_hull(e["asset"], e["size"], e.get("civil"))
                                for s in forces.values() for e in s["lost"])
        facts["killsByFaction"] = dict(Counter(e["other"] for s in forces.values() for e in s["lost"]
                                               if e["asset"] == "ship" and _pair(e)))
    outcome = battle.shape(forces) if complete and not unknown else None
    if outcome:
        facts["outcome"] = {k: outcome[k] for k in ("kind", "winner", "loser", "seconds")}
        facts["forces"] = {f: {"seen": len(s["hulls"]), "lost": sum(e["asset"] == "ship" for e in s["lost"])}
                           for f, s in forces.items() if s["hulls"]}
    if links:
        facts["linked"] = [dict(x) for x in links]
        facts["sectors"] = [sector, *dict.fromkeys(x["sector"] for x in links)]

    if "underFire" in state:
        facts["underFireByOwner"] = dict(Counter(state["underFire"].values()))
    fallen = state.get("fallen")
    if fallen:
        facts["lossesByOwner"] = {f: {k: n[k] for k in ("ships", "stations")} for f, n in fallen.items()}
    if tag == "Losses":
        highest = state["highest"]
        lead = state["site"] or state.get("capital") or highest
        facts["selectedAsset"] = _asset(lead)
        if highest["credits"]:
            facts["costliestAsset"] = _asset(highest)
        if ships + stations == 1:
            facts["headlineAsset"] = facts["selectedAsset"]
            facts["headlineLossIds"] = [highest["code"]]
        killer = lead["other"]
        confirmed = killer not in ("unknown", "ownerless", lead["owner"])
        facts.update(highestValue=highest["credits"], code=highest["code"], victim=lead["owner"],
                     attacker=killer if confirmed else None, assetName=lead["name"],
                     shipClass=lead.get("shipClass"), leadCode=lead["code"])
    if facts["waves"] > 1:
        facts.update(waveStart=state["waveStart"], lull=state["lull"], waveShips=ships - state["priorShips"],
                     waveCredits=credits - state["priorCredits"])

    details = []
    if tag == "Losses" and complete and not unknown and ships + stations > 1:
        estimate = ""
        if credits and stamp - state["start"] >= INTERVAL:
            period = f"{clock(state['start'])}–{clock(stamp)}"
            estimate = f"Estimated losses ({period}) total {'at least ' if state['unpriced'] else ''}{money(credits)}."
        elif credits:
            estimate = f"Total losses are estimated {'to be at least ' if state['unpriced'] else 'at '}{money(credits)}."
        fight = angles.Fight(sector, state["start"], stamp, state["last"], ongoing,
                             [e for s in forces.values() for e in s["lost"]], outcome, names, state.get("waveStart"))
        told = fight.write(estimate, previous, details)
        if steps := fight.timeline():
            facts["timeline"] = steps
        group = told.get("group") or told["told"] or fight.lost
        facts["headlineLossIds"] = list(dict.fromkeys(e["code"] for e in group if e["code"]))
        if len(told["told"]) == 1:
            facts["headlineAsset"] = _asset(told["told"][0])
        if told.get("groupValue"):
            facts["headlineValue"] = told["groupValue"]
        title, body = told["title"], told["body"]
        facts.update(angle=told["angle"], headlineAt=told["at"], leadAsOf=fight.as_of)
    elif tag == "Losses":
        title, body = _single(state, facts, place, names) if ships + stations == 1 else _tally(state, facts, place, names)
        facts["headlineAt"] = state["last"] if ships + stations > 1 else highest["time"]
    else:
        title, body, facts["angle"] = angles.clash(sector, state, ongoing, stamp, credits, names, details)
        facts["headlineAt"] = state["last"]
    if tag == "Losses":
        # Keep legacy filters usable, without advertising another hull's identity.
        selected = facts.get("headlineAsset")
        if selected:
            facts.update(leadCode=selected["code"], victim=selected["owner"], attacker=selected["attacker"])
            if selected["code"] != lead["code"]:
                facts.pop("shipClass", None)
                facts["assetName"] = selected["model"]
        else:
            for key in ("leadCode", "shipClass", "assetName"):
                facts.pop(key, None)
    if flash:
        facts["label"] = "Developing" if facts["waves"] > 1 or state.get("updated") else "Breaking"
    return dict(tag=tag, location=sector, channels=[f for f in parties if f in names],
                time=stamp, title=title, body=body, facts=facts, notes=details + _notes(state, facts, forces if complete else {}, links, names))


def _single(state, facts, place, names):
    """One loss. The asset, its owner and its attacker are the whole story."""
    e, killer = state["highest"], facts["attacker"]
    asset = "station" if e["asset"] == "station" else "ship"
    adjective = battle.adjective(e["owner"], names)
    plain = "capital ship" if gamedata.capital(e) else "ship"
    noun = f"{adjective} {angles.station(e) if asset == 'station' else _hull(e) or plain}"
    known = place != "unidentified space"
    # A hull the game files don't name may carry its owner's own name for it.
    own = f", {_label(e)}" if asset == "ship" and not _hull(e) and e["name"] and not e["name"].lower().startswith("unknown ") else ""
    if killer and known:
        verb = _verb(killer, "destroys", "destroy")
        title = f"{faction_name(killer, names)} {verb} {noun} in {place}"
        lines = [f"{sentence(prose_name(killer, names))} destroyed {battle.article(noun)} {noun}{own} ({e['code']}) in {place}."]
    else:
        title = (f"Fleet roundup · 1 {asset} lost in {place}" if not known else
                 f"{faction_name(e['owner'], names)} {_verb(e['owner'], 'loses', 'lose')} 1 {asset} in {place}")
        lines = [f"{sentence(battle.article(noun))} {noun}{own} ({e['code']}) was destroyed in {place}."]
    if e["credits"]:
        lines.append(f"It was worth an estimated {money(e['credits'])}.")
        if e.get("cargoCredits"):
            lines.append(f"It was carrying about {units(e['cargoAmount'])} units of {e['cargo']}, worth {money(e['cargoCredits'])}.")
    if (e.get("crew") or 0) >= 20:
        lines.append(f"The last report put {e['crew']:,} people aboard.")
    return title, " ".join(lines)


def _tally(state, facts, place, names):
    """Without a complete order of battle, or a known sector, only the totals are safe."""
    ships, stations, totals = state["ships"], state["stations"], state["totals"]
    toll = _and([battle.count(n, w) for n, w in ((ships, "ship"), (stations, "station")) if n])
    plain = " and ".join(f"{n} {w}{'' if n == 1 else 's'}" for n, w in ((ships, "ship"), (stations, "station")) if n)
    owner = next(iter(totals)) if len(totals) == 1 else None
    if place == "unidentified space":
        title = f"Fleet roundup · {plain} lost in {place}"
    elif owner:
        title = f"{faction_name(owner, names)} {_verb(owner, 'loses', 'lose')} {plain} in {place}"
    else:
        title = f"{plain} lost in {place}"
    lines = [f"{sentence(prose_name(owner, names))} lost {toll} in {place}." if owner else f"Fighting in {place} claimed {toll}."]
    if facts["credits"]:
        lines.append(f"Total losses are estimated {'to be at least ' if state['unpriced'] else 'at '}{money(facts['credits'])}.")
        rest = [f for f, v in Counter(totals).most_common(1) if len(totals) > 1 and v]
        if rest:
            lines.append(f"{sentence(prose_name(rest[0], names))} accounted for {money(totals[rest[0]])} of that total.")
    if place == "unidentified space":
        lines.append("These losses may span several unidentified sectors.")
    return title, " ".join(lines)


def _notes(state, facts, forces, links, names):
    """Supporting figures for the expandable section. None of these may carry the story."""
    notes, lost = [], [e for s in forces.values() for e in s["lost"]]
    if facts["waves"] > 1:
        extra = facts["waveShips"]
        notes.append(f"Fighting resumed after a lull of {battle.elapsed(facts['lull'])}." + (
            f" The latest wave claimed {battle.count(extra, 'ship')}." if extra and state["priorShips"] else ""))
    if facts["ongoing"] and facts["periodStart"] != facts["start"] and facts["periodCredits"]:
        amount = "to be at least " if state["periodUnpriced"] else "at "
        notes.append(f"Losses since the last half-hour mark are estimated {amount}{money(facts['periodCredits'])}.")
    highest = state["highest"]
    if highest and highest["credits"] and facts["ships"] + facts["stations"] > 1:
        label = _ship_name(highest, names)
        if label and not label.lower().startswith("unknown "):
            notes.append(f"The costliest loss was {label} ({highest['code']}), worth {money(highest['credits'])}.")
    for f, side in forces.items():
        crew = sum(e["crew"] or 0 for e in side["lost"] if e["asset"] == "ship")
        if crew >= 20:
            notes.append(f"About {crew:,} people were aboard the lost {battle.adjective(f, names)} ships at last report. Their fate is unknown.")
    fleet = next((e["fleet"] for e in lost if e.get("fleet")), None)
    if fleet:
        notes.append(f"One of the fleets was listed as {fleet}.")
    for link in links:
        notes.append(f"At least {link['ships']} of the same {battle.adjective(link['faction'], names)} ships "
                     f"{'had already' if link['earlier'] else 'also'} fought in {link['sector']}.")
    if facts["targetCredits"] and facts["ships"] + facts["stations"] == 0:
        notes.append(f"Everything hit was worth an estimated {money(facts['targetCredits'])}. That is not a measure of damage.")
    if facts["stations"]:
        notes.append("Station estimates use the highest value recorded during the attack.")
    if state["unpriced"]:
        notes.append(f"No valuation was available for {state['unpriced']} of the destroyed assets.")
    return notes


LABELS = re.compile(r"^(?:Breaking|Developing|30-minute update) · ")


def headline(item, clock):
    """Breaking belongs to the event in the headline, not to the last revision of the report.
    The label depends on the clock, so add it when a page is served and never store it."""
    facts = item.get("facts") or {}
    if facts.get("label") and 0 <= clock - facts["headlineAt"] <= angles.FRESH:
        return f"{facts['label']} · {item['title']}"
    return item["title"]


def save_fights(db, run, stamp, fingerprint):
    """Freeze the last complete minute plus the exact pre-save portion of the open one."""
    boundary = stamp // 60 * 60
    row = db.execute("SELECT states FROM fight_frames WHERE run=? AND boundary=?", (run, boundary)).fetchone()
    states = json.loads(zlib.decompress(row[0])) if row else {}
    tail = [json.loads(r[0]) for r in db.execute("""
        SELECT after_value FROM events WHERE run=? AND kind IN ('hit','loss')
        AND game_time BETWEEN ? AND ? ORDER BY game_time,id""", (run, boundary, stamp))]
    if states or tail:
        payload = zlib.compress(json.dumps([states, tail]).encode())
        db.execute("INSERT OR IGNORE INTO saved_combat VALUES(?,?)", (fingerprint, payload))


def restore_fights(db, run, fingerprint, stamp):
    """Continue the fights of a loaded save. Returns whether there was anything to continue."""
    row = db.execute("""SELECT c.payload FROM saved_combat c JOIN save_editions s USING(fingerprint)
                         WHERE fingerprint=? AND game_time=?""", (fingerprint, stamp)).fetchone()
    if not row or db.execute("SELECT 1 FROM fight_restore WHERE run=?", (run,)).fetchone():
        return False
    states, tail = json.loads(zlib.decompress(row[0]))
    db.execute("INSERT INTO fight_restore VALUES(?)", (run,))
    # Save identification happens off-thread. Reapply any first seconds already consumed.
    db.execute("DELETE FROM engagements WHERE run=?", (run,))
    db.execute("DELETE FROM recent_fights WHERE run=?", (run,))
    db.execute("UPDATE events SET pending=2 WHERE run=? AND kind IN ('hit','loss')", (run,))
    db.executemany("INSERT INTO engagements VALUES(?,?,?)",
                   ((run, sector, json.dumps(state)) for sector, state in states.items() if "closedAt" not in state))
    db.executemany("INSERT INTO recent_fights VALUES(?,?,?)",
                   ((run, sector, json.dumps(state)) for sector, state in states.items() if "closedAt" in state))
    db.execute("INSERT OR REPLACE INTO fight_frames VALUES(?,?,?)",
               (run, stamp // 60 * 60, zlib.compress(json.dumps(states).encode())))
    for e in tail:
        db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,after_value,pending)
                      SELECT ?,recorded,?,?,?,?,2 FROM save_editions WHERE fingerprint=?""",
                   (run, e["time"], e["kind"], e["code"], json.dumps(e), fingerprint))
    return True


def revalue_fights(db, run):
    """Bring fights that can still grow in line with the loss ledger after its values were corrected."""
    def gained(e):
        row = db.execute("SELECT credits FROM war_log WHERE run=? AND code=? AND time=?", (run, e["code"], e["time"])).fetchone()
        return max(0, row[0] - e["credits"]) if row else 0

    # Losses that are still waiting to join their fight.
    for key, raw in db.execute("SELECT id, after_value FROM events WHERE run=? AND kind='loss' AND pending=2", (run,)).fetchall():
        e = json.loads(raw)
        if gain := gained(e):
            db.execute("UPDATE events SET after_value=? WHERE id=?", (json.dumps(dict(e, credits=e["credits"] + gain)), key))
    for table in ("engagements", "recent_fights"):
        for sector, raw in db.execute(f"SELECT sector, state FROM {table} WHERE run=?", (run,)).fetchall():
            state, changed = json.loads(raw), False
            for e in [e for side in state.get("forces", {}).values() for e in side["lost"]]:
                gain = gained(e)
                if not gain:
                    continue
                current, unpriced, changed = e["time"] >= state["periodStart"], not e["credits"], True
                e["credits"] += gain
                state["totals"][e["owner"]] = state["totals"].get(e["owner"], 0) + gain
                state["unpriced"] -= unpriced
                if current:
                    state["periodCredits"] += gain
                    state["periodUnpriced"] -= unpriced
                if "waveStart" in state and e["time"] < state["waveStart"]:
                    state["priorCredits"] += gain
                if "announced" in state:
                    state["announced"] += gain  # A corrected value is not an escalation.
                for key in ("highest", "site", "capital"):
                    if state.get(key) and state[key]["code"] == e["code"]:
                        state[key]["credits"] = e["credits"]
                if e["credits"] > state["highest"]["credits"]:
                    state["highest"] = dict(e, shipClass=f"ship_{e['size']}") if e["size"] else e
            if changed:
                db.execute(f"UPDATE {table} SET state=? WHERE run=? AND sector=?", (json.dumps(state), run, sector))


def _report(db, run, state, stamp, ongoing, tag, names):
    """The story of one fight, and the row to update if this run already has one."""
    # An inherited article can supply the lead, but only a local row is writable.
    prior = db.execute("""SELECT CASE WHEN a.run=e.run THEN a.id END, json_extract(a.original,'$.facts')
                          FROM edition_articles e JOIN articles a ON a.id=e.id
                          WHERE e.run=? AND json_extract(a.original,'$.facts.topic')=?
                          ORDER BY a.run=e.run DESC, a.id DESC LIMIT 1""", (run, state["topic"])).fetchone()
    previous = state.get("publishedLead")
    if not previous and prior:
        saved = json.loads(prior[1])
        if saved.get("periodEnd", 0) <= stamp:
            previous = saved
    flash = ongoing and stamp < state["periodStart"] + INTERVAL
    return prior[0] if prior else None, _story(state, stamp, ongoing, tag, names, flash, linked(db, run, state), previous)


def _published(state, facts):
    # The original article can evolve past the save cutoff before X4 reloads.
    # Freeze only the decision inputs, including for a rolled-over period.
    state["publishedLead"] = {key: facts[key] for key in (
        "ships", "stations", "angle", "headlineAt", "lastContact", "leadAsOf", "periodEnd") if key in facts}


def unreported(db, run, threshold, names):
    """Write the reports of restored fights that were news but have none. Older saves kept only the number of a
    report, so it was lost when the fight went on after the save. The fight itself was saved in full."""
    row = db.execute("SELECT boundary FROM fight_frames WHERE run=?", (run,)).fetchone()
    stories = []
    for table in ("engagements", "recent_fights") if row else ():
        for sector, raw in db.execute(f"SELECT sector, state FROM {table} WHERE run=?", (run,)).fetchall():
            state = json.loads(raw)
            tag = _tag(state, threshold)
            if "announced" not in state or not tag or db.execute("""SELECT 1 FROM edition_articles WHERE run=?
                    AND json_extract(original,'$.facts.topic')=?""", (run, state["topic"])).fetchone():
                continue
            ongoing = "closedAt" not in state
            _mark_announced(state)
            _, article = _report(db, run, state, row[0] if ongoing else state["closedAt"], ongoing, tag, names)
            _published(state, article["facts"])
            db.execute(f"UPDATE {table} SET state=? WHERE run=? AND sector=?", (json.dumps(state), run, sector))
            stories.append(article)
    return stories


def _recover_wave(db, run, active, threshold):
    """Join an unpublished pre-upgrade wave only if both halves can be verified."""
    row = db.execute("""SELECT id,original FROM articles WHERE run=?
            AND json_extract(original,'$.location')=?
            AND json_extract(original,'$.tag') IN ('Losses','Battle')
            ORDER BY json_extract(original,'$.time') DESC,id DESC LIMIT 1""",
            (run, active["sector"])).fetchone()
    if not row:
        return
    prior = json.loads(row[1]).get("facts", {})
    if not {"topic", "start", "ships", "stations", "unpriced", "destroyedCredits", "byOwner"} <= prior.keys():
        return
    gap = active["start"] - prior.get("lastContact", active["start"])
    if prior.get("ongoing", True) or not QUIET <= gap <= QUIET + REOPEN:
        return
    state = None
    for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND pending=0
            AND kind IN ('hit','loss') AND json_extract(after_value,'$.sector')=?
            AND game_time BETWEEN ? AND ? ORDER BY game_time,id""",
            (run, active["sector"], prior["start"], active["last"])):
        state = _accept(state, json.loads(raw), {}, threshold)
    if not state or state["topic"] != prior["topic"] or state.get("waveStart") != active["start"]:
        return
    if (state["last"] != active["last"] or state["lull"] != gap
            or state["priorShips"] != prior["ships"]
            or state["priorCredits"] != prior["destroyedCredits"]
            or any(state[k] != prior[k] + active[k] for k in ("ships", "stations", "unpriced"))
            or Counter(state["totals"]) != Counter(prior["byOwner"]) + Counter(active["totals"])):
        return
    return row[0], state


def upgrade_fights(db, run, clock, threshold, names):
    """Resume old active fights once, keeping the original totals if history is incomplete."""
    end = clock // 60 * 60
    rows = db.execute("""SELECT sector,state FROM engagements WHERE run=?
                         AND json_extract(state,'$.waves') IS NULL""", (run,)).fetchall()
    for sector, raw in rows:
        state = json.loads(raw)
        recovered = _recover_wave(db, run, state, threshold) if sector != UNKNOWN else None
        if recovered:
            key, state = recovered
            _mark_announced(state)
            yield key, _story(state, end, True, _tag(state, threshold), names, True, linked(db, run, state))
        else:
            state.update(waves=1, pairs=[], playerKills=0)
            for side in state.get("forces", {}).values():
                for e in side["lost"]:
                    _participation(state, e, True)
        db.execute("UPDATE engagements SET state=? WHERE run=? AND sector=?", (json.dumps(state), run, sector))
    if rows:
        # A save can arrive before the first new edition.
        states = {s: json.loads(raw) for s, raw in db.execute("""SELECT sector,state FROM engagements WHERE run=?
                  UNION ALL SELECT sector,state FROM recent_fights WHERE run=?""", (run, run))}
        db.execute("INSERT OR REPLACE INTO fight_frames VALUES(?,?,?)",
                   (run, end, zlib.compress(json.dumps(states).encode(), 1)))


def advance(db, run, end, threshold, names):
    """One evolving article per qualifying engagement. Selection belongs to the front page."""
    states = {sector: json.loads(raw) for sector, raw in db.execute("SELECT sector, state FROM engagements WHERE run=?", (run,))}
    recent = dict(db.execute("SELECT sector, state FROM recent_fights WHERE run=?", (run,)))
    states.update((sector, json.loads(raw)) for sector, raw in recent.items())
    candidates = {}
    for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND pending=2
                              AND kind IN ('hit','loss') AND game_time<? ORDER BY game_time,id""", (run, end)):
        event = json.loads(raw)
        sector = event["sector"]
        if sector == UNKNOWN and event["kind"] == "hit":
            continue
        states[sector] = _accept(states.get(sector), event, candidates, threshold)
    current = {}
    for sector, state in states.items():
        active = _due(state, end, candidates, threshold)
        if active:
            current[sector] = active
        if active and "closedAt" not in active and sector != UNKNOWN and _alert(active):
            _announce(active, end, True, candidates)

    stories = []
    for state, stamp, ongoing in candidates.values():
        tag = _tag(state, threshold)
        if not tag:
            continue
        key, article = _report(db, run, state, stamp, ongoing, tag, names)
        stories.append((key, article))
        active = current.get(state["sector"])
        if active and active["topic"] == state["topic"]:
            _published(active, article["facts"])

    for sector in states:
        active = current.get(sector)
        if active and "closedAt" in active:
            if sector not in recent or active["topic"] in candidates:
                db.execute("INSERT OR REPLACE INTO recent_fights VALUES (?,?,?)", (run, sector, json.dumps(active)))
                db.execute("DELETE FROM engagements WHERE run=? AND sector=?", (run, sector))
            continue
        if sector in recent:
            db.execute("DELETE FROM recent_fights WHERE run=? AND sector=?", (run, sector))
        if active:
            db.execute("INSERT OR REPLACE INTO engagements VALUES (?,?,?)", (run, sector, json.dumps(active)))
        else:
            db.execute("DELETE FROM engagements WHERE run=? AND sector=?", (run, sector))

    # Save file discovery can finish after the next minute. Never include post-save losses.
    db.execute("INSERT OR REPLACE INTO fight_frames VALUES(?,?,?)",
               (run, end, zlib.compress(json.dumps(current).encode(), 1)))
    db.execute("DELETE FROM fight_frames WHERE run=? AND boundary<?", (run, end - 300))
    yield from stories
