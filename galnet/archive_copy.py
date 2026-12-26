"""Recompose older procedural copy for display without revising saved articles.

Use the current save's lineage, capped at each report's time. When the original
observations have expired or the totals disagree, keep the published version.
"""
import json
import re

if __package__:
    from . import activity, campaign, collection, combat, contest, economy, intel, invasions, war
    from .figures import money
else:
    import activity, campaign, collection, combat, contest, economy, intel, invasions, war
    from figures import money

VERSION = 4
# Since version 4 a loss counts at its highest value during the attack. The rest of version 3 is current.
VALUES = ("credits", "destroyedCredits", "waveCredits", "byOwner", "unpriced", "highestValue", "code",
          "selectedAsset", "costliestAsset", "sides", "breakdown", "public", "shipLosses")


def _matches(saved, fresh, keys):
    return all(k in saved and saved[k] == fresh.get(k) for k in keys)


def _counts(value):
    """A record of losses without its estimates."""
    if isinstance(value, dict):
        return {k: _counts(v) for k, v in value.items() if k not in ("credits", "unpriced")}
    return value


def _combat(db, run, item, names, threshold):
    f = item["facts"]
    if not all(k in f for k in ("start", "lastContact", "ongoing", "byOwner", "topic")):
        return
    events = []
    for source, limit in collection.sources(db, run, min(f["lastContact"], item["time"])):
        if limit >= f["start"]:
            events.extend(json.loads(raw) for raw, in db.execute("""
                SELECT after_value FROM events WHERE run=? AND kind IN ('hit','loss')
                AND json_extract(after_value,'$.sector')=? AND game_time BETWEEN ? AND ? ORDER BY game_time,id""",
                (source, item["location"], f["start"], limit)))
    if not events:
        return
    events.sort(key=lambda e: e["time"])

    def replay(events):
        state = None
        for event in events:
            state = combat._accept(state, event, {}, threshold)
        return state

    def tell(state):
        return combat._story(state, item["time"], f["ongoing"], item["tag"], names,
                             f.get("flash", False), f.get("linked", ()), f)

    state = replay(events)
    if (state["topic"] != f["topic"] or state["last"] != f["lastContact"]
            or state["totals"] != f["byOwner"] or state["ships"] != f.get("ships")
            or state["stations"] != f.get("stations") or state["peak"] != f.get("peakTargets")):
        return
    story = tell(state)
    if not _matches(f, story["facts"], ("credits", "destroyedCredits")):
        return
    # The observations account for the published report. Tell it again with the corrected values.
    values = {(code, time): credits for code, time, credits in db.execute(
        "SELECT code, time, credits FROM war_log WHERE run=? AND sector=? AND time BETWEEN ? AND ?",
        (run, item["location"], f["start"], f["lastContact"]))}
    valued = [dict(e, credits=max(e["credits"], values.get((e["code"], e["time"]), 0))) if e["kind"] == "loss" else e
              for e in events]
    return story if valued == events else tell(replay(valued))


def _ledger(db, run, item, names):
    f, end = item["facts"], item["time"]
    if "start" not in f or "topic" not in f:
        return
    if item["tag"] == "Trade":
        rows = [row for row in db.execute("""SELECT time, owner, other, credits, label, cargo, code
                  FROM war_log WHERE run=? AND sector=? AND civil=1 AND time BETWEEN ? AND ? ORDER BY time""",
                  (run, item["location"], f["start"], end)) if war._trade_loss(row[1], row[2])]
        if not rows or rows[-1][0] != end:
            return
        story = war._trade_story(rows, item["location"], f["topic"], names)
        keys = ("ships", "attackers", "lossesByOwner")
    else:
        pair = sorted(f.get("sides", {}))
        if len(pair) != 2:
            return
        rows = db.execute(f"""SELECT {war.FIELDS} FROM war_log WHERE run=? AND time BETWEEN ? AND ?
                             AND ((owner=? AND other=?) OR (owner=? AND other=?)) ORDER BY time, code""",
                          (run, f["start"], end, *pair, *reversed(pair))).fetchall()
        if not rows:
            return
        story = war._dispatch(rows, pair, names, f["topic"], end, war._crews(db, run, end))
        keys = ("sides", "lastContact", "breakdown")
    # Corrected values can only be higher.
    if _matches(_counts(f), _counts(story["facts"]), keys) and story["facts"]["credits"] >= f.get("credits", 0):
        return story


