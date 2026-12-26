"""Build shortage evidence without mixing inventories from different surveys."""
import json

if __package__:
    from . import collection, economy, figures
else:
    import collection, economy, figures


def _legacy_snapshot(db, run, item):
    """Older articles saved totals only. Use the article's own branch and ancestors."""
    f, end = item["facts"], item["time"]
    source = db.execute("SELECT run, recorded FROM articles WHERE id=?", (item["id"],)).fetchone()
    if not source:
        return None
    original, published = source
    start = (end // 60 + 1) * 60 - economy.FRESH
    latest = {}
    reached = False
    for parent, cutoff in collection.sources(db, run, end):
        reached |= parent == original
        if not reached:
            continue  # An inherited article cannot use readings from a descendant.
        if cutoff < start:
            break
        for t, raw in db.execute("""SELECT game_time, after_value FROM events
                WHERE run=? AND kind='shortage' AND game_time BETWEEN ? AND ? AND recorded<=?
                  AND json_extract(after_value,'$.other')=?
                ORDER BY game_time DESC, id DESC""", (parent, start, cutoff, published, f["ware"])):
            e = json.loads(raw)
            # A newer clearance or owner change supersedes an old open need.
            # At an exact save boundary prefer the child run, visited first.
            old = latest.get(e["code"])
            if old is None or t > old["time"]:
                latest[e["code"]] = e
    active = [e for e in latest.values() if e.get("uncovered") and e.get("flagged", True)
              and economy.region(e) == f["region"]]
    if not active or max(e["time"] for e in active) != end:
        return None
    if any(f.get(k) != v for k, v in economy._sample(active).items()):
        return None  # Missing, compacted or stale records cannot explain these totals.
    return economy.station_snapshot(sorted(active, key=lambda e: -e["credits"]))


def _verified_sites(item, snapshot):
    if not snapshot:
        return []
    f = item["facts"]
    rows = snapshot["stationReadings"]
    rest = snapshot.get("remainingStations", {})
    if not rows or len({e["code"] for e in rows}) != len(rows):
        return []
    if len(rows) + rest.get("stations", 0) != f["stations"]:
        return []
    if any(sum(e[k] for e in rows) + rest.get(k, 0) != f[k] for k in economy.FIELDS):
        return []
    if any(e["owner"] not in f["operators"] or e["sector"] not in f["sectors"]
           or not item["time"] - economy.FRESH <= e["time"] <= item["time"]
           or e["uncovered"] <= 0 or e["uncovered"] != e["target"] - e["current"] - e["incoming"]
           for e in rows):
        return []
    return rows


def _units(d):
    return dict(wanted=d["target"], in_stock=d["current"], on_the_way=d["incoming"], missing=d["uncovered"])


def shortage_evidence(db, run, item, name):
    """Use exact units for all arithmetic. Only the estimated cost uses display precision."""
    f = item["facts"]
    out = dict(ware=f["wareName"], area=f["sectors"], operators=[name(o) for o in f["operators"]],
               stations_short=f["stations"], estimated_cost_of_missing_units=figures.money(f["credits"]))
    out.update({"units_" + k: v for k, v in _units(f).items()})
    if f.get("previousCredits"):
        before = dict(minutes_before_end=max(0, round((item["time"] - f["previousTime"]) / 60)),
                      stations_short=f["previousStations"],
                      estimated_cost_of_missing_units=figures.money(f["previousCredits"]))
        if "previousSectors" in f:
            before["sectors_short"] = f["previousSectors"]
        out["earlier_reading"] = before
    snapshot = f if "stationReadings" in f else _legacy_snapshot(db, run, item)
    rows = _verified_sites(item, snapshot)
    if rows:
        out["largest_station_shortfalls"] = [
            dict(station=e.get("stationName") or e["code"], operator=name(e["owner"]), sector=e["sector"], **_units(e))
            for e in rows]
        if rest := snapshot.get("remainingStations"):
            out["other_stations_combined"] = dict(stations=rest["stations"], **_units(rest))
    return out
