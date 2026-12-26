"""Every recorded loss, kept as a ledger of who is beating whom and where traders die."""
import json
import zlib

if __package__:
    from . import angles, battle, collection, gamedata
    from .combat import UNKNOWN, faction_name, prose_name, sentence
    from .figures import clock as _clock, money
else:
    import angles, battle, collection, gamedata
    from combat import UNKNOWN, faction_name, prose_name, sentence
    from figures import clock as _clock, money

DAY = 86400
HOUR = 3600
# Attacks on traders are routine for these owners' own ships, so their losses are not trade news.
RAIDERS = {"xenon", "khaak", "scaleplate", "fallensplit", "buccaneers", "yaki"}
NOBODY = ("unknown", "ownerless")
WAR_WINDOW, WAR_CREDITS = 2 * HOUR, 40_000_000
TRADE_LOSSES = 3
ATTACK_GAP = 300  # Hits further apart than this belong to separate attacks.
FIELDS = "time, code, owner, other, sector, asset, size, civil, credits, label, cargo, model, duty"
INSERT_LOSS = f"INSERT OR IGNORE INTO war_log(run, {FIELDS}) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
MILITARY = {"battleship", "carrier", "destroyer", "resupplier", "fighter", "heavyfighter", "scout",
            "corvette", "frigate", "gunboat"}


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS war_log (
            run TEXT, time REAL, code TEXT, owner TEXT, other TEXT, sector TEXT, asset TEXT,
            size TEXT, civil INTEGER, credits INTEGER, label TEXT, cargo INTEGER, model TEXT, duty TEXT,
            PRIMARY KEY(run, code, owner));
        CREATE INDEX IF NOT EXISTS war_time ON war_log(run, time);
        CREATE TABLE IF NOT EXISTS saved_war (fingerprint TEXT PRIMARY KEY, payload BLOB);
        CREATE TABLE IF NOT EXISTS war_origin (run TEXT PRIMARY KEY, stamp REAL);
    """)
    columns = {r[1] for r in db.execute("PRAGMA table_info(war_log)")}
    for field in ("model", "duty"):
        if field not in columns:
            db.execute(f"ALTER TABLE war_log ADD COLUMN {field} TEXT")


def _hull_details(e):
    if e["asset"] != "ship":
        return "", "station"
    model = gamedata.hull_name(e.get("name"))
    kind = gamedata.hull(e)[1]
    purpose = e.get("purpose")
    if gamedata.civil(e):
        duty = "civilian"
    elif purpose in ("fight", "auxiliary") or purpose in (None, "", "other") and kind in MILITARY:
        duty = "military"
    else:
        duty = "unknown"
    return model if kind else "", duty


def recover_hulls(db, run):
    """Fill legacy rows only when the original observation still matches this hull."""
    missing = {tuple(r) for r in db.execute("""SELECT code,time,owner,other,sector,credits FROM war_log
        WHERE run=? AND duty IS NULL AND asset='ship'""", (run,))}
    if not missing:
        return
    # A pre-1.11 ledger can include ships from runs older than collection_parents.
    # Match the full recorded loss, never add rows here.
    parents = dict(collection.sources(db, run, 1e18))
    for source, limit in sources(db, run):
        parents.setdefault(source, limit)
    for source, limit in parents.items():
        for code, stamp, raw in db.execute("""SELECT subject,game_time,after_value FROM events
                WHERE run=? AND kind='loss' AND game_time<=?""", (source, limit)):
            event = json.loads(raw)
            key = code, stamp, event["owner"], event["other"], event["sector"], event["credits"]
            if key in missing:
                db.execute("UPDATE war_log SET model=?, duty=? WHERE run=? AND code=? AND time=? AND owner=?",
                           (*_hull_details(event), run, code, stamp, event["owner"]))
                missing.remove(key)
        if not missing:
            break


def recover_owners(db, run):
    """Older bridges read a lost player ship after X4 had cleared its owner. Its last recorded hit says whose it was."""
    lost = db.execute("SELECT code, time FROM war_log WHERE run=? AND owner='ownerless'", (run,)).fetchall()
    if not lost:
        return
    # Look in every run. The hit can be older than the links between saves, and the ID is specific enough.
    runs = db.execute("SELECT DISTINCT run FROM events").fetchall()
    for code, time in lost:
        hits = [tuple(r) for source, in runs for r in db.execute("""
            SELECT game_time, id, json_extract(after_value,'$.owner') FROM events
            WHERE run=? AND kind='hit' AND subject=? AND game_time<=?
            ORDER BY game_time DESC, id DESC LIMIT 1""", (source, code, time))]
        if hits and max(hits)[2] == "player":
            db.execute("UPDATE OR IGNORE war_log SET owner='player' WHERE run=? AND code=? AND owner='ownerless'",
                       (run, code))


def intact_value(db, sources, e):
    """A station loses value with every module destroyed, and a ship with every turret and engine.
    Use the highest reading from the attack that ended in this loss."""
    best, last = e["credits"], e["time"]
    for source, cutoff in sources:
        if last - cutoff > ATTACK_GAP:
            break
        for stamp, credits in db.execute("""SELECT game_time, json_extract(after_value,'$.credits') FROM events
                WHERE run=? AND kind='hit' AND subject=? AND game_time<=? AND json_extract(after_value,'$.owner')=?
                AND json_extract(after_value,'$.asset')=? ORDER BY game_time DESC, id DESC""",
                (source, e["code"], cutoff, e["owner"], e["asset"])):
            if last - stamp > ATTACK_GAP:
                return best
            best, last = max(best, credits), stamp
    return best


def recover_values(db, run):
    """Before 1.16 a loss kept the last reading before it, when most of a station could already be gone."""
    runs = [(source, cutoff, {code for code, in db.execute(
        "SELECT DISTINCT subject FROM events WHERE run=? AND kind='hit'", (source,))})
        for source, cutoff in collection.sources(db, run, float("inf"))]
    for code, owner, asset, time, credits in db.execute(
            "SELECT code, owner, asset, time, credits FROM war_log WHERE run=?", (run,)).fetchall():
        value = intact_value(db, [(source, min(time, cutoff)) for source, cutoff, hit in runs if code in hit],
                             dict(code=code, owner=owner, asset=asset, time=time, credits=credits))
        if value > credits:
            db.execute("UPDATE war_log SET credits=? WHERE run=? AND code=? AND owner=?", (value, run, code, owner))


def log(db, run, e):
    db.execute(INSERT_LOSS, (
        run, e["time"], e["code"], e["owner"], e["other"], e["sector"], e["asset"], gamedata.hull(e)[0],
        int(gamedata.civil(e)), e["credits"], e.get("role") or gamedata.word(gamedata.hull(e)[1]) or "",
        e.get("cargoCredits", 0), *_hull_details(e)))


def sources(db, run):
    """Yield only runs linked to this edition, stopping at each reload."""
    origin = db.execute("SELECT stamp FROM war_origin WHERE run=?", (run,)).fetchone()
    until = origin[0] if origin else 1e18
    runs = {run} | {r for r, in db.execute("""SELECT DISTINCT a.run FROM inherited i
                                              JOIN articles a ON a.id=i.article_id WHERE i.run=?""", (run,))}
    order = db.execute(f"""SELECT run, min(game_time) FROM events WHERE kind IN ('hit','loss','shortage')
        AND run IN ({','.join('?' * len(runs))}) GROUP BY run ORDER BY min(recorded)""", tuple(runs)).fetchall()
    for i, (source, _) in enumerate(order):
        # Play after the save belongs to an abandoned branch.
        limit = min((start for _, start in order[i + 1:]), default=1e18)
        yield source, min(limit, until) if source != run else 1e18


def seed(db, run):
    """Without a saved ledger, rebuild one from this run and its recorded history."""
    # Exact boundaries survive a quiet intermediate run with no articles or events.
    chain = list(collection.sources(db, run, 1e18))
    for source, limit in (reversed(chain) if len(chain) > 1 else sources(db, run)):
        hits = {}
        for kind, raw in db.execute("""SELECT kind, after_value FROM events WHERE run=? AND game_time<=?
                AND kind IN ('hit','loss') ORDER BY game_time, id""", (source, limit)).fetchall():
            e = json.loads(raw)
            if kind == "hit":
                hits[e["code"], e["owner"]] = e["name"]
            else:
                job = gamedata.role(hits.get((e["code"], e["owner"]), ""), e["name"])
                log(db, run, dict(e, role=job) if job else e)


def incomplete(db, run):
    """A save from before 1.09 was loaded, so this run has parents but no earlier losses on record."""
    # restore() already loaded or rebuilt this ledger in the same transaction.
    # An empty result is authoritative, including after a companion restart.
    if db.execute("SELECT 1 FROM war_origin WHERE run=?", (run,)).fetchone():
        return False
    start, = db.execute("SELECT min(game_time) FROM events WHERE run=? AND kind IN ('hit','loss','shortage')", (run,)).fetchone()
    return (start is not None and db.execute("SELECT 1 FROM inherited WHERE run=?", (run,)).fetchone() and
            not db.execute("SELECT 1 FROM war_log WHERE run=? AND time<?", (run, start)).fetchone())


def remember(db, run, stamp, fingerprint):
    rows = db.execute(f"SELECT {FIELDS} FROM war_log WHERE run=? AND time BETWEEN ? AND ? ORDER BY time",
                      (run, stamp - DAY, stamp)).fetchall()
    blob = zlib.compress(json.dumps([list(r) for r in rows]).encode())
    db.execute("INSERT OR IGNORE INTO saved_war VALUES(?,?)", (fingerprint, blob))


def restore(db, run, fingerprint, stamp):
    db.execute("INSERT OR IGNORE INTO war_origin VALUES(?,?)", (run, stamp))
    saved = db.execute("""SELECT payload FROM saved_war JOIN save_editions USING(fingerprint)
                          WHERE fingerprint=? AND game_time=?""", (fingerprint, stamp)).fetchone()
    if saved:
        rows = json.loads(zlib.decompress(saved[0]))
        db.executemany(INSERT_LOSS, ((run, *r, None, None) if len(r) == 11 else (run, *r) for r in rows))
        recover_hulls(db, run)
    else:
        seed(db, run)
    recover_owners(db, run)
    recover_values(db, run)


def _side():
    return dict(ships=0, stations=0, capitals=0, civil=0, credits=0, unpriced=0)


def _count(side, asset, size, civil, credits, *, trade=True):
    side["ships" if asset == "ship" else "stations"] += 1
    side["capitals"] += gamedata.capital_hull(asset, size, civil)
    side["civil"] += bool(civil and trade)
    side["credits"] += credits
    side["unpriced"] += int(not credits)


def _trade_loss(owner, other):
    return owner not in RAIDERS and other not in NOBODY and owner != other


def footing(db, run, start, end):
    """Losses between each pair of factions, largest first, plus losses by sector."""
    pairs, sectors, groups = {}, {}, {}
    for owner, other, sector, asset, size, civil, credits, model, duty, code in db.execute("""
            SELECT owner, other, sector, asset, size, civil, credits, model, duty, code
            FROM war_log WHERE run=? AND time>? AND time<=?""", (run, start, end)):
        # Keep all destruction in the panel, including losses without a known
        # attacker or location. Neither the map nor the pair totals cover both.
        hull = "station" if asset != "ship" else size or "unknown"
        key = (owner, sector, other, hull)
        group = groups.get(key)
        if group is None:
            group = groups[key] = dict(owner=owner, sector=sector, attacker=other,
                                       hull=hull, count=0, credits=0, unpriced=0)
        group["count"] += 1
        group["credits"] += credits
        group["unpriced"] += int(not credits)
        if asset == "ship":
            role = duty or ("civilian" if civil else "unknown")
            group[role] = group.get(role, 0) + 1
            if credits > group.get("largest", {}).get("credits", 0):
                group["largest"] = dict(code=code, model=model or "", credits=credits)
        civil = civil or duty == "civilian"
        if sector != UNKNOWN:
            place = sectors.get(sector)
            if place is None:
                place = sectors[sector] = dict(_side(), by={}, foes={})
            trader = civil and _trade_loss(owner, other)
            _count(place, asset, size, civil, credits, trade=trader)
            place["by"][owner] = place["by"].get(owner, 0) + 1
            if trader:
                place["foes"][other] = place["foes"].get(other, 0) + 1
        if other in NOBODY or other == owner:
            continue
        key = (owner, other) if owner < other else (other, owner)
        front = pairs.get(key)
        if front is None:
            front = pairs[key] = dict(sides={f: _side() for f in key}, sectors={})
        _count(front["sides"][owner], asset, size, civil, credits)
        if sector != UNKNOWN:
            front["sectors"][sector] = front["sectors"].get(sector, 0) + max(credits, 1)
    fronts = [dict(sides=f["sides"], sectors=sorted(f["sectors"], key=f["sectors"].get, reverse=True)[:3])
              for f in pairs.values()]
    fronts.sort(key=lambda f: (sum(s["credits"] for s in f["sides"].values()),
                               sum(s["ships"] for s in f["sides"].values())), reverse=True)
    # The UI limits visible rows. Its faction totals still need every front.
    return dict(fronts=fronts, sectors=sectors, losses=list(groups.values()), since=db.execute(
        "SELECT min(time) FROM war_log WHERE run=? AND time<=?", (run, end)).fetchone()[0])


def _recent(db, run, tag, end, age, where="", args=()):
    row = db.execute(f"""SELECT id, original FROM edition_articles WHERE run=? AND json_extract(original,'$.tag')=?
        AND json_extract(original,'$.time')>? {where} ORDER BY json_extract(original,'$.time') DESC, id DESC LIMIT 1""",
                     (run, tag, end - age, *args)).fetchone()
    return (row[0], json.loads(row[1])) if row else (None, None)


def _own(db, run, article_id):
    """Only rewrite an article from this run. Saved ones get a new copy on their first update."""
    return article_id if db.execute("SELECT 1 FROM articles WHERE id=? AND run=?", (article_id, run)).fetchone() else None


def trade(db, run, end, names):
    """Three or more traders or miners lost in one sector within an hour is a pattern worth a warning."""
    fresh = {s for s, in db.execute("""SELECT DISTINCT sector FROM war_log WHERE run=? AND civil=1
                                       AND time>=? AND time<?""", (run, end - 60, end)) if s != UNKNOWN}
    if not db.execute("SELECT 1 FROM articles WHERE run=? AND json_extract(original,'$.tag')='Trade' LIMIT 1",
                      (run,)).fetchone():
        fresh = {s for s, in db.execute("SELECT DISTINCT sector FROM war_log WHERE run=? AND civil=1 AND time>=?",
                                        (run, end - HOUR)) if s != UNKNOWN}
    for sector in sorted(fresh):
        prior, old = _recent(db, run, "Trade", end, HOUR, "AND json_extract(original,'$.location')=?", (sector,))
        start = end - HOUR
        rows = [r for r in db.execute("""SELECT time, owner, other, credits, label, cargo, code FROM war_log WHERE run=?
                AND sector=? AND civil=1 AND time>=? AND time<? ORDER BY time""", (run, sector, start, end))
                if _trade_loss(r[1], r[2])]
        if len(rows) < TRADE_LOSSES or old and rows[-1][0] <= old["time"]:
            continue
        topic = old["facts"]["topic"] if old else f"trade/{sector}/{rows[0][0]}"
        yield _own(db, run, prior), _trade_story(rows, sector, topic, names)


def _trade_story(rows, sector, topic, names):
    by, foes, values = {}, {}, {}
    for _, owner, other, credits, *_ in rows:
        by[owner] = by.get(owner, 0) + 1
        foes[other] = foes.get(other, 0) + 1
        values[owner] = values.get(owner, 0) + credits
    credits, total = sum(values.values()), len(rows)
    foe, share = max(foes.items(), key=lambda f: f[1])
    ranked = sorted(by, key=lambda f: -by[f])
    top = ranked[0]
    span = battle.duration(rows[-1][0] - rows[0][0])
    attackers = prose_name(foe, names) if len(foes) == 1 else "several factions"
    victims = [battle.count(by[f], battle.adjective(f, names) + " ship") for f in ranked]
    if len(by) == 1:
        title = f"{battle.adjective(top, names)} civilian losses reach {total} ships in {sector}"
        if len(foes) == 1:
            title = f"{battle.adjective(foe, names)} raids cost {faction_name(top, names)} {battle.count(total, 'ship')} in {sector}"
        lead = f"{sentence(prose_name(top, names))} lost {battle.count(total, 'ship')} to {attackers} in {sector} {span}."
    else:
        title = f"{total} civilian ships destroyed in {sector}"
        if len(foes) == 1 and len(by) > 2 and (by[top] + by[ranked[1]]) * 4 >= total * 3:
            title = (f"{battle.adjective(top, names)} and {battle.adjective(ranked[1], names)} ships "
                     f"bear the brunt of {battle.adjective(foe, names)} raids in {sector}")
        lead = f"In {sector}, {attackers} destroyed {battle.count(total, 'trading or mining ship')} {span}. "
        lead += sentence(battle.listing([f"{prose_name(f, names)} lost {battle.number(by[f])}" for f in ranked[:2]])) + "."
        if len(by) > 2:
            lead += f" The other losses included {battle.listing(victims[2:])}."
    details = []
    if credits:
        if any(not r[3] for r in rows):
            details.append(f"Estimated ship losses totalled at least {money(credits)}.")
        else:
            details.append(f"The ships were worth an estimated {money(credits)}.")
    cargo = sum(r[5] for r in rows)
    if cargo:
        details.append(f"Recorded cargo was worth at least {money(cargo)}.")
    notes = [f"The last ship lost was {battle.article(rows[-1][4])} {rows[-1][4].lower()}."] if rows[-1][4] else []
    return dict(tag="Trade", location=sector, time=rows[-1][0], title=title, notes=notes,
                body="\n\n".join(filter(None, (lead, " ".join(details)))), channels=[f for f in (*by, *foes) if f in names],
                facts=dict(topic=topic, cargoMinimum=cargo, headlineLossIds=[r[6] for r in rows if r[6]],
                           **({"playerOrganization": names.get("player")} if "player" in by or "player" in foes else {}),
                           start=rows[0][0], ships=total, stations=0, credits=credits, byOwner=values,
                           attackers=foes, attacker=foe if share * 2 > total else None,
                           lossesByOwner={f: {"ships": n, "stations": 0} for f, n in by.items()}))


def _toll(side):
    parts = [battle.count(side[k], k[:-1]) for k in ("ships", "stations") if side[k]]
    return battle.listing(parts) if parts else "no ships or stations"


def _crews(db, run, end):
    """The ledger has no crew. Read it from the original loss when that is still on record."""
    def crew(row):
        for source, limit in collection.sources(db, run, end):
            found = db.execute("""SELECT json_extract(after_value,'$.crew') FROM events WHERE run=? AND kind='loss'
                AND subject=? AND game_time=? AND game_time<=?""", (source, row["code"], row["time"], limit)).fetchone()
            if found:
                return found[0]
    return crew


def _dispatch(rows, pair, names, topic, stamp, crews=lambda row: None):
    """Count each loss once. Sector narratives and the chart use the same ledger rows."""
    unique = {}
    for i, r in enumerate(rows):
        unique.setdefault(r["code"] or i, dict(r))
    rows = list(unique.values())
    sides = {f: _side() for f in pair}
    locations = {}
    for r in rows:
        if r.get("duty") == "civilian":
            r["civil"] = True
        counted = [r[k] for k in ("asset", "size", "civil", "credits")]
        _count(sides[r["owner"]], *counted)
        place = locations.setdefault(r["sector"], dict(start=r["time"], sides={}, credits=0))
        place["end"] = r["time"]
        place["credits"] += r["credits"]
        _count(place["sides"].setdefault(r["owner"], _side()), *counted)
    sectors = sorted((s for s in locations if s != UNKNOWN), key=lambda s: -locations[s]["credits"])
    evidence, notes, details = {}, [], []
    title, body, angle = angles.war(rows, pair, sides, {s: locations[s] for s in sectors}, crews, WAR_WINDOW, names, evidence, details)
    for sector, place in sorted(locations.items(), key=lambda kv: -kv[1]["credits"]):
        where = sector if sector != UNKNOWN else "unidentified space"
        parts = [f"{prose_name(f, names)} lost {_toll(side)}" for f, side in place["sides"].items()]
        notes.append(f"In {where}, {battle.listing(parts)}.")
    first, last = rows[0]["time"], rows[-1]["time"]
    return dict(tag="War", location=sectors[0] if sectors else UNKNOWN, time=stamp, title=title,
                body=body, notes=notes + details, channels=[f for f in pair if f in names],
                facts=dict(topic=topic, angle=angle, **evidence, credits=sum(s["credits"] for s in sides.values()),
                           unpriced=sum(s["unpriced"] for s in sides.values()), sides=sides, sectors=sectors,
                           **({"playerOrganization": names.get("player")} if "player" in pair else {}),
                           breakdown=locations, start=first, lastContact=last, minutes=round((last-first)/60)))


def balance(db, run, end, names, refresh_only=False):
    """Open at most one new war story every five minutes. Revise existing ones with new evidence."""
    active = {}
    for key, raw in db.execute("""SELECT id, original FROM edition_articles WHERE run=?
            AND json_extract(original,'$.tag')='War' AND json_extract(original,'$.time') BETWEEN ? AND ?
            ORDER BY json_extract(original,'$.time'), id""", (run, end - WAR_WINDOW, end)):
        old = json.loads(raw)
        active[old["facts"]["topic"]] = key, old
    opening = not refresh_only and end % 300 == 0
    if not active and not opening:
        return
    for front in footing(db, run, end - WAR_WINDOW, end)["fronts"]:
        pair = sorted(front["sides"])
        topic = "war/" + "/".join(pair)
        prior, old = active.get(topic, (None, None))
        if not old:
            lost, won = sorted(front["sides"].values(), key=lambda s: -s["credits"])
            if (not opening or lost["credits"] < WAR_CREDITS or lost["credits"] < 3 * won["credits"]
                    or lost["ships"] < 5 or lost["unpriced"] or won["unpriced"] or len(front["sectors"]) < 2):
                continue
            opening = False
        def losses_at(stamp):
            return db.execute("""SELECT time, owner, sector, asset, size, civil, credits, code, label, model, duty FROM war_log
            WHERE run=? AND time>? AND time<=? AND ((owner=? AND other=?) OR (owner=? AND other=?))
            ORDER BY time, code""", (run, stamp - WAR_WINDOW, stamp, *pair, *reversed(pair))).fetchall()
        rows = losses_at(end)
        stamp = end
        if old:
            previous = old["facts"]
            if "lastContact" in previous and rows[-1][0] <= previous["lastContact"]:
                continue
            # A restart should reproduce the last completed update, not date every story now.
            stamp = max(old["time"], min(end, (rows[-1][0] // 60 + 1) * 60))
            if stamp != end:
                rows = losses_at(stamp)
            if "lastContact" not in previous:
                # Never shrink a legacy story just because the original ledger was pruned.
                original = losses_at(old["time"])
                if any(sum(r[3] == "ship" for r in original if r[1] == f) < s["ships"]
                       for f, s in previous["sides"].items()):
                    continue
        yield _own(db, run, prior), _dispatch(rows, pair, names, topic, stamp, _crews(db, run, stamp))


def join_reports(db, run, news):
    """Fold only dispatches fully accounted for by the two parties' loss ledger."""
    wars = [n for n in news if n["tag"] == "War" and n.get("facts", {}).get("breakdown")]
    if not wars:
        return news
    joined = []
    for item in news:
        facts = item.get("facts", {})
        if item["tag"] not in ("Losses", "Battle") or not facts.get("byOwner"):
            joined.append(item)
            continue
        for report in wars:
            summary = report["facts"]
            pair = sorted(summary["sides"])
            if (item["location"] not in summary["sectors"] or item["time"] < summary["start"]
                    or not set(facts["byOwner"]).issubset(pair)
                    or "start" not in facts or "lastContact" not in facts):
                continue
            rows = db.execute("""SELECT time,owner,asset,credits FROM war_log WHERE run=? AND sector=?
                AND time BETWEEN ? AND ? AND ((owner=? AND other=?) OR (owner=? AND other=?))""",
                (run, item["location"], facts["start"], facts["lastContact"], *pair, *reversed(pair))).fetchall()
            values = {}
            for _, f, _, credits in rows:
                values[f] = values.get(f, 0) + credits
            if (values != facts["byOwner"] or any(t < summary["start"] or t > summary["lastContact"] for t, *_ in rows)
                    or any(sum(r[2] == k for r in rows) != facts.get(k+"s", 0) for k in ("ship", "station"))):
                continue
            # A third party can take fire without losing anything. Keep that
            # reporting independent, but rank these same losses only once.
            if (facts.get("linked") or set(facts.get("factions", ())) != set(pair)
                    or not set(item["channels"]).issubset(pair)):
                item["coveredByWar"] = report["id"]
                joined.append(item)
            else:
                report.setdefault("dispatches", []).append(item)
            break
        else:
            joined.append(item)
    return joined


def advance(db, run, end, names):
    yield from trade(db, run, end, names)
    yield from balance(db, run, end, names)
    db.execute("DELETE FROM war_log WHERE run=? AND time<?", (run, end - DAY))
