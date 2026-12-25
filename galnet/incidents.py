"""Turn short-lived bridge observations into durable, evidence-backed bulletins."""
import json
import math
import re
from collections import defaultdict

if __package__:
    from . import activity, combat, economy, frontpage, gamedata, risk, war
else:
    import activity, combat, economy, frontpage, gamedata, risk, war

LOSS_CREDITS = 5_000_000
LOSS_SECONDS = 300
SHORTAGE_SECONDS = 300
SHORTAGE_COOLDOWN = 1800
STOCK_FIELDS = ("target", "current", "incoming", "unitPrice")


def _uncovered(event):
    return max(0, event["target"] - event["current"] - event["incoming"])


def _detail(event):
    """Optional fields from bridge 1.09. Text comes from the game and is only ever shown as text."""
    texts = ("purpose", "fleet", "cargo")
    return (all(isinstance(event[k], str) and len(event[k]) <= 512 for k in texts if k in event) and
            all(type(event[k]) is int and 0 <= event[k] < 2**53 for k in ("crew", "cargoAmount", "cargoCredits") if k in event))


def valid(event, clock):
    try:
        if not (isinstance(event, dict) and type(event["seq"]) is int and 0 < event["seq"] < 2**63
                and math.isfinite(event["time"]) and max(0, clock - 60) <= event["time"] <= clock
                and isinstance(event["sector"], str) and event["sector"].strip() and len(event["sector"]) <= 512):
            return False
        if event["kind"] == "control":
            return (re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", event["code"]) is not None
                    and type(event["contested"]) is bool and event["previous"] != event["current"]
                    and all(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", event[k]) for k in ("previous", "current"))
                    and all(isinstance(event[k], str) and len(event[k]) <= 512
                            for k in ("previousName", "currentName")))
        if not (event["kind"] in ("hit", "loss", "shortage", "capture", "built") and event["asset"] in ("ship", "station")
                and type(event["credits"]) is int and 0 <= event["credits"] < 2**63
                and all(isinstance(event[k], str) and len(event[k]) <= 512
                        for k in ("name", "code", "owner", "other"))
                and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", event["code"])
                and all(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", event[k]) for k in ("owner", "other"))):
            return False
        if "sectorOwner" in event and not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", event["sectorOwner"]):
            return False
        if "shipClass" in event and (event["asset"] != "ship" or
                                     event["shipClass"] not in ("ship_s", "ship_m", "ship_l", "ship_xl")):
            return False
        if event["kind"] == "shortage":
            if ("flagged" in event and type(event["flagged"]) is not bool or
                    "stationName" in event and (not isinstance(event["stationName"], str)
                                                or len(event["stationName"]) > 512)):
                return False
            if event["asset"] != "station" or not event["name"].strip():
                return False
            if not any(k in event for k in STOCK_FIELDS) and "uncovered" not in event:
                return True  # Legacy bridge with a credit total only.
            return (all(type(event[k]) is int and 0 <= event[k] < 2**31 for k in STOCK_FIELDS)
                    and event["credits"] == _uncovered(event) * event["unitPrice"])
        if not _detail(event):
            return False
        if event["kind"] in ("hit", "capture"):
            return event["owner"] != event["other"] and event["other"] != "unknown"
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def consume(frame, previous):
    """The bridge repeats recent events. Persist the cursor with the state, not the replay buffer."""
    snapshot = dict(frame)
    batch = snapshot.pop("incidents", [])
    cursor = (previous or {}).get("incidentSeq", 0)
    missed = (previous or {}).get("missedIncidents", 0)
    accepted = []
    if isinstance(batch, list):
        for event in batch[-160:]:
            if not valid(event, frame["time"]) or event["seq"] <= cursor:
                continue
            if frame.get("stockReadings") and event["kind"] == "shortage" and "target" not in event:
                continue
            missed += event["seq"] - cursor - 1
            cursor = event["seq"]
            accepted.append(event)
    snapshot.update(incidentSeq=cursor, missedIncidents=missed)
    return snapshot, accepted


def record(db, run, event, now):
    kind, code, stamp = event["kind"], event["code"], event["time"]
    if kind == "loss":
        # One hull, one loss. Capture value before destruction when a hit was observed.
        if db.execute("SELECT 1 FROM events WHERE run=? AND kind='loss' AND subject=?",
                      (run, code)).fetchone():
            return False
        prior = db.execute("""SELECT after_value FROM events WHERE run=? AND kind='hit' AND subject=?
                              AND game_time BETWEEN ? AND ? AND json_extract(after_value,'$.credits')>0
                              AND json_extract(after_value,'$.asset')=? AND json_extract(after_value,'$.owner')=?
                              ORDER BY game_time DESC, id DESC LIMIT 1""",
                           (run, code, stamp - LOSS_SECONDS, stamp, event["asset"], event["owner"])).fetchone()
        if prior:
            event = dict(event, credits=json.loads(prior[0])["credits"], valuation="before loss")
        # The hit record names the ship's job, and its crew and cargo while it was still intact.
        seen = db.execute("""SELECT after_value FROM events WHERE run=? AND kind='hit' AND subject=?
                             AND json_extract(after_value,'$.owner')=? ORDER BY game_time DESC, id DESC LIMIT 1""",
                          (run, code, event["owner"])).fetchone()
        if seen:
            seen = json.loads(seen[0])
            extra = {k: seen[k] for k in ("purpose", "crew", "fleet", "cargo", "cargoAmount", "cargoCredits") if k in seen}
            job = gamedata.role(seen["name"], event["name"])
            if job:
                extra.update(role=job, fullName=seen["name"])
            event = {**extra, **event}
        war.log(db, run, event)
    elif kind == "shortage":
        if "target" in event:
            event = dict(event, uncovered=_uncovered(event))
        # Only compare consecutive readings. A cancellation can restore a previous gap.
        prior = db.execute("""SELECT after_value FROM events WHERE run=? AND kind='shortage' AND subject=?
                              AND game_time>? AND json_extract(after_value,'$.other')=?
                              ORDER BY game_time DESC, id DESC LIMIT 1""",
                           (run, code, stamp - 30, event["other"])).fetchone()
        if prior:
            last = json.loads(prior[0])
            if all(last.get(k) == event.get(k) for k in (*STOCK_FIELDS, "credits", "sector", "owner", "flagged", "stationName", "sectorOwner")):
                return False
    db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,after_value,pending)
                  VALUES(?,?,?,?,?,?,2)""", (run, now, stamp, kind, code, json.dumps(event)))
    return True


def _shortage(key, sector, signals, latest, credits, names):
    label = signals[-1]["name"]
    sites = len(latest)
    elapsed = int(signals[-1]["time"] - signals[0]["time"])
    channels = sorted({e["owner"] for e in latest if e["owner"] in names})
    facts = dict(topic=key, ware=signals[-1]["other"], stations=sites, seconds=elapsed, credits=credits)
    if sites == 1:
        body = (f"Station {signals[-1]['code']} reported insufficient {label} on separate checks "
                f"{elapsed} seconds apart. The extent of the shortage elsewhere is unknown.")
    else:
        body = f"{sites} stations in {sector} reported insufficient {label} within five minutes."
    if credits:
        body = f"At average prices, restoring target stocks would cost an estimated {combat.money(credits)}. " + body
    operators = sorted({e["owner"] for e in latest})
    facts["operators"] = operators
    body += " Operators include " + ", ".join(combat.faction_name(c, names) for c in operators) + "."
    title = (f"{sites} stations short of {label} in {sector}" if sites > 1
             else f"{label} shortage persists at {signals[-1]['code']} in {sector}")
    return dict(tag="Shortage", location=sector, channels=channels, time=signals[-1]["time"],
                title=title, body=body,
                facts=facts)


def _minute(db, run, end, threshold, names):
    """Only aggregate topics with new evidence. Do not write copy until the winners are known."""
    yield from combat.advance(db, run, end, threshold, names)
    yield from economy.advance(db, run, end, names)
    for article_id, story in war.advance(db, run, end, names):
        if story["tag"] == "Trade":
            nearby = risk.shortage_line(db, run, end, story["location"])
            if nearby:
                story["notes"].append(nearby)
        yield article_id, story
    yield from activity.advance(db, run, end, names)
    # Legacy bridges supply no inventory quantities.
    recent = defaultdict(list)
    touched = set()
    for raw, pending in db.execute("""SELECT after_value, pending FROM events
            WHERE run=? AND kind='shortage' AND game_time>=? AND game_time<?
            AND json_extract(after_value,'$.target') IS NULL ORDER BY game_time, id""", (run, end - 60 - SHORTAGE_SECONDS, end)):
        e = json.loads(raw)
        if e["sector"] == "Unknown Sector":
            continue
        group = e["sector"], e["other"]
        recent[group].append(e)
        if pending == 2:
            touched.add(group)
    if not touched:
        return

    previous = {}
    for text, in db.execute("""SELECT original FROM edition_articles WHERE run=?
            AND json_extract(original,'$.tag')='Shortage' ORDER BY id""", (run,)):
        item = json.loads(text)
        previous[item["facts"]["topic"]] = item

    shortages = []
    for sector, ware in touched:
        entries = recent[sector, ware]
        stamp = entries[-1]["time"]
        key = f"shortage/{ware}/{sector}"
        if key in previous and stamp - previous[key]["time"] < SHORTAGE_COOLDOWN:
            continue
        if any(stamp - item["time"] < 300 and
               (item["location"] == sector or item["facts"]["ware"] == ware) for item in previous.values()):
            continue
        signals = [e for e in entries if e["time"] >= stamp - SHORTAGE_SECONDS]
        latest = list({e["code"]: e for e in signals}.values())
        credits = sum(e["credits"] for e in latest)
        if len(latest) < 2 and stamp - signals[0]["time"] < 60:
            continue
        if frontpage.importance("Shortage", dict(credits=credits, stations=len(latest))) != "Routine":
            shortages.append((credits, len(latest), key, sector, signals, latest))

    if shortages:
        credits, _, key, sector, signals, latest = max(shortages)
        yield None, _shortage(key, sector, signals, latest, credits, names)


def reports(db, run, clock, threshold, names):
    """Drain completed game minutes, including quiet periods with no incoming events."""
    cutoff = clock // 60 * 60
    while True:
        first = db.execute("SELECT min(game_time) FROM events WHERE run=? AND pending=2", (run,)).fetchone()[0]
        end = (first // 60 + 1) * 60 if first is not None else cutoff
        if end > cutoff:
            end = cutoff
        yield from _minute(db, run, end, threshold, names)
        db.execute("UPDATE events SET pending=0 WHERE run=? AND pending=2 AND game_time<?", (run, end))
        if end >= cutoff:
            return
