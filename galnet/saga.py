"""Tell a large battle as a story: who came, how strong both sides were, what was lost and how it stands.

The loss log alone gives a list of wrecks. Fleet surveys show the assaults, the lulls and the turning points
between them. Surveys are minutes apart, so the text gives their times and never says why a number changed.
Readers who hide intelligence keep the report written from the losses alone.
"""
from collections import Counter
import json
import math

if __package__:
    from . import battle, collection, gamedata, invasions
    from .angles import NOBODY, compose, ordinal, station
    from .figures import clock, money
    from .voice import _verb, prose_name, sentence, shorten
else:
    import battle, collection, gamedata, invasions
    from angles import NOBODY, compose, ordinal, station
    from figures import clock, money
    from voice import _verb, prose_name, sentence, shorten

LENGTH, WRECKS = 1800, 20  # A battle needs both. A station counts as five ships.
FLEET = 10  # Fewer warships than this are a raid, which the other angles tell better.
FRESH, BEFORE = 600, 900
GAP = 900  # A dip shorter than this does not end an assault.
WORDS, ROWS = 180, 11
KEEP = 9 * 3600
SOURCE = "Warship numbers come from fleet surveys several minutes apart. Ships can arrive, dock or leave in between."


class Field:
    """Fleet surveys of a few sectors. Unpacking one takes about a millisecond, so read each only once."""

    def __init__(self):
        self.places = {}

    def load(self, db, run, wanted, clock):
        """Wanted maps a sector to the period that a story needs."""
        if not wanted:
            return
        self.places = {k: v for k, v in self.places.items() if k[1] > clock - KEEP}
        first = min(start for start, _ in wanted.values())
        for source, cutoff in collection.sources(db, run, max(end for _, end in wanted.values())):
            for stamp, in db.execute("""SELECT finished FROM collection_history WHERE run=? AND kind='fleet'
                    AND finished BETWEEN ? AND ?""", (source, first, cutoff)).fetchall():
                missing = {s for s, (start, end) in wanted.items()
                           if start <= stamp <= end and (source, stamp, s) not in self.places}
                if not missing:
                    continue
                data = collection.survey(db, source, stamp) or {}
                found = invasions.muster({k: row for k, row in data.items() if row["name"] in missing})
                self.places.update({(source, stamp, s): found.get(s) for s in missing})

    def seen(self, db, run, sector, start, end, clock=None):
        """Every reading of one sector, oldest first. A survey can be finished, by the given clock, after the period ends."""
        known = {}
        for source, cutoff in collection.sources(db, run, clock or end):
            for (origin, stamp, name), place in self.places.items():
                if origin == source and name == sector and place and start <= stamp <= cutoff:
                    known[place["time"]] = place
        local = invasions._local_surveys(db, run, start, end)
        return [p for p in reversed(invasions._sightings([dict(sectors={sector: p}) for p in known.values()],
                                                         local, sector, start)) if p["time"] <= end]


def size(place, faction):
    return sum(place["ships"].get(faction, {}).values())


def capitals(place, faction):
    return sum(place["ships"].get(faction, {}).get(s, 0) for s in ("l", "xl"))


def large(item):
    facts = item.get("facts") or {}
    return (item["tag"] == "Losses" and "lossesByOwner" in facts and item.get("location") not in (None, "Unknown Sector")
            and facts.get("lastContact", 0) - facts.get("start", 0) >= LENGTH
            and facts.get("ships", 0) + 5 * facts.get("stations", 0) >= WRECKS)


def _wrecks(db, run, item):
    """Every loss in this battle, or nothing if the log no longer agrees with the published totals."""
    facts, sector = item["facts"], item["location"]
    rows = [dict(zip(("time", "code", "owner", "other", "asset", "size", "civil", "credits", "model"), row))
            for row in db.execute("""SELECT time, code, owner, other, asset, size, civil OR duty IS 'civilian', credits, model
                FROM war_log WHERE run=? AND sector=? AND time BETWEEN ? AND ? ORDER BY time, code""",
                (run, sector, facts["start"], facts["lastContact"]))]
    counts = {}
    for row in rows:
        counts.setdefault(row["owner"], {"ships": 0, "stations": 0})[row["asset"] + "s"] += 1
    if counts != {f: n for f, n in facts["lossesByOwner"].items() if n["ships"] or n["stations"]}:
        return []
    for row in rows:
        if row["asset"] == "station":
            for source, cutoff in collection.sources(db, run, item["time"]):
                found = db.execute("""SELECT after_value FROM events WHERE run=? AND kind='loss' AND subject=?
                                      AND game_time<=?""", (source, row["code"], cutoff)).fetchone()
                if found:
                    row["name"] = json.loads(found[0]).get("name")
                    break
    return rows