def _shortage(item, names):
    f = dict(item["facts"])
    if (not f.get("stationName") or f.get("recovered") or not f.get("sectors")
            or not all(k in f for k in ("ware", "trend", "stations", "credits", "target", "current",
                                        "incoming", "uncovered", "operators", "region"))
            or f.get("previousCredits") and "previousTime" not in f):
        return
    # Legacy records kept the localized ware label only in the headline.
    label = f.get("wareName")
    if not label:
        match = re.match(r"(?:\d+ stations short of (.+?) in |(.+?) shortage )", item["title"])
        if not match:
            return
        label = match[1] or match[2]
    title, body, notes = economy._describe(f, label, item["location"], "", item["time"], names)
    return dict(title=title, body=body, notes=notes, facts=f)


def _intel(db, run, item, names):
    f = item["facts"]
    if (not f.get("steps") or not f.get("attacker") or "first" not in f
            or f.get("phase") not in (invasions.ATTACKING, invasions.RETREATING)):
        return
    faction, sector, end = f["attacker"], item["location"], item["time"]
    beats = invasions.chronicle(db, run, end).get((faction, sector), [])
    if not beats or beats[-1]["time"] != end or beats[-1]["phase"] != f["phase"]:
        return
    prior = beats[-2]["phase"] if len(beats) > 1 else None
    story = intel._story(faction, sector, f["phase"], prior, f.get("expedition", False), f["first"], end,
                         f.get("victim"), names, f.get("reason"), f["steps"])
    invasions.repeated(story, beats, end, names)
    if f.get("attempt", 0) > story["facts"].get("attempt", 0):
        return
    if "defenders" in f:
        story["facts"].update(f)
        invasions.after_action(story, names)
    return story


def _campaign(db, run, item, names):
    """Older campaigns may retain several readings of one defence assignment.
    Rebuild only if every beat is accounted for, including separate station kills.
    """
    f, sector = item["facts"], item["location"]
    if ("assaults" in f or len(f.get("tenure", [])) != 1 or not f.get("defences")
            or not {"start", "last", "parties", "credits", "events"} <= f.keys()
            or any(not {"timed", "first", "f", "mark", "code", "against", "ships"} <= d.keys()
                   for d in f["defences"])):
        return
    start, end, owner = f["start"], item["time"], f.get("sectorOwner")
    if f["last"] != end or f["tenure"][0][0] != owner:
        return
    parties = set(f["parties"])
    timeline = invasions.chronicle(db, run, end)
    beats, preparing = [], []
    for (who, where), steps in timeline.items():
        if where != sector or who not in parties or not steps:
            continue
        if steps[-1]["phase"] == invasions.PREPARING and who != owner:
            preparing.append((who, steps[-1]["time"]))
        for step in steps:
            kind = {invasions.ATTACKING: "launch", invasions.RETREATING: "retreat"}.get(step["phase"])
            if kind and start <= step["time"] <= end:
                beats.append(contest._beat(step["time"], kind, who, first=step["time"], reason=step.get("reason")))
    rows = campaign.ledger(db, run, sector, start, end)
    losses = contest._losses(rows, parties, start)
    if losses["credits"] < f["credits"]:
        return
    beats += [contest._beat(r[0], "lost", r[1], r[2]) for r in rows
              if r[3] == "station" and r[1] in parties and r[2] in parties]
    orders = [d for d in f["defences"] if d["timed"] and start <= d["first"] <= end]
    if len(beats) + len(orders) != f["events"] or not any(b["kind"] == "launch" for b in beats):
        return
    unique = {}
    for d in sorted(orders, key=lambda d: d["first"]):
        unique.setdefault((d["f"], d["mark"]), d)
    for d in unique.values():
        beats.append(contest._beat(d["first"], "order" if d["code"] else "guard", d["f"],
                                   against=d["against"], code=d["code"], ships=d["ships"]))
    beats.sort(key=lambda b: b["t"])
    notes = []
    title, body = contest._write(sector, beats, owner, names, losses, preparing=preparing,
                                 timeline=timeline, notes=notes)
    readings = invasions._local_surveys(db, run, start - 300, end)
    assaults = campaign.surveys(beats, readings.get(sector, ()), end, parties, losses)
    return dict(title=title, body=body, notes=notes, facts=dict(f, credits=losses["credits"],
                assaults=assaults, timeline=contest._timeline(sector, beats, owner, names, end, assaults),
                **campaign.figures(losses)))


