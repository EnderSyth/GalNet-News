"""Bounded 1.11 surveys, independent of the news and combat replay queue."""
import json
import re
import struct
import zlib

SLOTS, STRIDE = 2048, 1024
HEADER = struct.Struct("<IIdQ40s")
SIZES = ("s", "m", "l", "xl")
ROLES = ("fight", "trade", "mine", "build", "salvage", "auxiliary", "other")
PHASES = ("prepare_for_invasion", "beachhead", "retreat", "handoff")
DAY = 86400


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS collection_history (
            run TEXT, kind TEXT, bucket INTEGER, started REAL, finished REAL, payload BLOB,
            PRIMARY KEY(run,kind,bucket));
        CREATE TABLE IF NOT EXISTS invasion_survey (
            run TEXT, time REAL, sector TEXT, priority INTEGER, counts TEXT,
            PRIMARY KEY(run,time,sector));
        CREATE TABLE IF NOT EXISTS ship_launch (
            run TEXT, time REAL, code TEXT, owner TEXT, yard TEXT, size TEXT, credits INTEGER,
            model TEXT, sector TEXT, PRIMARY KEY(run,code));
        CREATE INDEX IF NOT EXISTS launch_time ON ship_launch(run,time);
        CREATE TABLE IF NOT EXISTS collection_saves (fingerprint TEXT PRIMARY KEY, ranges TEXT);
        CREATE TABLE IF NOT EXISTS collection_parents (run TEXT PRIMARY KEY, ranges TEXT);
    """)


def sources(db, run, end):
    """Each earlier run stops at its own load boundary, including when it has no measurements."""
    yield run, end
    row = db.execute("SELECT ranges FROM collection_parents WHERE run=?", (run,)).fetchone()
    if row:
        for parent, cutoff in json.loads(row[0]):
            yield parent, min(end, cutoff)


def _unpack(blob):
    """Earlier test builds could see every sector but fail to group any hulls. Those surveys hold nothing."""
    data = json.loads(zlib.decompress(blob))
    return data if len(data) < 2 or any(s["counts"] for s in data.values()) else None


def surveys(db, run, start, end):
    """When each fleet survey ended and the run that made it, oldest first. Unpacking them is left to the caller."""
    return sorted((finished, source) for source, cutoff in sources(db, run, end) for finished, in db.execute(
        "SELECT finished FROM collection_history WHERE run=? AND kind='fleet' AND finished BETWEEN ? AND ?", (source, start, cutoff)))


def survey(db, run, finished):
    row = db.execute("SELECT payload FROM collection_history WHERE run=? AND kind='fleet' AND finished=?", (run, finished)).fetchone()
    return row and _unpack(row[0])


def history(db, run, kind, start, end):
    """Newest first. Never use a partially recorded interval from after a save."""
    for source, cutoff in sources(db, run, end):
        if cutoff < start:
            break
        if kind in ("fleet", "forces"):
            for first, last, blob in db.execute("""SELECT started,finished,payload FROM collection_history
                    WHERE run=? AND kind=? AND finished BETWEEN ? AND ? ORDER BY bucket DESC""",
                    (source, kind, start, cutoff)):
                data = _unpack(blob) if kind == "fleet" else json.loads(zlib.decompress(blob))
                if data is not None:
                    yield dict(started=first, finished=last, data=data)
        elif kind == "ship_launch":
            for row in db.execute("SELECT * FROM ship_launch WHERE run=? AND time BETWEEN ? AND ? ORDER BY time DESC",
                                  (source, start, cutoff)):
                yield dict(row)
        else:
            raise ValueError("unknown collection")


def remember(db, run, fingerprint, stamp):
    # Store boundaries only. Never copy launch or census histories into saves.
    ranges = [r for r in sources(db, run, stamp) if r[1] >= stamp - 7 * DAY][:500]
    db.execute("INSERT OR IGNORE INTO collection_saves VALUES(?,?)", (fingerprint, json.dumps(ranges)))


def restore(db, run, fingerprint, stamp):
    return db.execute("""INSERT OR IGNORE INTO collection_parents
        SELECT ?, ranges FROM collection_saves JOIN save_editions USING(fingerprint)
        WHERE fingerprint=? AND game_time=? AND json_extract(ranges,'$[0][0]')!=?""",
        (run, fingerprint, stamp, run)).rowcount > 0


def prune(db, run):
    # Hard row limits also cover abandoned timelines. Never reuse another run's samples.
    db.execute("DELETE FROM collection_saves WHERE fingerprint NOT IN (SELECT fingerprint FROM save_editions)")
    for table, limit, clock, age in (("collection_history", 6000, "finished", DAY),
                                     ("invasion_survey", 4096, "time", DAY),
                                     ("ship_launch", 150000, "time", 7 * DAY)):
        if run:
            db.execute(f"DELETE FROM {table} WHERE run=? AND {clock}<(SELECT max({clock}) FROM {table} WHERE run=?) - ?",
                       (run, run, age))
        db.execute(f"DELETE FROM {table} WHERE rowid <= (SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 1 OFFSET ?)",
                   (limit,))


def valid(header):
    return (isinstance(header, dict) and header.get("available") is True and
            type(header.get("through")) is int and 0 <= header["through"] < 2**63)


def read(page, session, after, through, clock):
    """Yield a gap for overwritten, torn, foreign or malformed slots, never partial data."""
    for seq in range(max(after + 1, through - SLOTS + 1), through + 1):
        off = ((seq - 1) % SLOTS) * STRIDE
        rev, length, stamp, number, tag = HEADER.unpack_from(page, off)
        if (not rev or rev & 1 or number != seq or not 0 < length <= STRIDE - HEADER.size
                or not 0 <= stamp <= clock or tag.rstrip(b"\0") != session.encode()):
            yield None
            continue
        try:
            message = page[off + HEADER.size:off + HEADER.size + length].decode()
        except UnicodeDecodeError:
            yield None
            continue
        yield (stamp, message) if struct.unpack_from("<I", page, off)[0] == rev else None


def _id(text):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,160}", text):
        raise ValueError("invalid identifier")
    return text


def _name(text):
    if not text.strip() or len(text) > 512:
        raise ValueError("invalid name")
    return text


def _number(text, optional=False):
    n = float(text)
    if optional and n == -1:
        return None
    if not 0 <= n < 2**53:
        raise ValueError("invalid measurement")
    return n


def _count(text, limit=1_000_000):
    n = _number(text)
    if not n.is_integer() or n > limit:
        raise ValueError("invalid count")
    return int(n)


def _store(db, run, kind, start, end, rows):
    interval = 300 if kind == "fleet" else 60
    data = zlib.compress(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode(), 1)
    db.execute("INSERT OR REPLACE INTO collection_history VALUES(?,?,?,?,?,?)",
               (run, kind, int(end // interval) * interval, start, end, data))


class Collector:
    """Keep only work in progress in memory. Restarting mid-scan waits for a full pass."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.fleet = self.forces = None
        self.local = None
        self.docked = False
        self.remaining = 0

    def consume(self, db, run, frame, previous, rows, targets=()):
        info = frame["collection"] = {k: frame["collection"][k] for k in ("available", "through")}
        old = previous.get("collection", {}) if previous else {}
        if not valid(old):
            old = {}
            self.reset()
        for field in ("fleetTime", "fleetShips", "fleetSectors", "forceTime", "attacks", "defences", "localTime"):
            if field in old:
                info[field] = old[field]
        for field in ("launches", "missed", "invalid"):
            info[field] = old.get(field, 0)
        skipped = info["through"] - old.get("through", 0) - len(rows)
        if skipped:
            self.reset()
            info["missed"] = old.get("missed", 0) + max(0, skipped)
        for row in rows:
            if row is None:
                self.reset()
                info["missed"] = info.get("missed", 0) + 1
                continue
            stamp, message = row
            try:
                self._record(db, run, info, stamp, message, targets)
            except (ValueError, OverflowError):
                self.reset()
                info["invalid"] = info.get("invalid", 0) + 1

    def _record(self, db, run, info, stamp, message, targets):
        kind, _, data = message.partition("|")
        if kind == "launch":
            code, owner, yard, size, credits, model, sector = data.split("|", 6)
            if size not in SIZES:
                raise ValueError("unknown hull class")
            result = db.execute("INSERT OR IGNORE INTO ship_launch VALUES(?,?,?,?,?,?,?,?,?)",
                (run, stamp, _id(code), _id(owner), _id(yard), size, int(_number(credits)), _id(model), _name(sector)))
            info["launches"] = info.get("launches", 0) + result.rowcount
        elif kind == "census":
            self.local = None
            # Since 1.15 a sweep also finds docked ships and says so. Earlier counts are lower and cannot be compared.
            total, _, scope = data.partition("|")
            self.expected, self.docked = _count(total, 4096), scope == "docked"
            self.fleet = {} if self.expected else None
            self.fleet_start, self.remaining, self.total = stamp, 0, 0
        elif kind in ("priority", "sector", "fleet"):
            # Each header and its groups are emitted together by the MD script.
            # Priority packets never enter the galaxy census, even mid-sweep.
            if kind != "fleet":
                macro, groups, name = data.split("|", 2)
                priority = kind == "priority"
                if self.remaining or not priority and self.fleet is not None and macro in self.fleet:
                    raise ValueError("incomplete or repeated sector")
                self.remaining = _count(groups, 4096)
                self.local = dict(name=_name(name), time=stamp, counts={}, **(dict(docked=True) if self.docked else {}))
                self.macro, self.priority = _id(macro), priority
            else:
                if self.local is None:
                    return  # Restart or sequence gap in the middle of a packet.
                owner, size, role, n = data.split("|")
                key = f"{_id(owner)}/{size}/{role}"
                counts = self.local["counts"]
                if not self.remaining or size not in SIZES or role not in ROLES or key in counts:
                    raise ValueError("bad fleet group")
                counts[key] = _count(n)
                self.remaining -= 1
            if self.remaining:
                return
            row, self.local = self.local, None
            if self.priority or row["name"] in targets:
                db.execute("INSERT OR REPLACE INTO invasion_survey VALUES(?,?,?,?,?)",
                           (run, row["time"], row["name"], int(self.priority), json.dumps(row["counts"])))
                info["localTime"] = row["time"]
            if self.priority or self.fleet is None:
                return
            self.fleet[self.macro] = row
            self.total += sum(row["counts"].values())
            if len(self.fleet) == self.expected:
                if self.expected > 1 and not self.total:
                    raise ValueError("no ship counts across the galaxy")
                _store(db, run, "fleet", self.fleet_start, stamp, self.fleet)
                info.update(fleetTime=stamp, fleetSectors=self.expected, fleetShips=self.total)
                self.fleet = None
        elif message == "forces|begin":
            self.forces = {"attacks": [], "defences": []}
            self.force_start = stamp
        elif message == "forces|end":
            if self.forces is not None:
                _store(db, run, "forces", self.force_start, stamp, self.forces)
                info.update(forceTime=stamp, attacks=len(self.forces["attacks"]), defences=len(self.forces["defences"]))
                self.forces = None
        elif kind in ("attack", "defend"):
            if self.forces is None:
                return
            if sum(map(len, self.forces.values())) >= 2048:
                raise ValueError("oversized survey")
            if kind == "attack":
                faction, phase, ships, strength, ready, desired, minimum, sector = data.split("|", 7)
                if phase not in PHASES:
                    raise ValueError("unknown phase")
                self.forces["attacks"].append(dict(faction=_id(faction), sector=_name(sector), phase=phase,
                    ships=_count(ships), strength=_number(strength, True), ready=_number(ready, True),
                    desired=_number(desired, True), minimum=_number(minimum, True), time=stamp))
            else:
                faction, against, ships, strength, desired, sector = data.split("|", 5)
                self.forces["defences"].append(dict(faction=_id(faction), against=_id(against),
                    sector=_name(sector), ships=_count(ships), strength=_number(strength, True),
                    desired=_number(desired, True), time=stamp))
        else:
            raise ValueError("unrecognized observation")