def _principals(rows):
    """The two sides that did most of the fighting, if they mostly fought each other."""
    part = Counter(f for r in rows for f in (r["owner"], r["other"]) if f not in NOBODY)
    pair = {f for f, _ in part.most_common(2)}
    if len(pair) == 2 and 2 * sum({r["owner"], r["other"]} == pair for r in rows) >= len(rows):
        return pair
    return None


def _owner_at(db, run, sector, now, time, end):
    changes = [e for e in invasions._control(db, run, end).get(sector, ()) if e["time"] > time]
    return (changes[0]["previous"] if changes else now), changes


def _assaults(seen, visitor, other):
    """Periods in which the visiting side had a real part of its largest fleet in the sector."""
    line = [(p["time"], size(p, visitor)) for p in seen]
    enough = max(5, .3 * max(n for _, n in line))
    found, start = [], None
    for i, (time, n) in enumerate(line):
        if n >= enough and start is None:
            start = i
        if start is not None and (n < enough or i == len(line) - 1):
            over = n < enough
            if found and line[start][0] - found[-1]["gone"] < GAP:
                start = found.pop()["span"][0]
            span = start, i - over
            inside = seen[span[0]:span[1] + 1]
            top = max(inside, key=lambda p: size(p, visitor))
            low = min(inside, key=lambda p: size(p, other))
            found.append(dict(
                span=span, first=line[start][0], n=line[start][1],
                # Whatever fell before the first sighting is only in the totals and the timeline. It may not be their work.
                since=math.nextafter(line[start][0], 0),
                facing=size(seen[start], other), peak=size(top, visitor), peakAt=top["time"], against=size(top, other),
                capitals=capitals(top, visitor), leading=capitals(seen[start], visitor),
                before=size(seen[start - 1] if start else inside[0], other), low=size(low, other), lowAt=low["time"],
                gone=time if over else None, stayed=n if over else None, left=size(seen[i], other) if over else None))
            start = None
    return found


def _kind(rows):
    """Two destroyers, or three large warships when they were not alike."""
    kinds = {(gamedata.DATA["ships"].get(r["model"]) or (None, None))[1] for r in rows}
    word = kinds.pop() if len(kinds) == 1 else None
    return gamedata.word(word) if word in gamedata.WARSHIPS else "large warship"


def _span(rows):
    """At 18:07 and 18:12, or between 17:28 and 17:44."""
    times = list(dict.fromkeys(clock(r["time"]) for r in rows))
    return f"at {battle.listing(times)}" if len(times) < 3 else f"between {times[0]} and {times[-1]}"


def _odds(more, fewer):
    n = int(more / fewer + .15)
    return f" {battle.number(n)} to one" if 2 <= n <= 9 else ""