def _sector(db, run, item):
    """Recover ship tables within each version's own bounds. Never borrow private figures for public copy."""
    f, sector = item["facts"], item["location"]
    if not {"start", "last", "parties", "credits"} <= f.keys():
        return
    rows = campaign.ledger(db, run, sector, f["start"], min(item["time"], f["last"]))

    def corrected(copy, facts):
        losses = campaign.losses(rows, set(facts["parties"]), facts["start"], copy["time"])
        total = losses["credits"]
        if (not facts["credits"] or total < facts["credits"]
                or "shipLosses" in facts and _counts(facts["shipLosses"]) != _counts(losses["sides"])):
            return {}
        patch = campaign.figures(losses)
        if total > facts["credits"]:
            patch["body"] = re.sub(rf"(?<![\d.,]){re.escape(money(facts['credits']))}", money(total), copy["body"])
            patch["credits"] = total
        return patch

    own, public = corrected(item, f), f.get("public")
    if public and {"start", "time", "parties", "credits"} <= public.keys():
        public = dict(public, **corrected(public, public))
    if own or public != f.get("public"):
        return dict(title=item["title"], body=own.pop("body", item["body"]), facts=dict(f, public=public, **own))


def refresh(db, run, item, names, threshold):
    """Return a presentation patch. IDs, source timestamps and topics never change."""
    tag, f = item["tag"], item.get("facts") or {}
    if (not f or item.get("sourceKey") or item.get("copyVersion") == VERSION and tag != "Contest"
            or item.get("copyVersion") == 3 and tag not in ("Losses", "Battle", "Trade", "War", "Contest")):
        return {}
    if tag in ("Losses", "Battle"):
        story = _combat(db, run, item, names, threshold)
    elif tag in ("Trade", "War"):
        story = _ledger(db, run, item, names)
    elif tag == "Shortage":
        story = _shortage(item, names)
    elif tag == "Intel":
        story = _intel(db, run, item, names)
    elif tag == "Contest":
        story = _campaign(db, run, item, names) or _sector(db, run, item)
    elif tag == "Construction" and f.get("asset") == "station" and not f.get("openings") and f.get("code"):
        for source, limit in collection.sources(db, run, item["time"]):
            if limit < item["time"]:
                continue
            row = db.execute("""SELECT after_value FROM events WHERE run=? AND kind='built'
                                AND subject=? AND game_time=?""", (source, f["code"], item["time"])).fetchone()
            if row:
                event = json.loads(row[0])
                if event["sector"] == item["location"] and event["owner"] == f.get("owner"):
                    story = activity.openings([event], names)
                    return dict(title=story["title"], body=story["body"], notes=story["notes"], facts=f)
        return {}
    else:
        return {}
    if not story:
        return {}
    # Keep recorded periods, links and measurements. Replace the headline
    # metadata as a unit so a new group lead cannot inherit a single ship's ID.
    facts = {**story["facts"], **f}
    if tag in ("Battle", "Losses"):
        facts["capitals"] = story["facts"]["capitals"]
        if "timeline" in story["facts"]:
            facts["timeline"] = story["facts"]["timeline"]
    if tag == "Contest" and "assaults" in story["facts"]:
        facts["timeline"] = story["facts"]["timeline"]
    if tag in ("Losses", "Battle", "Trade", "War", "Contest"):
        facts.update((k, story["facts"][k]) for k in VALUES if k in story["facts"])
        if f.get("periodStart") == story["facts"].get("periodStart") and "periodCredits" in f:
            facts["periodCredits"] = story["facts"]["periodCredits"]
    for key in ("angle", "headlineAt", "leadAsOf", "headlineAsset", "headlineLossIds", "headlineValue",
                "leadCode", "assetName", "shipClass", "victim", "attacker"):
        if key in story["facts"]:
            facts[key] = story["facts"][key]
        elif tag in ("Losses", "Battle", "War"):
            facts.pop(key, None)
    patch = dict(title=story["title"], body=story["body"], facts=facts)
    # The notes of a trade warning also cover nearby shortages, which the ledger does not know.
    if "notes" in story and not (tag == "Trade" and item.get("copyVersion") == 3):
        patch["notes"] = story["notes"]
    return patch
