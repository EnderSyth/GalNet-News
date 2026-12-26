"""Station observations, regional stock trends and explicit resolutions in game time."""
from collections import defaultdict
import json
import zlib

if __package__:
    from . import battle, collection, gamedata
    from .combat import UNKNOWN, faction_name
    from .figures import money, units
    from .frontpage import MIN_SHORTAGE
else:
    import battle, collection, gamedata
    from combat import UNKNOWN, faction_name
    from figures import money, units
    from frontpage import MIN_SHORTAGE

FRESH = 300
STOCK_AGE = 900  # The profile and its chart use the same station readings.
STEP = 300
RAW = 1800
DAY = 86400
# The previous publisher has no geographic owner. Combine related operators but
# never claim that an operator controls the sector where its station trades.
NETWORK = {"pioneers": "terran", "ministry": "teladi"}
FIELDS = ("target", "current", "incoming", "uncovered", "credits")
SITE_LIMIT = 8


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS stock_latest (
            run TEXT, station TEXT, ware TEXT, seen REAL, reading TEXT,
            PRIMARY KEY(run,station,ware));
        CREATE TABLE IF NOT EXISTS supply_topics (
            run TEXT, region TEXT, ware TEXT, stamp REAL, baseline TEXT,
            PRIMARY KEY(run,region,ware));
        CREATE TABLE IF NOT EXISTS economic_history (
            run TEXT, period INTEGER, bucket INTEGER, region TEXT, ware TEXT, sample TEXT,
            PRIMARY KEY(run,period,bucket,region,ware));
        CREATE TABLE IF NOT EXISTS operator_history (
            run TEXT, bucket INTEGER, totals TEXT, PRIMARY KEY(run,bucket));
        CREATE TABLE IF NOT EXISTS saved_supply (fingerprint TEXT PRIMARY KEY, payload BLOB);
        CREATE TABLE IF NOT EXISTS saved_stock (fingerprint TEXT PRIMARY KEY, payload BLOB);
        CREATE INDEX IF NOT EXISTS supply_time ON events(kind,recorded);
    """)


def _readings(db, run, end):
    for raw, in db.execute("SELECT reading FROM stock_latest WHERE run=? AND seen BETWEEN ? AND ?",
                           (run, end - STOCK_AGE, end)):
        reading = json.loads(raw)
        if reading["sector"] != UNKNOWN:
            yield reading


def shortages(db, run, end):
    """All open needs, including those below the Opportunities display threshold."""
    rows = (e for e in _readings(db, run, end) if e.get("active") and e.get("credits"))
    return sorted(rows, key=lambda e: (-e["credits"], e["code"], e["other"]))


def record_operators(db, run, end, ready, known):
    """One game-time snapshot. A missing or incomplete scan is a gap, never a recovery."""
    totals = None
    if ready:
        values = dict.fromkeys(known, 0)
        recent = False
        for e in _readings(db, run, end):
            recent |= e["time"] >= end - FRESH
            owner = e["owner"]
            values.setdefault(owner, 0)
            if e.get("active") and e.get("credits"):
                values[owner] += e["credits"]
        if recent:
            totals = json.dumps(values, separators=(",", ":"))
    # Late incident batches may close the same minute twice. Preserve the first snapshot.
    db.execute("INSERT OR IGNORE INTO operator_history VALUES(?,?,?)", (run, end, totals))
    db.execute("DELETE FROM operator_history WHERE run=? AND bucket<=?", (run, end - DAY))


def operator_stamp(db, run):
    return db.execute("SELECT max(bucket) FROM operator_history WHERE run=?", (run,)).fetchone()[0]


def operator_history(db, run, start, end):
    """Oldest first. Use only the loaded save's lineage, up to each exact save boundary."""
    samples = {}
    for source, cutoff in collection.sources(db, run, end):
        if cutoff < start:
            break
        for stamp, totals in db.execute(
                "SELECT bucket, totals FROM operator_history WHERE run=? AND bucket BETWEEN ? AND ?",
                (source, start, cutoff)):
            samples.setdefault(stamp, totals)
    points = []
    for stamp, totals in sorted(samples.items()):
        if points and stamp - points[-1][0] > STEP and points[-1][1] is not None and totals is not None:
            points.append((points[-1][0] + STEP, None))
        points.append((stamp, json.loads(totals) if totals is not None else None))
    return points