class Saga:
    def __init__(self, item, rows, seen, visitor, other, holder, changes, openings, names):
        self.item, self.facts, self.names = item, item["facts"], names
        self.rows, self.seen, self.v, self.g = rows, seen, visitor, other
        self.sector, self.start, self.end = item["location"], self.facts["start"], item["time"]
        # The surveys from just before the battle show who arrived. A visit that ended by then is no part of it.
        self.assaults = [a for a in _assaults(seen, visitor, other) if a["gone"] is None or a["gone"] > self.start]
        self.open = bool(self.assaults) and self.assaults[-1]["gone"] is None
        self.holder, self.openings = holder, openings
        # A sector that changed hands again has not fallen.
        self.taken = changes[-1]["time"] if changes and changes[-1]["current"] == visitor else None
        last = seen[-1]
        self.now = (size(last, visitor), size(last, other)) if self.end - last["time"] <= FRESH else None
        self.side = "defenders" if holder == other else "ships"

    def the(self, f):
        return prose_name(f, self.names)

    def adj(self, f):
        return battle.adjective(f, self.names)

    def lost(self, f, since=None, until=None, by=None, big=False, asset="ship"):
        return [r for r in self.rows if r["owner"] == f and r["asset"] == asset and (by is None or r["other"] == by)
                and (since is None or r["time"] > since) and (until is None or r["time"] <= until)
                and (not big or r["size"] in ("l", "xl") and not r["civil"])]

    def cost(self):
        """Everything lost in the battle, in one sentence that covers every wreck in the estimate."""
        def toll(rows):
            count = Counter(r["asset"] for r in rows)
            return battle.listing([battle.count(count[w], w) for w in ("ship", "station") if count[w]])

        sides = [(self.the(f), [r for r in self.rows if r["owner"] == f]) for f in (self.v, self.g)]
        sides.append(("other factions", [r for r in self.rows if r["owner"] not in (self.v, self.g)]))
        parts = [f"{who} {toll(rows)}" for who, rows in sides if rows]
        text = ", ".join(parts[:-1]) + (", and " if len(parts) > 2 else " and ") + parts[-1] if len(parts) > 1 else parts[0]
        worth = self.facts.get("destroyedCredits")
        price = f": {'at least' if self.facts.get('unpriced') else 'an estimated'} {money(worth)} in all" if worth else ""
        return f"The battle has {'so far ' if self.facts.get('ongoing') else ''}cost {text}{price}."

    def lead(self):
        """The headline and the state of the battle, from the latest survey."""
        v, g, sector = self.adj(self.v), self.adj(self.g), self.sector
        wave = self.wave(len(self.assaults) - 1)
        ongoing, fought = self.facts.get("ongoing"), self.facts["lastContact"] - self.start
        ours, theirs = self.now or (None, None)
        still = (f"At {clock(self.seen[-1]['time'])} {self.the(self.v)} had {battle.count(ours, 'warship')} there, against "
                 f"{battle.number(theirs)} from {self.the(self.g)}.") if self.now else ""
        if self.taken:
            tail = f"By {clock(self.seen[-1]['time'])} no {g} warships were left there." if self.now and not theirs else still
            arrived = [a["first"] for a in self.assaults if a["first"] <= self.taken]
            after = (f", {battle.elapsed(self.taken - arrived[-1])} after {'its ' + ordinal(len(arrived)) + ' wave' if len(self.assaults) > 1 else 'its fleet'} arrived"
                     if arrived and self.taken - arrived[-1] >= 60 else "")
            return (f"{sector} falls to {v} after {battle.elapsed(self.taken - self.start)} of fighting",
                    [f"{sector} has fallen. {sentence(self.the(self.v))} took control at {clock(self.taken)}{after}.", tail])
        if self.open and ongoing:
            deep = f", {battle.elapsed(fought)} into the battle" if fought >= 3300 else ""
            if theirs * 3 <= ours * 2:
                title = (f"{sentence(wave)} leaves {g} outnumbered{_odds(ours, theirs)} in {sector}" if theirs else
                         f"No {g} warships left in {sector} after {wave}")
                press = "is wearing down" if theirs * 4 <= self.assaults[-1]["before"] * 3 else "is pressing"
                return title, [f"{sentence(battle.article(wave))} {wave} {press} the {g} {self.side} in {sector}{deep}.", still]
            if ours * 3 <= theirs * 2:
                return (f"{g} {self.side} stand firm against {wave} in {sector}",
                        [f"{sentence(self.the(self.g))} {_verb(self.g, 'is', 'are')} standing firm in {sector}{deep}.", still])
            return (f"{v} and {g} fleets locked in battle {'for' if self.holder == self.g else 'in'} {sector}",
                    [f"Neither {self.the(self.v)} nor {self.the(self.g)} has the upper hand in {sector}{deep}.", still])
        if self.open:
            title = (f"{v} fleet stays in {sector} as {g} losses reach {len(self.lost(self.g))} ships" if theirs * 3 <= ours * 2 else
                     f"{v} and {g} fleets face off in {sector} as fighting pauses")
            return title, [f"The guns are quiet in {sector} after {battle.elapsed(fought)}, but the {v} fleet has not left.", still]
        ours, theirs = (len(self.lost(f)) for f in (self.v, self.g))
        if self.now and self.now[1] >= 5:
            title = (f"{g} {self.side} {'hold' if self.holder == self.g else 'hold out in'} {sector} as {v} losses reach {ours} ships" if ours >= theirs else
                     f"{g} {self.side} outlast {wave} at {sector} but lose {theirs} ships")
            first = (f"{sentence(self.the(self.g))} still {_verb(self.g, 'has', 'have')} {battle.count(self.now[1], 'warship')} in {sector} "
                     f"after {battle.elapsed(fought)} of {'attacks by' if self.holder == self.g else 'fighting with'} {self.the(self.v)}.")
            return title, [first, f"The latest survey found no {v} warships there." if not self.now[0] else ""]
        latest = self.assaults[-1]
        sites = self.lost(self.g, latest["since"], latest["gone"], self.v, asset="station")
        razed = f"{g} {station(sites[0])}" if len(sites) == 1 else f"{len(sites)} {g} stations"
        title = (f"{sentence(wave)} destroys {razed} in {sector}" if sites else f"Battle at {sector} leaves "
                 f"{ours + theirs} {'' if ours and theirs else (v if ours else g) + ' '}ships destroyed")
        return title, [f"Fighting goes on in {sector} after {battle.elapsed(fought)}." if ongoing else
                       f"The battle in {sector} is over after {battle.elapsed(fought)}."]

    def wave(self, i):
        """Arrivals within one battle are waves. The invasion log counts assaults, over a whole day."""
        nth = ordinal(i + 1) + " " if len(self.assaults) > 1 else ""
        return f"{nth}{self.adj(self.v)} {'wave' if nth else 'assault'}"

    def deeds(self, since, until, more=False):
        """Stations and large warships that the visiting side destroyed in one period."""
        sites = self.lost(self.g, since, until, self.v, asset="station")
        big = self.lost(self.g, since, until, self.v, big=True)
        parts = [battle.count(len(sites), "station")] if len(sites) > 2 else [battle.article(station(r)) + " " + station(r) for r in sites]
        if len(big) == 1:
            model = f"{big[0]['model']} {_kind(big)}" if big[0]["model"] else _kind(big)
            parts.append(f"another {_kind(big)}" if more else f"{battle.article(model)} {model}")
        elif big:
            parts.append(f"{battle.number(len(big))} {'more ' if more else ''}{_kind(big)}s")
        return battle.listing(parts) if parts else ""

    def told(self, a, i):
        """One assault, from its arrival to its end. Lines are (priority, text)."""
        v, g, n = self.adj(self.v), self.adj(self.g), len(self.assaults)
        foe = "defender" if self.holder == self.g else f"{g} warship"
        until = a["gone"] or self.end
        inside = sum(a["since"] < r["time"] <= until for r in self.rows)
        returned = i > 0 and i == n - 1
        name = ("The " + ordinal(i + 1) + " wave" if n > 1 else
                "The heaviest attack" if inside * 4 < len(self.rows) * 3 else "The assault")
        began = "appeared" if n > 1 else "began"
        grew = a["peak"] >= 1.25 * a["n"] and a["peakAt"] - a["first"] >= 60
        fleet = battle.count(a["peak"] if grew else a["n"], ("" if returned else v + " ") + "warship")
        big = a["capitals"] if grew else a["leading"]
        led = f", {battle.number(big)} of them capital ships," if big > 1 and not returned else ""
        foes = a["against"] if grew else a["facing"]  # From the same survey as the attackers.
        facing = f"faced {battle.count(foes, foe)}" if foes else f"met no {g} warships"
        # A few ships often stay behind.
        rest = f"only {battle.number(a['stayed'])} {'was' if a['stayed'] == 1 else 'were'} left" if a["stayed"] else "they were gone"
        if returned:
            lines = [(0, f"At {clock(a['first'])} {self.the(self.v)} came back with {battle.count(a['n'], 'warship')}"
                         + (f", and had {battle.number(a['peak'])} there by {clock(a['peakAt'])}." if grew else "."))]
        elif grew:
            lines = [(0, f"{name} {began} at {clock(a['first'])}. Within {battle.elapsed(a['peakAt'] - a['first'])}, {fleet}{led} {facing}.")]
        else:
            lines = [(0, f"{name} {began} at {clock(a['first'])}, when {fleet}{led} {facing}.")]
        worn = a["low"] and a["low"] * 4 <= a["before"] * 3 and a["before"] - a["low"] >= 5
        if a["gone"]:
            deeds = self.deeds(a["since"], until)
            ours, theirs = (len(self.lost(f, a["since"], until)) for f in (self.v, self.g))
            lines.append((.6, f"They destroyed {deeds}, and by {clock(a['gone'])} {rest}." if deeds else f"By {clock(a['gone'])} {rest}."))
            if ours + theirs >= 5:
                big = self.lost(self.v, a["since"], until, big=True)
                among = f", {battle.number(len(big))} of them {_kind(big)}s," if len(big) > 1 else ""
                lines.append((1.4, f"That attack cost {self.the(self.v)} {battle.count(ours, 'ship')}{among} and {self.the(self.g)} {battle.number(theirs)}."
                              if ours and theirs else f"That attack cost {self.the(self.v if ours else self.g)} {battle.count(ours or theirs, 'ship')}."))
            return lines
        answer = self.lost(self.v, a["since"], None, self.g, big=True)
        # Tell it in order. Each sentence covers only what was destroyed since the one before it.
        steps = [(r["time"], "answer") for r in answer[:1]] + [(None, "end")]
        if worn:
            steps.append((a["lowAt"], "worn"))
        since, busy = a["since"], None
        for time, step in sorted(steps, key=lambda s: (s[0] is None, s[0])):
            new = self.deeds(since, time, more=bool(self.lost(self.g, a["since"], since, self.v, big=True)))
            if step == "worn":
                also = "also " if since != a["since"] and self.deeds(a["since"], since) else ""
                lines.append((.3, f"By {clock(time)} the {g} fleet was down from {battle.number(a['before'])} to {battle.number(a['low'])}"
                                  + (f", and had {also}lost {new}." if new else ".")))
            elif new and since == a["since"]:
                lines.append((.3, f"{_verb(self.v, 'It', 'They')} destroyed {new}."))
            elif new:
                # Losses during the counterstrike do not come after it.
                first = min(r["time"] for r in self.lost(self.g, since, time, self.v, asset="station") + self.lost(self.g, since, time, self.v, big=True))
                lines.append((.7, f"{_verb(self.g, 'It', 'They')} {'also' if busy and first < busy else 'then'} lost {new}."))
            if step == "answer":
                lines.append((.5, f"{sentence(self.the(self.g))} hit back, destroying {battle.count(len(answer), v + ' ' + _kind(answer))} {_span(answer)}."))
                busy = answer[-1]["time"]
            since = time
        return lines

    def lull_top(self, i):
        """When and how far the defending side rebuilt before the next assault."""
        a, later = self.assaults[i], self.assaults[i + 1:]
        quiet = [p for p in self.seen if later and a["gone"] <= p["time"] < later[0]["first"]]
        top = max(quiet, key=lambda p: size(p, self.g), default=None)
        if top and size(top, self.g) >= max(a["left"] * 1.3, a["left"] + 6):
            return top["time"], size(top, self.g)
        return None

    def lull(self, i):
        top = self.lull_top(i)
        if not top:
            return ""
        a = self.assaults[i]
        return (f"During a lull of {battle.elapsed(self.assaults[i + 1]['first'] - a['gone'])}, {self.the(self.g)} rebuilt "
                f"{_verb(self.g, 'its', 'their')} fleet from {battle.count(a['left'], 'warship')} to {battle.number(top[1])}.")

    def write(self):
        title, lead = self.lead()
        lines = [(0, i * .4, text) for i, text in enumerate(lead)]
        last = len(self.assaults) - 1
        best = max(range(last + 1), key=lambda i: self.assaults[i]["peak"])
        chosen = sorted({last, best if best != last else max(0, last - 1)})
        for i in chosen:
            lines += [(1 + i, spare, text) for spare, text in self.told(self.assaults[i], i)]
            if i < last and i + 1 in chosen:
                lines.append((1 + i, .8, self.lull(i)))
        lines.append((99, 0, self.cost()))
        notes = []
        body = shorten(compose(lines, WORDS, notes, self.names), self.names)
        return title, body, notes

    def timeline(self):
        """The turning points. Rows are (time, priority, text), and the least important make way."""
        v, g, rows = self.adj(self.v), self.adj(self.g), []
        foe = "defender" if self.holder == self.g else g + " warship"
        for i, a in enumerate(self.assaults):
            name = f"{sentence(ordinal(i + 1))} wave" if len(self.assaults) > 1 else "Assault"
            rows.append((a["first"], 0, f"{name}: {battle.count(a['n'], v + ' warship')} against {battle.count(a['facing'], foe)}"))
            if a["peak"] >= 1.25 * a["n"] and a["peakAt"] - a["first"] >= 60:
                rows.append((a["peakAt"], 2, f"{v} fleet grows to {a['peak']} warships"))
            if a["low"] * 4 <= a["before"] * 3 and a["before"] - a["low"] >= 5:
                rows.append((a["lowAt"], 1.8, f"{g} fleet down to {battle.count(a['low'], 'warship')}"))
            if a["gone"]:
                rows.append((a["gone"], 1, f"{v} fleet down to {battle.count(a['stayed'], 'warship')}, against {battle.count(a['left'], foe)}" if a["stayed"] else
                             f"{v} fleet has left, with {battle.count(a['left'], foe)} still there"))
            if self.lull_top(i):
                time, top = self.lull_top(i)
                rows.append((time, 1.55, f"{g} fleet back up to {top} warships"))
        for r in self.rows:
            if r["asset"] == "station":
                rows.append((r["time"], 1.5, f"{self.adj(r['owner'])} {station(r)} destroyed"))
        for f in (self.v, self.g):
            group = []
            for r in [*self.lost(f, big=True), None]:
                if group and (r is None or r["time"] - group[-1]["time"] > 1200):
                    text = f"{self.adj(f)} {_kind(group)}"
                    text = battle.count(len(group), text) if len(group) > 1 else text
                    until = f" by {clock(group[-1]['time'])}" if group[-1]["time"] - group[0]["time"] >= 60 else ""
                    rows.append((group[0]["time"], 3 - 1.4 * (len(group) > 1), f"{sentence(text)} lost{until}"))
                    group = []
                if r:
                    group.append(r)
        for time, owner, what in self.openings:
            rows.append((time, 2.2, f"{self.adj(owner)} {what} opens"))
        if self.taken:
            rows.append((self.taken, 0, f"{v} forces take control of the sector"))
        if self.now and self.open:
            rows = [r for r in rows if r[0] != self.seen[-1]["time"]]
            rows.append((self.seen[-1]["time"], 0, f"{battle.count(self.now[0], v + ' warship')} against {battle.count(self.now[1], foe)}"))
        kept = sorted(rows, key=lambda r: (r[1], -r[0]))[:ROWS]
        return [dict(time=t, text=sentence(text) + ".") for t, _, text in sorted(kept, key=lambda r: r[0])]


