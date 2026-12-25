"""Where civilian ships die, weighed against how many of them were there. Needs the 1.11 fleet census."""
from collections import defaultdict
from functools import lru_cache
import json

if __package__:
    from . import battle, collection, economy, gamedata, threats, war
    from .combat import UNKNOWN
else:
    import battle, collection, economy, gamedata, threats, war
    from combat import UNKNOWN

HOUR = 3600
ROLES = {"trade", "mine", "build", "salvage"}
# Companion downtime leaves holes between surveys. One survey speaks for at most this long.
HOLD = 600
# A single loss in an empty sector is not proof of a death trap. Every sector starts with
# this many ship-hours at the average rate, so a rating needs repeated losses to climb.
PRIOR = 10
# Below these, report the losses and leave the sector unrated.
MIN_COVERAGE, MIN_LOSSES = 900, 2


@lru_cache(4096)
def _civilian(group):
    """The ledger leaves out raiders' own traders, so leave them out here too."""
    owner, _, role = group.split("/")
    return role in ROLES and owner not in war.RAIDERS and owner not in war.NOBODY


def _civilians(data):
    """Civilian ships by sector name."""
    present = defaultdict(int)
    for sector in data.values():
        present[sector["name"]] += sum(n for group, n in sector["counts"].items() if _civilian(group))
    return present


def surveys(db, run, start, end):
    """Oldest first, as (started, finished, civilian ships by sector)."""
    found = [(s["started"], s["finished"], _civilians(s["data"]))
             for s in collection.history(db, run, "fleet", start - HOLD, end)]
    return sorted(found, key=lambda s: s[:2])


def exposure(samples, start, end):
    """Ship-hours by sector and the intervals they describe."""
    hours, spans = defaultdict(float), []
    for i, (began, finished, present) in enumerate(samples):
        following = samples[i + 1][0] if i + 1 < len(samples) else end
        low, high = max(start, began), min(end, following, finished + HOLD)
        if high <= low:
            continue
        spans.append((low, high))
        for sector, n in present.items():
            hours[sector] += n * (high - low) / HOUR
    return hours, spans


def ratings(rows, samples, start, end):
    """Compare each sector's loss rate with the whole galaxy's, over the surveyed time only."""
    hours, spans = exposure(samples, start, end)
    covered = sum(high - low for low, high in spans)
    seen = defaultdict(int)
    for row in rows:
        if any(low < row["time"] <= high for low, high in spans):
            seen[row["sector"]] += 1
    total, traffic = sum(seen.values()), sum(hours.values())
    average = total / traffic if traffic else 0
    ready = covered >= MIN_COVERAGE and average > 0
    sectors = {}
    for sector in {row["sector"] for row in rows} - {UNKNOWN}:
        place = sectors[sector] = dict(seen=seen[sector])
        if covered:
            place["present"] = round(hours[sector] / (covered / HOUR), 1)
        if ready and seen[sector] >= MIN_LOSSES:
            rate = (seen[sector] + PRIOR * average) / (hours[sector] + PRIOR)
            place["rating"] = round(rate / average, 1)
    return dict(sectors=sectors, covered=round(covered), since=spans[0][0] if spans else None,
                ships=round(traffic / (covered / HOUR)) if covered else None, ready=ready)


class Wares:
    """The ledger keeps what a cargo was worth. Only the original event names the ware.

    Any run will do. Code, owner and exact time must all match a ship already in the ledger,
    so an abandoned timeline cannot add one. Losses never change, so read each one only once."""

    def __init__(self):
        self.found, self.last = {}, 0
        self.start = self.end = None
        self.ahead = {}

    def _remember(self, code, raw):
        e = json.loads(raw)
        if e.get("cargo") and e.get("cargoCredits"):
            self.found[code, e["owner"], e["time"]] = e["cargo"], e.get("cargoAmount", 0)

    def read(self, db, start, end):
        # Keep only the widest visible window. A wider request can need evicted rows again.
        if self.start is not None and (start < self.start or end < self.end):
            self.found.clear()
            self.ahead.clear()
            self.last = 0
        elif start != self.start:
            self.found = {key: value for key, value in self.found.items() if key[2] > start}
        # An earlier playthrough can have lower row IDs but later game times. Keep just
        # its last time and use the event_time index as those losses enter the window.
        for source, until in list(self.ahead.items()):
            for code, raw in db.execute("""SELECT subject, after_value FROM events
                    WHERE run=? AND kind='loss' AND game_time>? AND game_time<=? AND id<=?""",
                    (source, max(start, self.end), end, self.last)):
                self._remember(code, raw)
            if until <= end:
                del self.ahead[source]
        for key, source, stamp, code, raw in db.execute("""SELECT id, run, game_time, subject, after_value FROM events
                WHERE id>? AND kind='loss' AND game_time>? ORDER BY id""", (self.last, start)):
            self.last = key
            if stamp > end:
                self.ahead[source] = max(stamp, self.ahead.get(source, 0))
            else:
                self._remember(code, raw)
        self.start, self.end = start, end
        return self.found


