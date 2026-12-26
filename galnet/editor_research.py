"""Live GalNet research. Every call gets a new read-only connection to the same save."""
from collections import Counter
from contextlib import closing
import json
import logging
import math
import re
import sqlite3
import time
import zlib

if __package__:
    from . import collection, industry, newsroom, voice, editor_evidence, editor_timeline
else:
    import collection, industry, newsroom, voice, editor_evidence, editor_timeline


LOG = logging.getLogger("frontpage")
MAX_ROWS = 80
MAX_BYTES = 14000

# name -> base table, clock, fields, extra constraints. These are virtual projections,
# never copies. No articles, unfiltered event payloads, save paths or checkpoint frames.
VIEWS = {
    "losses": ("war_log", "time",
               "time,sector,owner,other AS killer,asset,code,model,ship_class(model) AS ship_class,size,civil,credits,cargo,duty", ""),
    "launches": ("ship_launch", "time", "time,owner,yard,size,model,ship_class(model) AS ship_class,code,sector,credits", ""),
    "trade": ("trade_sale", "time", "time,seller,buyer,ware,units,credits", ""),
    "trade_gaps": ("trade_gap", "time", "time", ""),
    "ownership": ("sector_owners", "seen", "sector,owner,seen", ""),
    "transfers": ("events", "game_time", """game_time AS time,json_extract(after_value,'$.sector') AS sector,
        json_extract(after_value,'$.previous') AS previous,json_extract(after_value,'$.current') AS owner""",
                  "kind='control'"),
    "diplomacy": ("events", "game_time", """game_time AS time,subject AS pair,
        json_extract(before_value,'$') AS previous,json_extract(after_value,'$') AS status""", "kind='diplomacy'"),
    "scores": ("relation_scores", "stamp", "stamp AS time,pair,score", ""),
    "invasions": ("invasion_log", "time", "time,faction,sector,phase,reason,expedition,timed", ""),
    "shortages": ("stock_latest", "seen", """seen,station,ware,json_extract(reading,'$.owner') AS operator,
        json_extract(reading,'$.sector') AS sector,json_extract(reading,'$.uncovered') AS missing,
        json_extract(reading,'$.incoming') AS incoming,json_extract(reading,'$.credits') AS credits""",
                  "json_extract(reading,'$.active')=1"),
    "economy": ("economic_history", "bucket", """bucket AS time,period,region,ware,
        json_extract(sample,'$.uncovered') AS missing,json_extract(sample,'$.credits') AS credits,
        json_extract(sample,'$.stations') AS stations""", ""),
    "surveys": ("collection_history", "finished", "kind,started,finished", "kind IN ('fleet','factories','resources')"),
}
INHERITED = {"launches", "trade", "trade_gaps", "surveys", "economy", "diplomacy", "transfers"}
FUNCTIONS = frozenset("abs avg coalesce count glob ifnull instr length like lower ltrim max min nullif "
                      "replace round rtrim substr substring sum total trim typeof upper json_extract".split())


def tool(name, description, properties, required=()):
    return dict(name=name, description=description, annotations=dict(readOnlyHint=True, destructiveHint=False),
                inputSchema=dict(type="object", properties=properties, required=list(required), additionalProperties=False))


def columns(fields):
    return ",".join(part.strip().split()[-1] for part in re.split(r",\s*(?!')", fields))