def region(e):
    owner = e.get("sectorOwner")
    if owner:
        return ("sector/" + e["sector"]) if owner in ("ownerless", "unknown") else "territory/" + owner
    return "operators/" + NETWORK.get(e["owner"], e["owner"])


def minor_gap(facts):
    """Keep small stock readings in the trade data without announcing every new gap."""
    if (facts.get("trend") not in ("emerging", "spread") or "uncovered" not in facts
            or "player" in facts.get("operators", ()) or facts.get("region") == "territory/player"):
        return False
    # A concentrated local shortage can matter to a trader at a lower total value.
    floor = 5_000_000 if len(facts.get("sectors", ())) > 1 else 2_000_000
    return facts.get("credits", 0) < floor


def _area(group, sectors, names):
    """Only a territorial survey establishes who holds the affected sectors."""
    kind, _, owner = group.partition("/")
    where = sectors[0] if len(sectors) == 1 else f"{len(sectors)} sectors"
    if kind not in ("territory", "operators") or not owner:
        return where
    label = battle.adjective(owner, names)
    if kind == "operators":
        return f"{where} ({label} operators)"
    if len(sectors) > 1:
        return f"{len(sectors)} {label} sectors"
    return f"{where} ({label})"


def remember(db, run, stamp, fingerprint):
    data = db.execute("""SELECT region,ware,stamp,baseline FROM supply_topics
                         WHERE run=? AND stamp BETWEEN ? AND ?""", (run, stamp-RAW, stamp)).fetchall()
    if data:
        blob = zlib.compress(json.dumps([list(r) for r in data]).encode())
        db.execute("INSERT OR IGNORE INTO saved_supply VALUES(?,?)", (fingerprint, blob))
    # Open needs only. The bridge takes several minutes to visit every station again after a load.
    stock = [raw for raw, in db.execute("SELECT reading FROM stock_latest WHERE run=? AND seen BETWEEN ? AND ?",
                                        (run, stamp-RAW, stamp)) if json.loads(raw).get("active")]
    if stock:
        db.execute("INSERT OR IGNORE INTO saved_stock VALUES(?,?)", (fingerprint, zlib.compress("\n".join(stock).encode())))


def restore(db, run, fingerprint, stamp):
    saved = db.execute("""SELECT payload FROM saved_supply JOIN save_editions USING(fingerprint)
                          WHERE fingerprint=? AND game_time=?""", (fingerprint, stamp)).fetchone()
    if saved:
        db.executemany("INSERT OR IGNORE INTO supply_topics VALUES(?,?,?,?,?)",
                       ((run, *r) for r in json.loads(zlib.decompress(saved[0]))))
    stock = db.execute("""SELECT payload FROM saved_stock JOIN save_editions USING(fingerprint)
                          WHERE fingerprint=? AND game_time=?""", (fingerprint, stamp)).fetchone()
    if stock:
        # A station that the bridge has already visited in this session keeps the newer reading.
        rows = zlib.decompress(stock[0]).decode().split("\n")
        db.executemany("INSERT OR IGNORE INTO stock_latest VALUES(?,?,?,?,?)",
                       ((run, e["code"], e["other"], e["time"], raw) for raw, e in ((r, json.loads(r)) for r in rows)))