def _gaps(db, run, end):
    """Uncovered value by sector and ware."""
    gaps = defaultdict(lambda: defaultdict(int))
    for raw, in db.execute("SELECT reading FROM stock_latest WHERE run=? AND seen>=?", (run, end - economy.RAW)):
        e = json.loads(raw)
        if e.get("active") and e.get("credits"):
            gaps[e["sector"]][e["name"]] += e["credits"]
    return gaps


def _shortages(gaps, sectors):
    """The largest open shortages in each sector and one jump around it. Proximity is not proof of a cause."""
    found = {}
    for sector in sectors:
        nearby = defaultdict(int)
        for place in {sector, *gamedata.near(sector)}:
            for ware, credits in gaps.get(place, {}).items():
                nearby[ware] += credits
        if nearby:
            found[sector] = sorted(nearby.items(), key=lambda x: (-x[1], x[0]))[:3]
    return found


def shortage_line(db, run, end, sector):
    """What stations around a dangerous sector are missing. It never says that the attacks caused it."""
    short = _shortages(_gaps(db, run, end), [sector]).get(sector)
    return f"Stations within one jump are short of {battle.listing([ware for ware, _ in short])}." if short else ""


def losses(db, run, start, end):
    """The same ships as the Trade risk map: civilian, not a raider's own, destroyed by someone known."""
    return [dict(zip(("time", "code", "owner", "attacker", "sector", "credits", "cargo"), row))
            for row in db.execute("""SELECT time, code, owner, other, sector, credits, cargo FROM war_log
                WHERE run=? AND civil=1 AND time>? AND time<=? ORDER BY time""", (run, start, end))
            if war._trade_loss(row[2], row[3])]


def report(db, run, start, end, samples, wares, gaps):
    rows = losses(db, run, start, end)
    groups, cargo = {}, {}
    for row in rows:
        key = row["owner"], row["attacker"], row["sector"]
        group = groups.setdefault(key, dict(zip(("owner", "attacker", "sector"), key),
                                            count=0, credits=0, unpriced=0, laden=0, cargo=0))
        group["count"] += 1
        group["credits"] += row["credits"]
        group["unpriced"] += int(not row["credits"])
        if row["cargo"]:
            group["laden"] += 1
            group["cargo"] += row["cargo"]
            # A restored ledger can outlive the events behind it.
            ware, amount = wares.get((row["code"], row["owner"], row["time"]), (None, 0))
            load = cargo.setdefault((*key, ware), dict(zip(("owner", "attacker", "sector"), key),
                                                       ware=ware, ships=0, amount=0, credits=0))
            load["ships"] += 1
            load["amount"] += amount
            load["credits"] += row["cargo"]
    rated = ratings(rows, samples, start, end)
    first = db.execute("SELECT min(time) FROM war_log WHERE run=? AND time<=?", (run, end)).fetchone()[0]
    return dict(groups=list(groups.values()), cargo=list(cargo.values()), traffic=rated, first=first,
                shortages=_shortages(gaps, rated["sectors"]))


class Board:
    """Surveys arrive every few minutes and are slow to unpack, so keep them between refreshes."""

    def __init__(self):
        self.key, self.samples, self.latest = None, [], None
        self.run, self.wares = None, None

    def read(self, desk, ranges, stale=False):
        db, run, frame = desk.db, desk.run, desk.frame
        end = frame["time"]
        key = run, max(ranges), (frame.get("collection") or {}).get("fleetTime")
        if key != self.key:
            self.samples = surveys(db, run, end - max(ranges) * HOUR, end)
            self.latest = threats.latest(db, run, end)
            self.key = key
        if run != self.run:
            self.run, self.wares = run, Wares()
        wares, gaps = self.wares.read(db, end - max(ranges) * HOUR, end), _gaps(db, run, end)
        inventory = desk.assets if desk.inventory_ready else None
        return {hours: dict(report(db, run, end - hours * HOUR, end, self.samples, wares, gaps),
                            personal=threats.report(db, run, end - hours * HOUR, end, self.latest, desk.owners,
                                                    inventory, stale, frame.get("sector")))
                for hours in ranges}


def stories(pool, start, end):
    """Trade warnings and shipping news in range, including any that missed the front page."""
    return [dict(id=i["id"], title=i["title"], time=i["time"], tag=i["tag"], location=i.get("location"),
                 facts={k: v for k, v in i.get("facts", {}).items() if k in ("ships", "credits", "lossesByOwner", "attackers")})
            for i in pool if start <= i["time"] <= end and i["tag"] in ("Trade", "Shipping")]