SCHEMA = "\n".join(f"{name}({columns(fields)})" for name, (_, _, fields, _) in VIEWS.items())
TOOLS = [
    tool("story_losses", "All confirmed losses in this story grouped by victim, killer and model. "
         "Use for exact hull counts. Optionally break down by sector. Follow next_offset if present.",
         dict(by_sector=dict(type="boolean"), offset=dict(type="integer", minimum=0))),
    tool("timeline", """Check chronology within this loss report. With no arguments show the full period.
Pick ONE anchor: first_code and optional last_code from rapid_losses or query, OR exact model,
owner ID and/or sector (first to last match), OR start and end in game seconds. Returns totals before,
during and strictly after the selected interval, including other losses in the same report.
For a War, counts cover both factions across all reported sectors. Consecutive kills are within
this scope only. Ordered events cover the selected interval. Page with offset.""",
         dict(first_code=dict(type="string"), last_code=dict(type="string"), model=dict(type="string"),
              owner=dict(type="string"), sector=dict(type="string"), start=dict(type="number"),
              end=dict(type="number"), offset=dict(type="integer", minimum=0))),
    tool("query", """Run a read-only SQLite SELECT on live GalNet data. Use joins, subqueries, aggregates,
GROUP BY, ORDER BY and LIMIT/OFFSET. No WITH, PRAGMA or multiple statements. Up to 80 rows per call.
Times are game seconds. Factions are lowercase IDs. Credits are estimates. Each loss is one asset.
Select code, model and ship_class together for ship identities. Use transfers for changes of control.
Launch owner receives the ship, yard builds it. Trade uses average prices and may have gaps.
Economy periods 300/3600 overlap. Regions are territory/<owner>, operators/<id> or sector/<name>.
Pairs are a/b. Diplomacy A ally, N neutral, E enemy, W hostile. Invasion orders are not outcomes.
History is retained partially. Consult surveys for coverage. Tables:
""" + SCHEMA, dict(sql=dict(type="string", maxLength=4000)), ["sql"]),
    tool("survey", """Latest completed fleet, factory or resource survey, optionally at/before a game second.
Use faction ID to inspect its production or industrial inputs. Fleet totals by size cover combat ships only.
Optionally restrict fleet counts to a sector. For a fleet trend give faction and since (game seconds)
to see up to 32 observations through at. Changes in presence cannot establish individual arrivals.
Docked coverage must agree for comparisons.
Resources are hourly rates in ware units. Missing readings are unknown, not zero.""",
         dict(kind=dict(type="string", enum=["fleet", "factories", "resources"]), faction=dict(type="string"),
              sector=dict(type="string"), at=dict(type="number", minimum=0),
              since=dict(type="number", minimum=0)), ["kind"]),
]


class InvalidQuery(ValueError):
    pass


def page(rows, offset=0):
    result = []
    size = 0
    for row in rows:
        n = len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode())
        if n > MAX_BYTES:
            raise InvalidQuery("Row too large. Select fewer columns.")
        if len(result) >= MAX_ROWS or size + n > MAX_BYTES:
            return dict(rows=result, truncated=True, next_offset=offset+len(result))
        result.append(row)
        size += n
    return dict(rows=result, truncated=False)


def _views(db, run, now):
    db.create_function("ship_class", 1, editor_evidence.ship_class, deterministic=True)
    # Views cannot take placeholders. Quote only database-owned run IDs and timestamps.
    # A VALUES join keeps even hundreds of load boundaries out of the expression-depth limit.
    sources = [tuple(db.execute("SELECT quote(?),quote(?)", pair).fetchone())
               for pair in collection.sources(db, run, now)]
    timeline = ",".join(f"({sid},{cutoff})" for sid, cutoff in sources)
    sid, cutoff = sources[0]
    for name, (table, clock, fields, extra) in VIEWS.items():
        source = f"main.{table}"
        where = f"run={sid} AND {clock}<={cutoff}"
        if name in INHERITED and len(sources) > 1:
            source += f" JOIN (VALUES {timeline}) ON run=column1"
            where = f"{clock}<=column2"
        if extra:
            where = f"({where}) AND {extra}"
        db.execute(f"CREATE TEMP VIEW {name} AS SELECT {fields} FROM {source} WHERE {where}")


