"""Industrial inputs on the active save timeline. No cross-ware price score."""
from collections import defaultdict
import re

if __package__:
    from . import collection
else:
    import collection

WARES = ("energycells", "ore", "silicon", "ice", "hydrogen", "helium", "methane", "scrapmetal")
VOLUMES = (1, 10, 10, 8, 6, 6, 6, 10)  # X4 9.00 defaults when GetWareData isn't available.
AGE = 600
HOUR = 3600

# A small streaming reader for the portion of an X4 save the companion is
# already decompressing for news. Never keep names, IDs or the universe tree.
COMPONENT = re.compile(rb'<component class="(station|production|sector)"')
PRODUCT = re.compile(rb'<(?:queue|item) ware="([\w.-]{1,100})"')
INPUT = re.compile(rb'<ware ware="([\w.-]{1,100})"')
OWNER = re.compile(rb' owner="([\w.-]{1,80})"')


class Factories:
    """Read station production records from X4's save stream before the logbook.

    Match only station and production components instead of parsing hundreds of
    thousands of unrelated children. A module must belong to this station's
    construction sequence. Keep at most a bounded prefix of a split record.
    """
    def __init__(self):
        self.tail = b""
        self.owner = None
        self.owners = {}
        self.site = False
        self.entries = set()
        self.reading = False

    def _sequence(self, block):
        if self.reading:
            seq, end, _ = block.partition(b"</construction>")
            self.entries.update(re.findall(rb'<entry id="(\[0x[0-9a-fA-F]+\])" index=', seq))
            if end:
                self.reading = False

    def feed(self, chunk):
        buf = self.tail + chunk
        pos = 0
        for match in COMPONENT.finditer(buf):
            if self.reading:
                self._sequence(buf[pos:match.start()])
            pos = match.start()
            end = buf.find(b">", pos, pos + 8192)
            if end < 0 and len(buf)-pos < 8192:
                self.tail = buf[pos:]
                return
            tag = buf[pos:end+1]
            if match[1] != b"production":
                owner = OWNER.search(tag) if match[1] == b"station" else None
                self.owner = owner[1].decode("ascii") if owner and owner[1] != b"ownerless" else None
                self.site = False
                self.entries.clear()
                self.reading = bool(self.owner)
                pos = max(pos, end + 1)
            elif self.owner and b' state="wreck"' not in tag and b' state="construction"' not in tag:
                module = re.search(rb' construction="([^"]+)"', tag)
                if not module or module[1] not in self.entries:
                    continue
                stop = buf.find(b"</production>", end, end + 16384)
                child = buf.find(b"<connections", end, end + 16384)
                close = buf.find(b"</component>", end, end + 16384)
                if stop < 0 and child < 0 and close < 0 and len(buf)-end < 16384:
                    self.tail = buf[pos:]
                    return
                if stop >= 0 and (child < 0 or child > stop) and (close < 0 or close > stop):
                    self.module(buf[end:stop], tag)
                    pos = stop
        keep = max(pos, len(buf)-96)
        self._sequence(buf[pos:])
        self.tail = buf[keep:]

    def module(self, block, tag):
        start = block.find(b"<production ")
        if start < 0:
            return
        header = block[start:block.find(b">", start)]
        products = PRODUCT.findall(block, start)
        if not products:
            return
        if len(products) == 1:
            product = products[0].decode("ascii")
        elif b' macro="prod_gen_scrap_recycler_macro"' in tag:
            product = "scraprecycler"
        elif b' macro="prod_ter_scrap_recycler_macro"' in tag:
            product = "terranscraprecycler"
        else:
            product = "multi"
        missing = set()
        # Paused lines can retain an earlier producing or waiting flag.
        if b' paused="1"' in header:
            state = "paused"
        elif b' state="waitingforresources"' in header:
            state = "wait"
            for group in re.findall(rb"<insufficient>(.*?)</insufficient>", block, re.S):
                missing.update(w.decode("ascii") for w in INPUT.findall(group))
        elif b' state="waitingforstorage"' in header or b'<overflow>' in block and b' state="choosingitem"' in header:
            state = "full"
        elif b' state="producing"' in header:
            state = "run"
        else:
            state = "other"
        collection.add_line(self.owners, self.owner, not self.site, product, state, sorted(missing))
        self.site = True