def _observe(db, run, e, row_id):
    key = run, e["code"], e["other"]
    old = db.execute("SELECT reading FROM stock_latest WHERE run=? AND station=? AND ware=?", key).fetchone()
    e["active"] = bool(e.get("flagged", True) and e["uncovered"])
    e["since"] = e["time"]
    if old:
        last = json.loads(old[0])
        if e["time"] < last["time"]:
            return
        if (last["active"] == e["active"] and e["time"]-last["time"] <= FRESH
                and region(e) == region(last) and e["sector"] == last["sector"]):
            e["since"] = last["since"]
            # Keep freshness and continuity without filling raw history with unchanged rows.
            if row_id and all(last.get(k) == e.get(k) for k in
                              (*FIELDS, "unitPrice", "owner", "flagged", "stationName")):
                db.execute("DELETE FROM events WHERE id=?", (row_id,))
    db.execute("INSERT OR REPLACE INTO stock_latest VALUES(?,?,?,?,?)", (*key, e["time"], json.dumps(e)))


def _sample(items):
    result = {k: sum(e[k] for e in items) for k in FIELDS}
    result.update(stations=len(items), sectors=sorted({e["sector"] for e in items}),
                  operators=sorted({e["owner"] for e in items}))
    return result


def station_snapshot(ranked):
    """Keep the largest gaps and an exact subtotal for the rest of this report."""
    keys = ("time", "code", "stationName", "owner", "sector", *FIELDS)
    data = dict(stationReadings=[{k: e[k] for k in keys if k in e} for e in ranked[:SITE_LIMIT]])
    if len(ranked) > SITE_LIMIT:
        data["remainingStations"] = _sample(ranked[SITE_LIMIT:])
    return data


def _compose(group, ware, latest, stats, trend, old, names):
    recovered = trend == "recovered"
    latest.sort(key=lambda e: e["credits"], reverse=True)
    lead = latest[0]
    label, sites = lead["name"], stats["stations"]
    scope = stats["sectors"]
    place = _area(group, scope, names)
    operators = stats["operators"]
    channels = sorted({NETWORK.get(k, k) for k in operators if NETWORK.get(k, k) in names})
    if group.startswith("territory/"):
        controller = group.split("/", 1)[1]
        if controller in names and controller not in channels:
            channels.append(controller)
    start = min(e["since"] for e in latest)
    stamp = max(e["time"] for e in latest)
    facts = dict(stats, ware=ware, wareName=label, region=group, topic=f"supply/{ware}/{group}",
                 trend=trend, seconds=int(stamp-start), recovered=recovered)
    if lead.get("stationName"):
        facts["stationName"] = lead["stationName"]
    if lead.get("sectorOwner"):
        facts["sectorOwner"] = lead["sectorOwner"]
    if old:
        facts.update(previousCredits=old["credits"], previousStations=len(old["members"]),
                     previousSectors=len(old["sectors"]), previousTime=old["time"])
    notes = []
    if recovered:
        title = f"{label} shortage eases in {place}"
        cause = ("Incoming orders cover the remaining gaps." if all(e["uncovered"] == 0 for e in latest)
                 and any(e["current"] < e["target"] for e in latest) else
                 "The latest checks show no active shortage at these sites.")
        subject = "The affected station" if sites == 1 else f"All {sites} affected stations"
        body = f"{subject} {'has' if sites == 1 else 'have'} cleared the reported shortage. {cause}"
        facts.update(credits=0, uncovered=0, crisis=False)
    else:
        # Raw observations are compacted and expire before the story does.
        facts.update(station_snapshot(latest))
        facts["crisis"] = (len(scope) >= 3 and sites >= 4 and stats["credits"] >= 50_000_000 and
                           stats["uncovered"] >= stats["target"] * .75)
        facts["stockShare"] = round(100 * stats["current"] / stats["target"], 1) if stats["target"] else 0
        title, body, notes = _describe(facts, label, lead["sector"], lead["code"], stamp, names)
    return dict(tag="Shortage", location=lead["sector"], channels=channels,
                title=title, body=body, time=stamp, facts=facts, notes=notes)