def query(db, run, now, sql, sensitive):
    if (not isinstance(sql, str) or not 1 <= len(sql) <= 4000 or not re.match(r"\s*select\b", sql, re.I)
            or re.search(r"\bwith\b", sql, re.I | re.ASCII) or "\0" in sql):
        raise InvalidQuery("Use one SELECT. Use subqueries instead of WITH.")

    # A CTE can imitate a view name in the authorizer's source argument. Never allow WITH.
    # The authorizer also denies independent reads of base tables, schema, PRAGMAs, writes,
    # attachment, user-defined functions, virtual tables and extension loading.
    def authorize(action, table, field, schema, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and field.lower() in FUNCTIONS:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and field == "ship_class" and source in ("losses", "launches"):
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if table == "invasions" or source == "invasions":
                sensitive.add("invasions")
            if schema == "temp" and table in VIEWS:
                return sqlite3.SQLITE_OK
            if schema == "main" and source in VIEWS and table == VIEWS[source][0]:
                return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    _views(db, run, now)
    db.execute("PRAGMA query_only=ON")
    for setting, value in ((sqlite3.SQLITE_LIMIT_LENGTH, 131072), (sqlite3.SQLITE_LIMIT_ATTACHED, 0),
                           (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 36), (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 5),
                           (sqlite3.SQLITE_LIMIT_COLUMN, 40), (sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 128),
                           (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0), (sqlite3.SQLITE_LIMIT_VDBE_OP, 20000)):
        db.setlimit(setting, value)
    db.set_authorizer(authorize)
    cur = db.execute(sql)
    result = page(list(row) for row in cur)
    result["columns"] = [col[0] for col in cur.description]
    return result


def survey(db, run, now, args):
    kind, faction, sector = (args.get(k) for k in ("kind", "faction", "sector"))
    at = args.get("at", now)
    if (kind not in ("fleet", "factories", "resources") or type(at) not in (int, float)
            or not math.isfinite(at) or at < 0 or sector is not None and kind != "fleet"
            or any(v is not None and not isinstance(v, str) for v in (sector, faction))):
        raise InvalidQuery("Specify fleet, factories or resources and an optional game second.")
    if "since" in args:
        since = args["since"]
        if (kind != "fleet" or not faction or type(since) not in (float, int)
                or not math.isfinite(since) or not 0 <= since <= min(at, now)):
            raise InvalidQuery("For a fleet trend give a faction ID and a valid since time.")
        return fleet_history(db, run, since, min(at, now), faction, sector)
    point = next(collection.history(db, run, kind, 0, min(at, now)), None)
    if not point or not point["data"]:
        raise InvalidQuery("No complete survey available for that time.")
    data = point.pop("data")
    if kind == "fleet":
        point.update(fleet_counts(data, faction, sector))
    elif kind == "factories":
        lines = {}
        for owner, row in data.items():
            if faction and owner != faction:
                continue
            total = Counter()
            for product, counts in row["products"].items():
                total.update(dict(zip(collection.STATES, counts["counts"])))
                if faction:
                    lines[product] = dict(zip(collection.STATES, counts["counts"]), missing=counts["missing"])
            point.setdefault("production_lines", {})[owner] = dict(total, sites=row["sites"])
        if faction:
            point["products"] = lines
    else:
        point["hourly"] = {owner: dict(zip(industry.WARES, row["values"][:-1]), energy_generated=row["values"][-1],
                                        skipped=row.get("skipped")) for owner, row in data["owners"].items()
                           if not faction or owner == faction}
    return point


def fleet_counts(data, faction, sector):
    local = [s for s in data.values() if not sector or s["name"] == sector]
    if not local:
        raise InvalidQuery("No survey for that sector.")
    ships = Counter()
    for s in local:
        for key, count in s["counts"].items():
            owner, size, role = key.split("/")
            if role == "fight" and (not faction or owner == faction):
                ships[owner, size] += count
    counts = {owner: {size: ships[owner, size] for size in collection.SIZES}
              for owner in sorted({who for who, _ in ships})}
    return dict(includes_docked=all(s.get("docked", False) for s in local), combat_ships=counts,
                observed_at=local[0].get("time") if sector else None)


def fleet_history(db, run, since, at, faction, sector):
    points = []
    truncated = False
    for point in collection.history(db, run, "fleet", since, at):
        if len(points) == 32:
            truncated = True
            break
        try:
            counts = fleet_counts(point["data"], faction, sector)
        except InvalidQuery:
            continue
        t = counts["observed_at"] if sector else point["finished"]
        if t is None or not since <= t <= at:
            continue
        sizes = counts["combat_ships"].get(faction, {})
        points.append(dict(time=t, finished=point["finished"], combat_ships=sum(sizes.values()),
                           by_size=sizes, includes_docked=counts["includes_docked"]))
    if not points:
        raise InvalidQuery("No completed fleet surveys in this interval.")
    return dict(faction=faction, sector=sector, observations=sorted(points, key=lambda p: p["time"]),
                earlier_omitted=truncated, comparable_coverage=len({p["includes_docked"] for p in points}) == 1)


def breakdown(db, run, item, args, *, chronology=False):
    offset, sectors = args.get("offset", 0), args.get("by_sector", False)
    if type(offset) is not int or offset < 0 or type(sectors) is not bool:
        raise InvalidQuery("Use a nonnegative offset and boolean by_sector.")
    if item["tag"] not in ("Losses", "Battle", "Trade", "Shipping", "War", "Contest"):
        raise InvalidQuery("This is not a loss report. Use query for historical data.")
    rows = editor_evidence.loss_rows(db, run, item)
    if rows is None:
        raise InvalidQuery("Live records no longer reconcile with this report. Use the original totals only.")
    if chronology:
        result = editor_timeline.timeline(item, rows, args)
        events = [editor_timeline.event(r) for r in rows
                  if result["window_start"] <= r["time"] <= result["window_end"]]
        result["events"] = events[offset:offset+20]
        if offset+20 < len(events):
            result["next_offset"] = offset+20
        return result
    counts = Counter()
    credits = Counter()
    for r in rows:
        group = (r["owner"], r["other"], r["asset"], r["model"]) + ((r["sector"],) if sectors else ())
        counts[group] += 1
        credits[group] += r["credits"]
    fields = ["owner", "killer", "asset", "model"] + (["sector"] if sectors else [])
    result = page(([*key, editor_evidence.ship_class(key[3]) if key[2] == "ship" else None, n, credits[key]]
                   for key, n in counts.most_common()[offset:]), offset)
    result.update(columns=fields+["ship_class", "count", "estimated_credits"], total_assets=len(rows))
    return result


class Research:
    tools = TOOLS

    def __init__(self, path, run, item, cancelled):
        self.path, self.run, self.item, self.cancelled = path, run, item, cancelled
        self.trace = []
        self.sensitive = set()
        self.changed_run = False

    def context(self):
        f = self.item["facts"]
        names = {**voice.OTHER_NAMES, **newsroom.report_names({})}
        return dict(story_start=f.get("start"), story_end=self.item["time"], faction_ids=names,
                    clock="Game seconds. Queries see live history. Separate later events from this story.")

    def _read(self, name, args):
        if self.cancelled.is_set() or self.changed_run:
            raise InvalidQuery("Report expired.")
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True, timeout=.2, cached_statements=0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            run, now = db.execute("SELECT run,json_extract(frame,'$.time') FROM checkpoint").fetchone()
            if run != self.run:
                self.changed_run = True
                raise InvalidQuery("Save changed. Stop research.")
            deadline = time.monotonic() + .45
            db.set_progress_handler(lambda: self.cancelled.is_set() or time.monotonic() > deadline, 2000)
            if name == "query":
                data = query(db, run, now, args.get("sql"), self.sensitive)
            elif name == "survey":
                if args.get("kind") == "fleet":
                    self.sensitive.add("fleet")
                data = survey(db, run, now, args)
            else:
                data = breakdown(db, run, self.item, args, chronology=name == "timeline")
            return dict(game_time=now, **data)

    def call(self, name, args):
        started = time.monotonic()
        spec = next((t["inputSchema"] for t in TOOLS if t["name"] == name), None)
        if not spec or not isinstance(args, dict) or set(args)-spec["properties"].keys():
            return {"error": "Unknown tool or argument"}, True
        failed = True
        try:
            result = self._read(name, args)
            if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode()) > MAX_BYTES+1024:
                raise InvalidQuery("Result too large. Narrow the query.")
            failed = False
        except (InvalidQuery, editor_timeline.InvalidWindow) as exc:
            result = {"error": str(exc)}
        except sqlite3.Error as exc:
            result = {"error": str(exc)[:160] if isinstance(exc, sqlite3.OperationalError) and
                      str(exc).startswith(("no such column:", "no such table:", "ambiguous column name:"))
                      else "Query refused, interrupted or unavailable. Use a smaller read-only lookup."}
        except (KeyError, TypeError, ValueError, OverflowError, MemoryError, RecursionError, zlib.error):
            result = {"error": "Lookup unavailable."}
        elapsed = round((time.monotonic() - started)*1000, 2)
        self.trace.append(dict(tool=name, arguments=args, result=result, failed=failed, elapsed_ms=elapsed))
        LOG.info("Research story=%s tool=%s ok=%s elapsed_ms=%.2f", self.item["id"], name, int(not failed), elapsed)
        return result, failed