def _gaps(shortages, wares):
    result = defaultdict(lambda: [[0, 0] for _ in wares])
    for item in shortages:  # stock_latest has one entry per station/ware
        if item["other"] in wares and item.get("uncovered"):
            line = result[item["owner"]][wares.index(item["other"])]
            line[0] += 1
            line[1] += item["uncovered"]
    return result


def _windows(samples, duration):
    """Weight each reading by game time to the next reading. Do not bridge a gap.

    The latest complete survey end is the right edge. Only compare operators
    observed in every sample. A changed station count invalidates the comparison.
    """
    end = samples[0]["finished"]
    start = end - 2 * duration
    if samples[-1]["finished"] > start:
        return {}
    latest = samples[0]["data"]["owners"]
    totals = {owner: [[0.] * len(row["values"]) for _ in range(2)]
              for owner, row in latest.items() if not row.get("skipped")}
    for recent, older in zip(samples, samples[1:]):
        right, left = recent["finished"], max(start, older["finished"])
        if right <= start:
            break
        if right <= left:
            continue
        weights = (max(0, right - max(left, end - duration)) / duration,
                   max(0, min(right, end - duration) - left) / duration)
        for owner in list(totals):
            observed = older["data"]["owners"].get(owner)
            if not observed or observed.get("skipped") or observed["stations"] != latest[owner]["stations"]:
                del totals[owner]
                continue
            for w, group in zip(weights, totals[owner]):
                if w:
                    for i, n in enumerate(observed["values"]):
                        group[i] += n * w
    return totals


class Industry:
    """Reuse an immutable comparison until a completed scan or a different save."""

    def __init__(self):
        self.key = self.latest = None
        self.totals = {}

    def _load(self, desk, ranges, end):
        self.latest, self.totals = None, {}
        samples = []
        start = end - max(ranges) * 2 * HOUR - 2 * AGE
        for point in collection.history(desk.db, desk.run, "resources", start, end):
            data = point["data"]
            if not data:
                break
            if not samples:
                self.latest = point
            elif (samples[-1]["finished"] - point["finished"] > AGE
                  or data["volumes"] != self.latest["data"]["volumes"]):
                break
            if (data["skipped"] and data.get("version", 1) < 2) or point["finished"] - point["started"] > AGE:
                break
            samples.append(point)
        if samples:
            self.totals = {h: _windows(samples, h * HOUR) for h in ranges}

    def read(self, desk, ranges, shortages, sources):
        frame = desk.frame
        end, feed = frame["time"], frame.get("resourceFeed")
        marker = (frame.get("collection") or {}).get("resourceTime")
        key = desk.run, tuple(sources[1:]), marker, tuple(ranges), feed
        if key != self.key:
            self.key = key
            self.latest, self.totals = None, {}
            if feed == "on" and marker is not None:
                self._load(desk, ranges, end)
        point = self.latest
        data = point["data"] if point else {}
        state = "unsupported" if not feed else feed if feed in ("off", "unsupported") else "waiting"
        if point:
            state = "ready" if 0 <= end - point["finished"] <= AGE else "stale"
        live = data["owners"] if state == "ready" else {}
        volumes = data.get("volumes", [])
        wares = WARES[:len(volumes)] if volumes else WARES
        gaps = _gaps(shortages, wares)
        defaults = not volumes or not all(volumes)
        meta = dict(state=state, wares=wares, volumes=VOLUMES[:len(wares)] if defaults else volumes,
                    names={item["other"]: item["name"] for item in shortages if item.get("name")},
                    defaults=defaults, finished=point and point["finished"], started=point and point["started"],
                    stations=data.get("stations", 0), skipped=data.get("skipped", 0))
        result = {}
        for h in ranges:
            owners = {}
            for owner in sorted(live.keys() | gaps.keys()):
                stats = live.get(owner)
                two = self.totals.get(h, {}).get(owner)
                values = two[0] if two else stats and stats["values"]
                owners[owner] = dict(stations=stats and stats["stations"], gaps=gaps[owner],
                                     skipped=stats and stats.get("skipped", 0),
                                     rates=values and values[:-1], produced=values and values[-1],
                                     previous=two and two[1][:-1])
            result[h] = dict(meta, owners=owners)
        return result