def _describe(facts, label, sector, code, stamp, names):
    """Price movement and geographic spread are separate observations."""
    sites, scope = facts["stations"], facts["sectors"]
    station = facts.get("stationName") or code
    place = _area(facts["region"], scope, names)
    previous = facts.get("previousCredits")
    facts.pop("increasePercent", None)
    before = facts.get("previousSectors")
    wider = before is not None and len(scope) > before
    cost = facts["credits"]
    notes = []
    if facts["trend"] == "worsened" and previous and cost > previous:
        rise = int((cost - previous) * 100 // previous)
        facts["increasePercent"] = rise
        change = f"grows by {rise}%" if rise else "deepens"
        title = f"Shortfall in {label} {change} in {place}"
        if before and len(scope) < before and rise:
            title = f"{label} shortage narrows to {place} as restocking cost rises {rise}%"
        delay = battle.elapsed(stamp - facts["previousTime"])
        lead = f"In {delay}, the estimated cost of restocking {label} rose from {money(previous)} to {money(cost)}."
        if before and len(scope) < before:
            lead += f" The shortage now affects {battle.count(len(scope), 'sector')}, down from {battle.number(before)}."
    else:
        title = (f"{label} shortage spreads to {place}" if wider else
                 f"{sites} stations short of {label} in {place}" if sites > 1 else
                 f"{label} shortage in {place}")
        lead = (f"The largest {label} shortfall is at {station} in {sector}." if sites > 1 else
                f"{station} is short of {label} in {sector}.")
        if wider:
            lead += f" The previous survey found shortages in {battle.count(before, 'sector')}."
    if facts.get("increasePercent") is not None and sites > 1:
        lead += f" The largest gap is at {station} in {sector}."
    incoming = facts["incoming"]
    prefix = f"After allowing for {units(incoming)} units in transit, " if incoming else ""
    remaining = f"about {units(facts['uncovered'])} units" if facts["uncovered"] != 1 else "1 unit"
    where = f" across {battle.count(sites, 'station')}" if sites > 1 else ""
    value = "" if facts.get("increasePercent") is not None else f" The gap is worth an estimated {money(cost)} at average prices."
    body = lead + "\n\n" + prefix + f"{remaining if prefix else remaining.capitalize()} {'remain' if facts['uncovered'] != 1 else 'remains'} uncovered{where}.{value}"
    notes.append(f"Target stock {facts['target']:,}. On hand {facts['current']:,}. Incoming {incoming:,}. "
                 f"Uncovered {facts['uncovered']:,} units. Estimates use average prices.")
    if len(scope) > 1:
        notes.append("Affected sectors include " + battle.listing(scope) + ".")
    uses = gamedata.DATA["uses"].get(facts["ware"])
    if uses:
        notes.append(f"Uses include {battle.listing(uses[:3])}.")
    if facts["operators"] and facts["operators"] != [facts["region"].split("/", 1)[-1]]:
        line = "Operators include " + battle.listing([faction_name(k, names) for k in facts["operators"]]) + "."
        if facts.get("stationName"):
            notes.append(line)
        else:
            body += " " + line
    return title, body, notes


def advance(db, run, end, names):
    # On a companion upgrade, initialize the sample from the existing bridge history.
    seed = not db.execute("SELECT 1 FROM stock_latest WHERE run=? LIMIT 1", (run,)).fetchone()
    touched = set()
    for row_id, raw, pending in db.execute("""SELECT id,after_value,pending FROM events
        WHERE run=? AND kind='shortage' AND game_time>=? AND game_time<? AND (pending=2 OR ?)
        ORDER BY game_time,id""", (run, end-FRESH-60, end, seed)):
        e = json.loads(raw)
        if "target" not in e or e["sector"] == "Unknown Sector":
            continue
        _observe(db, run, e, row_id if pending else None)
        if pending:
            touched.add((region(e), e["other"]))

    db.execute("DELETE FROM stock_latest WHERE run=? AND seen<?", (run, end-RAW))
    db.execute("DELETE FROM supply_topics WHERE run=? AND stamp<?", (run, end-DAY))
    groups = defaultdict(dict)
    for raw, in db.execute("SELECT reading FROM stock_latest WHERE run=? AND seen>=?", (run, end-FRESH)):
        e = json.loads(raw)
        groups[region(e), e["other"]][e["code"]] = e
    topics = {(r,w): json.loads(b) for r,w,b in db.execute(
        "SELECT region,ware,baseline FROM supply_topics WHERE run=?", (run,))}
    candidates = []
    for (group, ware), readings in groups.items():
        latest = [e for e in readings.values() if e["active"]]
        stats = _sample(latest)
        for period in (300, 3600):
            if end % period == 0:
                db.execute("INSERT OR REPLACE INTO economic_history VALUES(?,?,?,?,?,?)",
                           (run, period, end, group, ware, json.dumps(stats)))
        if (group, ware) not in touched:
            continue
        old = topics.get((group,ware))
        credits = stats["credits"]
        codes = sorted(e["code"] for e in latest)
        trend = None
        if not latest:
            # Silence, destruction and changes in territorial ownership cannot prove recovery.
            if not old or not old["members"] or not set(old["members"]) <= readings.keys():
                continue
            latest = [readings[k] for k in old["members"]]
            stats = _sample(latest)
            if old.get("published"):
                trend = "recovered"
        elif credits < MIN_SHORTAGE or (len(latest) == 1 and latest[0]["time"]-latest[0]["since"] < 60):
            continue
        elif not old or not old["members"]:
            if minor_gap(dict(stats, trend="emerging", region=group)):
                # Do not suppress a later first report when the gap crosses the threshold.
                continue
            trend = "emerging"
        else:
            if end <= old.get("learning", 0) and set(old["members"]) <= readings.keys():
                # The first scan discovers stations gradually. Establish the baseline silently.
                pass
            elif end-old["time"] < 300:
                continue
            elif not set(old["members"]).intersection(codes):
                # Replace an expired baseline without claiming a change at sites no longer seen.
                old = None
            elif (len(stats["sectors"]) > len(old["sectors"]) and len(codes) > len(old["members"])
                  and credits >= old["credits"] * 1.15):
                trend = "spread"
            elif credits >= max(old["credits"]*1.25, old["credits"]+5_000_000):
                trend = "worsened"
            else:
                continue
        anchor = dict(time=end, credits=credits, sectors=stats["sectors"], members=codes,
                      learning=old.get("learning", 0) if old and old["members"] else end + 180,
                      published=bool(old and old.get("published") and codes))
        topics[group,ware] = anchor
        if trend and not minor_gap(dict(stats, trend=trend, region=group)):
            candidates.append((trend=="recovered", old is not None, credits, group, ware,
                               trend, latest, stats, old))
    # Publish at most one economic story per minute. Record baseline conditions even
    # for the runner-up so a stationary deficit never becomes a fresh headline.
    winner = None
    for _, _, _, group, ware, trend, latest, stats, old in sorted(candidates, reverse=True):
        if trend == "emerging" and db.execute("""SELECT 1 FROM edition_articles
                WHERE run=? AND json_extract(original,'$.tag')='Shortage'
                AND json_extract(original,'$.time')>? LIMIT 1""", (run, end-300)).fetchone():
            continue
        winner = _compose(group, ware, latest, stats, trend, old, names)
        topics[group,ware]["published"] = trend != "recovered"
        break
    for (group, ware), anchor in topics.items():
        if anchor["time"] == end:
            db.execute("INSERT OR REPLACE INTO supply_topics VALUES(?,?,?,?,?)",
                       (run, group, ware, end, json.dumps(anchor)))
    if end % 300 == 0:
        for period, age in ((300, DAY), (3600, 7*DAY)):
            db.execute("DELETE FROM economic_history WHERE run=? AND period=? AND bucket<=?",
                       (run, period, end-age))
    if winner:
        prior = db.execute("""SELECT id FROM articles WHERE run=? AND json_extract(original,'$.facts.topic')=?
                            AND json_extract(original,'$.time')>=? ORDER BY id DESC LIMIT 1""",
                           (run, winner["facts"]["topic"], end-RAW)).fetchone()
        yield prior[0] if prior else None, winner