def _openings(db, run, sector, start, end, sides):
    found = []
    for source, cutoff in collection.sources(db, run, end):
        for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND kind='built' AND game_time BETWEEN ? AND ?
                AND json_extract(after_value,'$.sector')=?""", (source, start, cutoff, sector)):
            e = json.loads(raw)
            if e.get("asset") == "station" and e["owner"] in sides:
                found.append((e["time"], e["owner"], station(e)))
    return sorted(set(found))


def public_copy(item):
    return dict(title=item["title"], body=item["body"], notes=item.get("notes", []), timeline=item["facts"].get("timeline"))


def tell(db, run, item, field, names):
    """A patch for one report, or nothing if the surveys show no assault to tell of."""
    facts, sector = item["facts"], item["location"]
    rows = _wrecks(db, run, item)
    pair = _principals(rows)
    if not pair:
        return {}
    seen = field.seen(db, run, sector, facts["start"] - BEFORE, item["time"])
    if len(seen) < 3:
        return {}
    holder, changes = _owner_at(db, run, sector, facts.get("sectorOwner"), facts["start"], item["time"])
    early = [p for p in seen if p["time"] <= facts["start"] + FRESH] or seen[:1]
    visitors = []
    for f in pair:
        peak = max((size(p, f) for p in seen if p["time"] >= facts["start"]), default=0)
        if f != holder and peak >= FLEET and min(size(p, f) for p in early) * 4 <= peak:
            visitors.append((peak, f))
    if not visitors:
        return {}
    visitor = max(visitors)[1]
    other, = pair - {visitor}
    saga = Saga(item, rows, seen, visitor, other, holder, changes,
                _openings(db, run, sector, facts["start"], item["time"], pair), names)
    if not saga.assaults or not saga.now:
        return {}  # Every ending says how things stand, and that takes a recent survey.
    title, body, spare = saga.write()
    public = public_copy(item)
    return dict(title=title, body=body, notes=[*spare, *(n for n in item.get("notes", ()) if not n.startswith("Fighting resumed after")), SOURCE],
                facts=dict(facts, timeline=saga.timeline(), public=public))
