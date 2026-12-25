"""Decide what a report is about, then tell only what supports it.

Each angle needs evidence in the recorded losses and competes for the headline on its score. The bridge
names the attacking faction, never the attacking ship, so no line may credit a kill to a single ship.
"""
from collections import Counter

if __package__:
    from . import battle, gamedata
    from .figures import clock, money
    from .voice import _verb, faction_name, prose_name, sentence, shorten
else:
    import battle, gamedata
    from figures import clock, money
    from voice import _verb, faction_name, prose_name, sentence, shorten

WORDS, CAMPAIGN_WORDS = 60, 85
FRESH = 600  # A headline event older than this is no longer breaking news.
BLOW = 60
SIEGE = 3 * 3600
NOBODY = ("unknown", "ownerless", "", None)
ORDINALS = ("", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")


def ordinal(n):
    if n < len(ORDINALS):
        return ORDINALS[n]
    return f"{n}{'th' if n % 100 in (11, 12, 13) else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def words(text):
    return len(text.split())


def compose(lines, limit=WORDS, notes=None, names=None):
    """Lines are (paragraph, priority, text). Drop the least important until the report fits."""
    kept, seen = [], set()
    for line in lines:
        if line[2] and line[2] not in seen:
            seen.add(line[2])
            kept.append(line)
    def length():
        text = " ".join(line[2] for line in kept)
        return words(shorten(text, names)) if names is not None else words(text)

    while length() > limit:
        spare = max(kept, key=lambda line: line[1])
        if not spare[1]:
            break
        kept.remove(spare)
        if notes is not None:
            notes.append(spare[2])
    paragraphs = {}
    for paragraph, _, text in kept:
        paragraphs.setdefault(paragraph, []).append(text)
    return "\n\n".join(" ".join(p) for _, p in sorted(paragraphs.items()))


def _a(text):
    return f"{battle.article(text)} {text}"


def _ship(e, names):
    """An Asgard battleship, or a food trader. The hull matters for a warship and the job for a trader."""
    size, kind = e["size"], e["type"]
    if e.get("civil") and e.get("role"):
        role = e["role"].lower()
        return role if role.endswith(("er", "or", "ship", "vessel", "unit")) else role + " ship"
    name = gamedata.hull_name(e["name"])
    if kind:
        return f"{name} {gamedata.word(kind)}"
    if e.get("civil"):
        return "civilian ship"
    return "capital ship" if size in ("l", "xl") else "ship"


def station(e):
    name = (e.get("name") or "").lower()
    return next((w for w in ("defence platform", "installation", "shipyard", "wharf", "trading station") if w in name),
                _site(e.get("name")))


def _crew(e):
    return f" with {e['crew']:,} people aboard at last report" if (e.get("crew") or 0) >= 20 else ""


def densest(times, span):
    """The most events inside one window, and where that window starts and ends."""
    best = first = 0
    window = (0, 0)
    for i, t in enumerate(times):
        while times[first] + span < t:
            first += 1
        if i - first + 1 > best:
            best, window = i - first + 1, (first, i)
    return best, window


class Fight:
    """One engagement with a complete record of its losses."""

    def __init__(self, sector, start, stamp, last, ongoing, lost, outcome, names, wave=None):
        self.sector, self.start, self.stamp, self.last, self.ongoing = sector, start, stamp, last, ongoing
        self.lost, self.outcome, self.names = sorted(lost, key=lambda e: e["time"]), outcome, names
        self.wave = wave
        self.as_of = stamp
        self.ships = [e for e in self.lost if e["asset"] == "ship"]
        self.stations = [e for e in self.lost if e["asset"] == "station"]
        self.fleet = {}
        for e in self.ships:
            self.fleet.setdefault(e["owner"], []).append(e)
        self.loser = outcome["loser"] if outcome else None
        self.winner = outcome["winner"] if outcome else None

    def the(self, f):
        return prose_name(f, self.names)

    def The(self, f):
        return sentence(self.the(f))

    def name(self, f):
        return faction_name(f, self.names)

    def adj(self, f):
        return battle.adjective(f, self.names)

    def did(self, f, one, many):
        return _verb(f, one, many)

    def into(self, t):
        gap = t - self.start
        return f" {battle.elapsed(gap)} into the fighting" if gap >= 300 else ""

    def _rest(self, others):
        """Bystanders' losses, named as traders or miners when all of them were."""
        lost = [e for f in others for e in self.fleet[f]]
        if not lost:
            return ""
        noun = "trading or mining ship" if all(e.get("civil") for e in lost) else "ship"
        if len(others) == 1 and others[0] not in NOBODY:
            return f"{self.the(others[0])} lost {battle.count(len(lost), noun)}"
        return f"{battle.count(len(lost), noun)} from other factions {'was' if len(lost) == 1 else 'were'} destroyed"

    def toll(self, *told):
        """What each side lost, except a count that the opening already gave. The chart has the rest."""
        others = [f for f in self.fleet if f not in (self.loser, self.winner)]
        if not self.outcome:
            parts = [battle.count(len(self.fleet[f]), self.adj(f) + " ship")
                     for f in sorted(self.fleet, key=lambda f: -len(self.fleet[f]))]
            if len(parts) > 3:
                parts = [*parts[:3], battle.count(sum(len(self.fleet[f]) for f in sorted(
                    self.fleet, key=lambda f: -len(self.fleet[f]))[3:]), "other ship")]
            return f"The fighting has claimed {battle.listing(parts)}." if parts else ""
        ours, theirs = self.fleet[self.loser], self.fleet.get(self.winner, [])
        same = battle.roster(ours)[2]
        parts = [f"{self.the(f)} lost {battle.count(len(lost), noun)}" for f, lost, noun in
                 ((self.loser, ours, same or "ship"), (self.winner, theirs, "ship")) if lost and f not in told]
        parts.append(self._rest(others))
        return sentence(battle.listing([p for p in parts if p])) + "." if any(parts) else ""

    def killers(self, victim):
        return Counter(e["other"] for e in self.fleet.get(victim, ()) if e["other"] not in (*NOBODY, victim))

    # Every angle returns its score, headline, opening lines and the time of the event it is about.
    def station(self):
        if not self.stations:
            return None
        e = self.stations[-1]
        sites = [x for x in self.stations if x["owner"] == e["owner"] and x["other"] == e["other"]]
        n = len(sites)
        noun = f"{self.adj(e['owner'])} {station(e)}"
        if e["other"] in (*NOBODY, e["owner"]):
            title, lead = f"{noun} destroyed in {self.sector}", f"{sentence(_a(noun))} was destroyed in {self.sector}"
            sites = [e]
        else:
            what = noun if n == 1 else f"{n} {self.adj(e['owner'])} stations"
            title = f"{self.name(e['other'])} {self.did(e['other'], 'destroys', 'destroy')} {what} in {self.sector}"
            lead = f"{self.The(e['other'])} destroyed {_a(noun) if n == 1 else battle.count(n, self.adj(e['owner']) + ' station')} in {self.sector}"
        score = 95 - min(45, (self.as_of - e["time"]) / 120)
        when = self.into(e["time"])
        if len(sites) > 1:
            first, last = clock(sites[0]["time"]), clock(e["time"])
            when = f" between {first} and {last}" if first != last else f" at {last}"
        return dict(angle="station", score=score, title=title, lead=[lead + when + "."],
                    at=e["time"], told=sites)

    def timeline(self):
        """Keep station losses and the costliest capital losses in chronological order."""
        sites = self.stations
        if len(sites) > 6:
            sites = [sites[0], *sites[-5:]]
        capitals = [e for e in self.ships if gamedata.capital_hull(e["asset"], e["size"], e.get("civil"))]
        events = sites + sorted(capitals, key=lambda e: -e["credits"])[:6 - len(sites)]
        if len(events) < 2:
            return []
        steps = []
        for e in sorted(events, key=lambda x: x["time"]):
            noun = station(e) if e["asset"] == "station" else _ship(e, self.names)
            what = _a(f"{self.adj(e['owner'])} {noun}")
            if e["other"] in (*NOBODY, e["owner"]):
                text = f"{sentence(what)} was destroyed."
            else:
                text = f"{self.adj(e['other'])} forces destroyed {what}."
            steps.append(dict(time=e["time"], text=text))
        return steps

    def _flag(self):
        big = [e for e in self.ships if e["size"] in ("l", "xl") or e["credits"] >= 20_000_000]
        return min(big, key=gamedata.rank, default=None)

    def flagship(self):
        e = self._flag()
        if not e:
            return None
        war = e["type"] in gamedata.WARSHIPS
        score = (70 if war else 56) + min(20, e["credits"] / 4_000_000) - min(20, (self.as_of - e["time"]) / 180)
        ship = f"{self.adj(e['owner'])} {_ship(e, self.names)}"
        if e["other"] in (*NOBODY, e["owner"]):
            title = f"{self.name(e['owner'])} {self.did(e['owner'], 'loses', 'lose')} {_ship(e, self.names)} in {self.sector}"
            lead = f"{sentence(_a(ship))} was destroyed in {self.sector}"
        else:
            title = f"{self.name(e['other'])} {self.did(e['other'], 'destroys', 'destroy')} {ship} in {self.sector}"
            lead = f"{self.The(e['other'])} destroyed {_a(ship)} in {self.sector}"
        lead += self.into(e["time"]) + "."
        worth = f"It was worth an estimated {money(e['credits'])}" if e["credits"] else ""
        if (e.get("crew") or 0) >= 20:
            worth = (worth + " and had " if worth else "It had ") + f"{e['crew']:,} people aboard at last report"
        return dict(angle="flagship", score=score, title=title, lead=[lead, worth + "." if worth else ""], at=e["time"], told=[e])

    def price(self):
        """A capital ship destroyed by the side that paid more for it."""
        e = self._flag()
        if not e or e["other"] in (*NOBODY, e["owner"]):
            return None
        paid = self.fleet.get(e["other"], [])
        before = [x for x in paid if x["time"] <= e["time"]]
        if len(paid) < 8 or len(before) * 2 < len(paid) or sum(x["credits"] for x in paid) < 1.5 * e["credits"]:
            return None
        ship = f"{self.adj(e['owner'])} {_ship(e, self.names)}"
        most, _ = densest([x["time"] for x in before], BLOW)
        hull = gamedata.word(e["type"]) or "ship"
        when = (f"All of them were lost before the {hull} went down" if len(before) == len(paid) else
                f"Before the {hull} went down it had already lost {battle.number(len(before))}"
                if self.did(e["other"], 0, 1) == 0 else f"Before the {hull} went down they had already lost {battle.number(len(before))}")
        when += (f", {battle.number(most)} within a minute" if most >= 5 else "") + "."
        return dict(angle="price", counted=e["other"], score=88 - min(20, (self.as_of - e["time"]) / 180), at=e["time"], told=[e],
                    title=(f"{self.name(e['other'])} {self.did(e['other'], 'destroys', 'destroy')} {ship} in {self.sector}"
                           f" but {self.did(e['other'], 'loses', 'lose')} {len(paid)} ships"),
                    lead=[f"{self.The(e['other'])} destroyed {_a(ship)} in {self.sector}, but lost {battle.count(len(paid), 'ship')} in the battle.", when])

    def player(self):
        kills = [e for e in self.ships if e["other"] == "player" and e["owner"] not in (*NOBODY, "player")]
        if len(kills) < 5 or len(kills) * 10 < len(self.ships):
            return None
        foes = Counter(e["owner"] for e in kills)
        kind = f"{self.adj(next(iter(foes)))} ship" if len(foes) == 1 else "ship"
        others = [(f, n) for f, n in self.killers(next(iter(foes))).most_common() if f != "player"] if len(foes) == 1 else []
        subject = self.The("player")
        if self.names.get("player") and not subject.lower().endswith(" forces"):
            subject += " forces"
        lead = f"{subject} destroyed {battle.count(len(kills), kind)} in {self.sector}"
        if others and others[0][1] >= 5:
            lead += f", while {self.the(others[0][0])} accounted for another {battle.number(others[0][1])}"
        if len(kills) == len(self.lost):
            title = f"{self.name('player')} destroys {battle.count(len(kills), kind) if len(kills) < 10 else f'{len(kills)} {kind}s'} in {self.sector}"
        else:
            title = f"{self.name('player')} claims {len(kills)} kills in battle for {self.sector}"
        return dict(angle="player", group=kills, score=90, title=title, at=kills[-1]["time"], told=[],
                    tolled=len(kills) == len(self.lost), lead=[lead + "."])

    def sequence(self):
        """Compare rolling ten-minute groups within this engagement, never across factions."""
        windows, seen = {}, set()
        largest = max((e["credits"] for e in self.ships), default=0)
        best = None
        for e in self.ships:
            f, foe = e["owner"], e["other"]
            if (e.get("sector", self.sector) != self.sector or e["time"] > self.stamp + .05
                    or e["size"] not in ("l", "xl") or not e.get("code") or e["code"] in seen
                    or f in NOBODY or foe in (*NOBODY, f) or not e["credits"]):
                continue
            seen.add(e["code"])
            group = windows.setdefault((f, foe), [])
            group.append(e)
            while group[0]["time"] < e["time"] - FRESH:
                group.pop(0)
            # A matched pair of freighters is useful when a battle spans many factions.
            pair = len(group) == 2 and all(x.get("civil") for x in group) and len(self.fleet) >= 4
            if len(group) < 3 and not pair:
                continue
            value = sum(x["credits"] for x in group)
            # Compare the group directly with the costliest ship before rewarding scale.
            score = (61 if pair else 81) + min(16, value / 6_000_000)
            if value < largest and not pair:
                score -= min(30, 30 * (1 - value / largest))
            score -= min(35, max(0, self.as_of - e["time"] - FRESH) / 60)
            if best is None or score >= best[0]:
                best = score, value, list(group)
        if not best:
            return None
        score, value, group = best
        f, foe = group[0]["owner"], group[0]["other"]
        span = group[-1]["time"] - group[0]["time"]
        # Size alone cannot distinguish destroyers from miners or freighters.
        kinds = Counter(gamedata.word(x.get("type")) or ("civilian ship" if x.get("civil") else "large ship")
                        for x in group)
        roster, complete, _ = battle.roster(group)
        what = roster if complete else battle.listing([battle.count(n, kind) for kind, n in kinds.items()])
        when = "in under a minute" if span < 60 else f"in {battle.elapsed(span)}"
        lead = (f"{self.The(foe)} destroyed {what} belonging to {self.the(f)} in {self.sector}, {battle.elapsed(span)} apart."
                if len(group) == 2 else f"{sentence(when)}, {self.the(f)} lost {what} to {self.the(foe)} in {self.sector}.")
        other = self.fleet.get(foe, [])
        worth = f"Together they were worth an estimated {money(value)}"
        compared = other and all(x["credits"] for x in other) and value > sum(x["credits"] for x in other)
        if compared:
            worth += f", more than the {battle.count(len(other), 'ship')} {self.the(foe)} lost in the battle"
        # A comparison already gives the opponent's toll. Otherwise keep both
        # sides together even when a third faction suffered the heaviest losses.
        sides = [f] if len(self.fleet[f]) > len(group) else []
        if other and not compared:
            sides.append(foe)
        top = max(self.fleet, key=lambda side: len(self.fleet[side]))
        if top not in (f, foe, *NOBODY):
            sides.append(top)
        context = battle.listing([f"{self.the(side)} lost {battle.count(len(self.fleet[side]), 'ship')}"
                                  for side in sides]) if sides else ""
        if context:
            context = f"In the wider battle, {context}."
        # A shared type leads by number. In a mixed group the most important ship does.
        flag = min(group, key=gamedata.rank)
        main = gamedata.word(flag.get("type"))
        mixed = main in kinds and (len(kinds) > 2 or max(kinds.values()) == 1)
        kind, n = (main, kinds[main]) if mixed else kinds.most_common(1)[0]
        subject = (f"{self.adj(f)} {_ship(flag, self.names)}" if mixed and n == 1 else
                   battle.count(n, self.adj(f) + " " + kind))
        if len(kinds) == 2:
            secondary, m = next((k, v) for k, v in kinds.items() if k != kind)
            label = next((gamedata.hull_name(x["name"]) for x in group if x.get("name")
                          and gamedata.word(x.get("type")) == secondary), secondary)
            subject += " and " + (_a(label) if m == 1 else battle.count(m, secondary))
        elif len(kinds) > 2:
            subject += " and " + battle.count(len(group) - n, "other large ship")
        title = f"{sentence(subject)} lost at {self.sector} {when}"
        if len(title) > 100:
            title = f"{sentence(battle.count(len(group), self.adj(f) + ' large ship'))} lost at {self.sector} {when}"
        return dict(angle="sequence", score=score, tolled=True, how=context, at=group[-1]["time"], told=group,
                    lead=[lead, worth + "."], title=title, groupValue=value)

    def blow(self):
        """One side loses five ships or more inside a minute."""
        best = None
        for f, lost in self.fleet.items():
            if f in NOBODY:
                continue
            first = 0
            for j, e in enumerate(lost):
                while e["time"] - lost[first]["time"] >= BLOW:
                    first += 1
                n = j - first + 1
                if n < 5 or (n * 5 < len(lost) * 2 and n < 10):
                    continue
                age = max(0, self.as_of - e["time"] - FRESH)
                score = 74 + min(10, n / 2) - min(38, age / 105)
                if not best or (score, n, e["time"]) > (best[0], len(best[2]), best[2][-1]["time"]):
                    best = score, f, lost[first:j+1]
        if not best:
            return None
        score, f, group = best
        n, last, total = len(group), group[-1], len(self.fleet[f])
        foe, by = self.killers(f).most_common(1)[0] if self.killers(f) else (None, 0)
        subject = f"{self.The(foe)} destroyed {battle.count(total, self.adj(f) + ' ship')}" if by == total else \
            f"{self.The(f)} lost {battle.count(total, 'ship')}"
        since = f" over {battle.elapsed(self.last - self.wave)}" if (
            self.wave and self.last - self.wave >= 120 and self.fleet[f][0]["time"] >= self.wave - .05) else ""
        since = since if n < total else ""
        lead = f"{subject} in {self.sector}{since}" + (
            f", {battle.number(n)} of them in less than a minute." if n < total else " in less than a minute.")
        if since and self.loser and f != self.loser:
            span = battle.elapsed(self.last - self.start)
            lead = f"{self.The(f)} lost {battle.count(total, 'ship')} in {self.sector}{since}, {battle.number(n)} of them in less than a minute."
            toll = self.toll(f)
            toll = "the " + toll[4:] if toll.startswith("The ") else toll
            context = f"Across {span} of fighting, {toll}" if toll else ""
        else:
            context = ""
        return dict(angle="blow", counted=f, how=context, tolled=bool(context), score=score, at=last["time"], told=[], group=group, lead=[lead],
                    title=f"{self.name(f)} {self.did(f, 'loses', 'lose')} {battle.number(n)} ships in under a minute at {self.sector}")

    def siege(self):
        lost = self.fleet.get(self.loser, [])
        if self.last - self.start < SIEGE or len(lost) < 50:
            return None
        mark = len(lost)
        top = self.killers(self.loser).most_common(2)
        credit = battle.listing([f"{self.the(f)} destroyed {battle.number(n)}" for f, n in top])
        big, covered, _ = battle.roster([e for e in lost if e["size"] in ("l", "xl")])
        lead = f"{self.The(self.loser)} lost {len(lost)} ships over {battle.elapsed(self.last - self.start)} of fighting in {self.sector}."
        return dict(angle="siege", counted=self.loser, score=84 + min(6, len(lost) / 100), at=lost[-1]["time"], told=[], group=lost,
                    title=f"{self.adj(self.loser)} losses reach {mark} ships in {self.sector}",
                    lead=[lead, f"Among them were {big}." if big else ""], how=sentence(credit) + "." if credit else "")

    def shared(self):
        """Two factions destroy the same enemy while also destroying each other's ships."""
        for victim, lost in self.fleet.items():
            top = [(f, n) for f, n in self.killers(victim).most_common(2) if n >= 3 and n * 7 >= len(lost)]
            if len(top) < 2:
                continue
            a, b = top[0][0], top[1][0]
            clash = [e for e in self.ships if {e["owner"], e["other"]} == {a, b}]
            if not clash:
                continue
            e = clash[-1]
            return dict(angle="shared", counted=victim, score=82, at=lost[-1]["time"], told=[e],
                        title=f"{self.adj(a)} and {self.adj(b)} forces both take on {self.name(victim)} in {self.sector}",
                        lead=[f"{self.The(a)} and {self.the(b)} have been fighting the same enemy in {self.sector}, destroying "
                              f"{top[0][1]} and {top[1][1]} {self.adj(victim)} ships.",
                              f"They have also fought each other. {self.The(e['other'])} destroyed {_a(self.adj(e['owner']) + ' ' + _ship(e, self.names))}."])
        return None

    def civilians(self):
        for f, lost in self.fleet.items():
            civil = [e for e in lost if e.get("civil")]
            if len(civil) >= 3 and len(civil) * 5 >= len(lost) * 3 and f not in NOBODY:
                foe = self.killers(f).most_common(1)
                if not foe or foe[0][1] * 2 <= len(lost):
                    continue
                k = foe[0][0]
                whole = len(civil) == len(lost)
                part = f"All {battle.number(len(lost))}" if whole else f"{sentence(battle.number(len(civil)))} of the {battle.number(len(lost))}"
                # Age a side story from the last civilian loss. When at least
                # half the ships lost were civilian, keep that context in the lead.
                majority = sum(bool(e.get("civil")) for e in self.ships) * 2 >= len(self.ships)
                age = 0 if majority else max(0, self.as_of - civil[-1]["time"] - FRESH)
                return dict(angle="civilians", counted=f, score=66 - min(20, age / 120), at=civil[-1]["time"], told=[],
                            title=f"{self.name(k)} {self.did(k, 'destroys', 'destroy')} {len(civil)} {self.adj(f)} trade and mining ships in {self.sector}" if foe[0][1] == len(lost) else f"{self.name(f)} {self.did(f, 'loses', 'lose')} {len(civil)} trade and mining ships in {self.sector}",
                            lead=[f"{part} {self.adj(f)} ships lost in {self.sector} were trading or mining ships."])
        return None

    def sweep(self):
        if not self.outcome or not self.outcome["sole"] and self.outcome["confirmed"] * 10 < 9 * len(self.fleet[self.loser]):
            return None
        lost, clean = self.fleet[self.loser], not self.fleet.get(self.winner)
        if len(lost) < 3 or not clean:
            return None
        n = self.outcome["confirmed"]
        subject = f"{self.name(self.winner)} {self.did(self.winner, 'destroys', 'destroy')} {n} {self.adj(self.loser)} ships in {self.sector}"
        who, _, same = battle.roster(lost)
        noun = same or "ship"
        lead = f"{self.The(self.winner)} destroyed {battle.count(n, self.adj(self.loser) + ' ' + noun)} in {self.sector} {battle.duration(lost[-1]['time'] - lost[0]['time'])} and recorded no losses."
        return dict(angle="sweep", counted=self.loser, score=60 + min(8, len(lost) / 5), at=lost[-1]["time"], told=[],
                    title=subject + (" with no reported losses" if len(lost) >= 8 else ""),
                    lead=[lead], how=f"The {self.adj(self.loser)} losses were {who}." if who and not same else "")

    def reversal(self):
        text = self._opening()
        if not text or self.stations:
            return None
        told = [self.winner] + [self.loser] * (self.outcome["confirmed"] == len(self.fleet[self.loser]))
        return dict(angle="reversal", counted=told, score=64, at=self.fleet[self.loser][-1]["time"], told=[], opening=True,
                    title=f"{self.name(self.winner)} {self.did(self.winner, 'recovers', 'recover')} after costly opening in {self.sector}",
                    lead=[f"{self.The(self.winner)} lost {battle.count(len(self.fleet[self.winner]), 'ship')} early in the fighting in {self.sector}, then destroyed {battle.count(self.outcome['confirmed'], self.adj(self.loser) + ' ship')}."])

    def escalation(self):
        hurt = [f for f in self.fleet if f not in NOBODY]
        if len(hurt) < 4:
            return None
        # The faction with the most losses need not have lost the most valuable hulls.
        kills = Counter(e["other"] for e in self.ships if e["other"] not in (*NOBODY, e["owner"]))
        n = len(self.ships)
        title = f"{n} ships lost in {self.sector}"
        lead = f"{sentence(battle.count(len(hurt), 'faction'))} lost ships in {self.sector}."
        told = []
        if kills:
            attacker, confirmed = kills.most_common(1)[0]
            if 2 * confirmed > n:
                told = [e for e in self.ships if e["other"] == attacker and e["owner"] != attacker]
                title = f"{self.name(attacker)} {self.did(attacker, 'destroys', 'destroy')} {confirmed} ships in {self.sector}"
                share = "all" if confirmed == n else f"{battle.number(confirmed)} of the"
                lead = f"{self.The(attacker)} destroyed {share} {battle.number(n)} ships lost in {self.sector}"
                heavy = Counter((e["owner"], e["type"]) for e in told if e["owner"] not in NOBODY
                                and e["type"] in gamedata.WARSHIPS and not e.get("civil"))
                if heavy:
                    (owner, kind), count = heavy.most_common(1)[0]
                    noun = f"{self.adj(owner)} {gamedata.word(kind)}"
                    title += f", including {battle.count(count, noun)}"
                    lead += f", including {battle.count(count, noun)}"
                lead += "."
        return dict(angle="escalation", score=58, at=self.ships[-1]["time"], told=told,
                    title=title, lead=[lead])

    def totals(self):
        n = len(self.ships)
        if self.outcome:
            ours = len(self.fleet[self.loser])
            to = f" to {self.name(self.winner)}" if self.outcome["sole"] else ""
            title = f"{self.name(self.loser)} {self.did(self.loser, 'loses', 'lose')} {battle.count(ours, 'ship') if ours < 2 else f'{ours} ships'}{to} in {self.sector}"
        else:
            title = f"{n} ships lost in {self.sector}"
        foe = f" to {self.the(self.winner)}" if self.outcome and self.outcome["sole"] and len(self.fleet) == 1 else ""
        return dict(angle="totals", score=40, title=title, at=self.lost[-1]["time"], told=[],
                    lead=[self.toll()[:-1] + f"{foe} in {self.sector}."], tolled=True)

    # Supporting lines about how the fight unfolded.
    def _opening(self):
        """Every loss of the winning side came early, before most of the other side's."""
        won, lost = self.fleet.get(self.winner, []), self.fleet.get(self.loser, [])
        if len(won) < 2 or len(lost) < 5 or len(lost) < 3 * len(won):
            return ""
        end, span = won[-1]["time"], self.lost[-1]["time"] - self.start
        after = sum(e["time"] > end for e in lost)
        if end - self.start > max(120, span * .4) or after < 5:
            return ""
        gap = max(1, round((end - self.start + 29) / 60))
        when = "the first minute" if gap == 1 else f"the first {battle.number(gap)} minutes"
        return f"All {battle.number(len(won))} {self.adj(self.winner)} losses came in {when}."

    def _finale(self):
        end = self.lost[-1]["time"]
        late = sum(e["time"] > end - 300 for e in self.ships)
        if len(self.ships) >= 20 and late * 10 >= 3 * len(self.ships) and end - self.start >= 1200:
            return f"The last {battle.count(late, 'ship')} went down within five minutes."
        return ""

    def _pace(self):
        if self.last - self.start < SIEGE or not self.ongoing:
            return ""
        rate = len(self.ships) / (self.stamp - self.start) * 1800
        late = sum(e["time"] > self.stamp - 1800 for e in self.ships)
        return f"The pace has slowed, with {battle.count(late, 'ship')} lost in the last half hour." if late * 2 <= rate else ""

    def _second(self, told):
        """Another capital ship lost near the headline event."""
        codes = {e["code"] for e in told}
        big = [e for e in self.ships if e["code"] not in codes and e["size"] in ("l", "xl") and e["type"] in gamedata.WARSHIPS]
        if not big or not told:
            return ""
        e, main = min(big, key=gamedata.rank), told[0]
        gap = main["time"] - e["time"]
        when = f" {battle.elapsed(abs(gap))} {'earlier' if gap > 0 else 'later'}" if abs(gap) >= 60 else " at almost the same time"
        if len(told) > 1:
            when = f" at {clock(e['time'])}"
        ship = f"{self.adj(e['owner'])} {_ship(e, self.names)}"
        same = ship == f"{self.adj(main['owner'])} {_ship(main, self.names)}"
        return f"{'Another ' + ship if same else sentence(_a(ship))} was destroyed{when}{',' + _crew(e) if _crew(e) else ''}."

    def _burst(self, told):
        for f, lost in sorted(self.fleet.items(), key=lambda x: -len(x[1])):
            n, (first, last) = densest([e["time"] for e in lost], BLOW)
            if f not in NOBODY and n >= 5 and len(lost) < 40:
                return f"At one point, {battle.number(n)} {self.adj(f)} ships were lost in less than a minute."
        return ""

    def candidates(self):
        found = [make() for make in (self.station, self.flagship, self.price, self.player, self.sequence, self.blow, self.siege, self.shared,
                                     self.civilians, self.sweep, self.reversal, self.escalation, self.totals)]
        return sorted((c for c in found if c), key=lambda c: -c["score"])

    def write(self, money_line, previous=None, notes=None):
        # Hits and quiet-period updates may change the status, but they are
        # not new losses. Score the same evidence at its original decision time.
        same = (previous and previous.get("ships") == len(self.ships)
                and previous.get("stations") == len(self.stations))
        self.as_of = previous.get("leadAsOf", previous.get("periodEnd", self.stamp)) if same else self.stamp
        choices = self.candidates()
        pick = choices[0]
        if same:
            # Older templates predate the sequence and burst rules. Re-score
            # those once at publication time. A saved decision stays pinned.
            if "leadAsOf" in previous:
                pick = next((c for c in choices if c["angle"] == previous.get("angle")), pick)
        elif previous and previous.get("headlineAt") is not None and pick["angle"] != "player":
            # Only a loss since publication can displace the lead on recency.
            cutoff = max(previous["headlineAt"], previous.get("lastContact", self.start))
            if pick["at"] <= cutoff:
                pick = next((c for c in choices if c["at"] > cutoff and c["score"] >= max(55, pick["score"] - 10)), pick)
        sequence = pick["angle"] == "sequence"
        lines = [(0, 0 if sequence or i == 0 else .5, text) for i, text in enumerate(pick["lead"])]
        player = next((c for c in choices if c["angle"] == "player"), None)
        if player and player is not pick and self.name("player") not in " ".join(pick["lead"]):
            lines.append((1, 0, player["lead"][0]))
        opening = "" if pick.get("opening") or pick.get("tolled") else self._opening()
        support = [pick.get("how", ""), self._second(pick["told"]) if pick["angle"] in ("station", "flagship") else "",
                   self._finale(), "" if pick["angle"] in ("blow", "price", "sequence") or pick.get("tolled") else self._burst(pick["told"])]
        counted = pick.get("counted")
        covered = counted if isinstance(counted, list) else [counted]
        toll = "" if pick.get("tolled") else self.toll(*covered, self.winner if opening else None)
        lines += [(1, 0 if sequence else .75, support.pop(0)), (1, 1, toll),
                  (1, 1.5, opening)]
        lines += [(1, 4 + i, text) for i, text in enumerate(t for t in support if t)]
        now = self._pace() or ("Fighting continues." if self.ongoing else "No further fighting has been reported.")
        if self.wave and self.lost[-1]["time"] < self.wave - .05 and self.ongoing:
            now = "Fire resumed with no further losses confirmed."
        # Only collapse an identical set of priced losses. Two different
        # amounts can look identical after rounding, especially for a large ship.
        if (pick["angle"] in ("sequence", "flagship") and len(pick["told"]) == len(self.lost)
                and all(e["credits"] for e in self.lost)):
            money_line = ""
        lines += [(2, 2, now), (2, 0, money_line)]
        limit = CAMPAIGN_WORDS if pick["angle"] in ("flagship", "sequence") else WORDS
        return dict(pick, body=shorten(compose(lines, limit, notes, self.names), self.names))


def _site(name):
    """ARG Helium Refinery I is a helium refinery. A name without a faction prefix may be the player's own."""
    base = gamedata.base_name(name)
    if base == name:
        return "station"
    kept = base.split(" ")
    while len(kept) > 1 and set(kept[-1]) <= set("IVX"):
        kept.pop()
    site = " ".join(kept).lower()
    # The sentence already names the owner: "a Kha'ak installation", not "a Kha'ak kha'ak installation".
    for name in battle.ADJECTIVES.values():
        site = site.removeprefix(name.lower() + " ")
    return site or "station"


def clash(sector, state, ongoing, stamp, credits, names, notes=None):
    """A fight worth reporting for what came under fire, with few or no losses."""
    def the(f):
        return prose_name(f, names)
    ships, totals, parties = state["ships"], state["totals"], state["factions"]
    span = state["last"] - state["start"]
    sites, by = {}, Counter()
    for site in state.get("besieged", {}).values():
        by.update({(f, site["owner"]): n for f, n in site["by"].items()})
    lines, angle = [], "clash"
    if by:
        # Report the attacker with the most recorded hits on one owner's stations.
        (foe, victim), hits = by.most_common(1)[0]
        sites = [s for s in state["besieged"].values() if s["owner"] == victim and s["by"].get(foe)]
        attack = hits >= 3
        n, adjective = len(sites), battle.adjective(victim, names)
        title = (f"{faction_name(foe, names)} {_verb(foe, 'attacks', 'attack') if attack else _verb(foe, 'fires on', 'fire on')} "
                 f"{adjective + ' station' if n == 1 else f'{battle.number(n)} {adjective} stations'} in {sector}")
        kinds = list(dict.fromkeys(k for s in sites if (k := _site(s["name"])) != "station"))
        noun = kinds[0] if n == 1 and kinds else "station"
        noun = noun if noun.startswith(adjective.lower()) else f"{adjective} {noun}"
        noun = noun.replace(adjective.lower(), adjective)
        what = _a(noun) if n == 1 else battle.count(n, adjective + " station")
        lines.append((0, 0, f"{sentence(the(foe))} {'attacked' if attack else 'fired on'} {what} in {sector}"
                      + (f" over {battle.elapsed(span)}" if span >= 600 else "")
                      + (". No station loss was confirmed." if ships else ". No losses were confirmed.")))
        if n > 1 and kinds:
            listing = f"The targets included {battle.listing([_a(k) for k in kinds])}."
            if notes is not None:
                notes.append(listing)
            else:
                lines.append((1, 3, listing))
        angle = "attack"
    else:
        title = f"Fighting {'continues' if ongoing else 'eases'} in {sector}"
        if ships and len(totals) == 1:
            victim = next(iter(totals))
            title += f" after {faction_name(victim, names)} {_verb(victim, 'loses', 'lose')} {ships} ship{'s' if ships != 1 else ''}"
        elif ships:
            title += f" after {ships} {'ship is' if ships == 1 else 'ships are'} lost"
        elif len(parties) == 2:
            title = f"{faction_name(parties[0], names)} and {faction_name(parties[1], names)} clash in {sector}"
        elif len(parties) >= 3 and not set(parties).intersection(NOBODY):
            title = f"{len(parties)} factions clash in {sector}"
        if len(parties) > 4:
            lines.append((0, 0, f"{sentence(battle.number(len(parties)))} factions were drawn into fighting in {sector}, including "
                          f"{battle.listing([the(f) for f in parties[:3]])}."))
        elif len(parties) > 1:
            lines.append((0, 0, f"Fighting in {sector} involved {battle.listing([the(f) for f in parties])}."))
        else:
            lines.append((0, 0, f"Ships came under fire in {sector}."))
        lines.append((1, 3, f"At its height, {battle.number(state['peak'])} targets were hit in two minutes."))
    if ships:
        who = sentence(the(next(iter(totals)))) if len(totals) == 1 else ""
        value = f", worth {'at least' if state['unpriced'] else 'an estimated'} {money(credits)}" if credits else ""
        only = state.get("highest") if ships == 1 and not state["stations"] else None
        if only and only["other"] not in (*NOBODY, only["owner"]) and only.get("name"):
            trader = gamedata.hull_name(only["name"])
            noun = f"{battle.adjective(only['owner'], names)} {trader}" if trader else "ship"
            if not by:
                title = f"{faction_name(only['other'], names)} {_verb(only['other'], 'destroys', 'destroy')} {noun} in {sector}"
            lines.append((1, 0, f"{sentence(the(only['other']))} destroyed {_a(noun)}{value}."))
            if state.get("waveStart", 0) > only["time"]:
                lines.append((1, 1, "No further losses were confirmed when fighting resumed."))
        else:
            lines.append((1, 1, f"{who} lost {battle.count(ships, 'ship')}{value}." if who else
                      f"The fighting claimed {battle.count(ships, 'ship')}{value}."))
    elif not by:
        lines.append((1, 1, "No ship losses were confirmed."))
    if ongoing or not any("when fighting resumed" in line for _, _, line in lines):
        lines.append((2, 2, "Fighting continues." if ongoing else "No further fighting has been reported."))
    return title, shorten(compose(lines), names), angle


def war(rows, pair, sides, places, crews, window, names, evidence=None, notes=None):
    """Two factions' losses to each other. Rows are oldest first."""
    def name(f):
        return faction_name(f, names)
    def the(f):
        return prose_name(f, names)
    def adj(f):
        return battle.adjective(f, names)
    a, b = sorted(pair, key=lambda f: -sides[f]["credits"])  # a paid the higher price.
    foe = {a: b, b: a}
    unpriced = sides[a]["unpriced"] + sides[b]["unpriced"]
    count = {f: sides[f]["ships"] + sides[f]["stations"] for f in pair}
    credit = {f: sides[f]["credits"] for f in pair}
    span = f"the past {battle.elapsed(window).removeprefix('about ')}"
    found = []

    big = [r for r in rows if r["asset"] == "ship" and r["size"] in ("l", "xl") and r["credits"] >= 10_000_000]
    top = max(big, key=lambda r: r["credits"], default=None)
    flag = ""
    if top:
        owner = top["owner"]
        ship = _model(top)
        crew = crews(top) or 0
        aboard = f", with {crew:,} people aboard at last report" if crew >= 20 else ""
        share = top["credits"] / max(1, credit[owner])
        if share >= .25 and not sides[owner]["unpriced"]:
            flag = (f"One major loss was {_a(adj(owner) + ' ' + ship)}, worth an estimated "
                    f"{money(top['credits'])}{aboard}.")
            found.append(dict(angle="flagship", score=70 + min(25, top["credits"] / 4_000_000), used=flag,
                              title=f"{name(owner)} {_verb(owner, 'loses', 'lose')} {ship} in war with {name(foe[owner])}",
                              lead=[f"{sentence(the(owner))} lost {_a(ship)} to {the(foe[owner])} in {top['sector']}.",
                                    f"It was worth an estimated {money(top['credits'])}, {_share(share)} of {adj(owner)} losses over {span}."
                                    + (f" It had {crew:,} people aboard at last report." if crew >= 20 else "")]))
    # Compare repeated hull losses with the entire opposing bill, using raw credits.
    groups = {}
    for r in big:
        if r["model"] and r["code"]:
            groups.setdefault((r["owner"], r["model"]), {})[r["code"]] = r
    for (owner, model), keyed in groups.items():
        group = list(keyed.values())
        bill = sum(r["credits"] for r in group)
        other = foe[owner]
        if (len(group) < 2 or any(sides[f]["stations"] for f in pair) or unpriced
                or bill <= credit[other] or bill * 2 < credit[owner]):
            continue
        if model not in gamedata.DATA["ships"]:
            continue
        ships = battle.count(len(group), _model(group[0]))
        sectors = {r["sector"] for r in group}
        location = f"In {group[0]['sector']}, " if len(sectors) == 1 and "Unknown Sector" not in sectors else ""
        lead = sentence(f"{location}{the(owner)} lost {ships} to {the(other)}.")
        if len(group) == 2 and len(sectors) == 2 and "Unknown Sector" not in sectors:
            gap = battle.elapsed(group[1]["time"] - group[0]["time"])
            lead = (f"{sentence(the(other))} destroyed {_a(adj(owner) + ' ' + model)} in {group[0]['sector']} "
                    f"and a second in {group[1]['sector']} {gap} later.")
        worth = f"Together they were worth an estimated {money(bill)}"
        if credit[other]:
            worth += f". By comparison, {adj(other)} losses totalled {money(credit[other])} over {span}"
        if credit[other] and _model(group[0]).endswith("destroyer"):
            n = count[other]
            rival = (f"the lone {adj(other)} loss" if n == 1 else f"both {adj(other)} losses combined" if n == 2
                     else f"all {battle.number(n)} {adj(other)} losses")
            title = f"{sentence(battle.count(len(group), model + ' destroyer'))} cost more than {rival}"
        else:
            title = f"{name(owner)} {_verb(owner, 'loses', 'lose')} {ships} to {name(other)}"
        found.append(dict(angle="hulls", score=89, group=group, used=flag, title=title,
                          lead=[lead, worth + "."]))
    if not unpriced and sides[a]["ships"] >= 5 and sides[b]["ships"] >= sides[a]["ships"] * 1.2 and credit[a] >= 2 * credit[b] > 0:
        times = credit[a] / credit[b]
        rate = "at least " + battle.number(int(times)) + " times" if int(times) > 2 else "at least twice"
        found.append(dict(angle="price", score=88, title=f"{name(a)} {_verb(a, 'pays', 'pay')} the higher price in war with {name(b)}",
                          lead=[f"{sentence(the(b))} lost more ships than {the(a)} over {span}, but {adj(a)} losses were worth {rate} as much."]))
    for f in pair:
        lost, won = count[foe[f]], count[f]
        if lost >= 20 and lost >= 5 * max(1, won) and not sides[foe[f]]["stations"]:
            found.append(dict(angle="rout", score=80, title=f"{name(f)} {_verb(f, 'destroys', 'destroy')} {lost} {adj(foe[f])} ships for {battle.number(won) if won else 'no'} {'loss' if won == 1 else 'losses'}",
                              tolled=True, lead=[f"{sentence(the(f))} destroyed {battle.count(lost, adj(foe[f]) + ' ship')} over {span} and lost {battle.number(won)}."]))
    if not unpriced and credit[a] and credit[a] >= 1.5 * credit[b]:
        title = f"{adj(a)} losses against {name(b)} reach {money(credit[a])}"
    else:
        where = f"across {battle.count(len(places), 'sector')}" if len(places) > 1 else f"in {next(iter(places), 'unidentified space')}"
        title = f"{name(a)} and {name(b)} clash {where}"
    found.append(dict(angle="totals", score=40, title=title, lead=[]))
    pick = max(found, key=lambda c: c["score"])

    if evidence is not None:
        group = pick.get("group") or ([top] if pick["angle"] == "flagship" else rows)
        highest = max(rows, key=lambda r: r["credits"])
        if highest["credits"]:
            evidence["costliestAsset"] = dict(code=highest["code"], owner=highest["owner"], model=highest["model"],
                                               attacker=foe[highest["owner"]], credits=highest["credits"],
                                               time=highest["time"], asset=highest["asset"])
        if pick["angle"] == "flagship":
            evidence["headlineAsset"] = dict(code=top["code"], owner=top["owner"], model=top["model"],
                                             attacker=foe[top["owner"]], credits=top["credits"],
                                             time=top["time"], asset=top["asset"])
        evidence.update(headlineLossIds=list(dict.fromkeys(r["code"] for r in group if r["code"])))
        if pick.get("group"):
            evidence["headlineValue"] = sum(r["credits"] for r in group)
        if notes is not None and pick.get("group") and flag:
            notes.append(flag)

    def lost(f):
        side = sides[f]
        parts = [battle.count(side[k], k[:-1]) for k in ("ships", "stations") if side[k]]
        return battle.listing(parts) if parts else "no ships or stations"
    lines = [(0, 0, text) for text in pick["lead"]]
    if not pick.get("tolled"):
        lines.append((1, 0, sentence(f"{the(a)} lost {lost(a)} and {the(b)} lost {lost(b)}." if count[b] else
                                     f"{the(a)} lost {lost(a)}. No {adj(b)} losses were confirmed.")))
    if (pick["angle"] == "flagship" and not any(sides[f]["stations"] for f in pair)
            and count[a] < count[b] and credit[a] > credit[b] and not unpriced):
        lines.append((1, .25, f"Despite losing fewer ships, {the(a)} accounted for {_share(credit[a] / sum(credit.values()))} of the cost."))
    if flag and pick.get("used") != flag:
        lines.append((1, 2, flag))
    for f in pair:
        caps = [r for r in rows if r["owner"] == f and gamedata.capital_hull(r["asset"], r["size"], r["civil"])
                and r is not (top if flag else None)]
        caps = [r for r in caps if r not in pick.get("group", ())]
        kinds = Counter(_model(r) for r in caps)
        if pick["angle"] == "flagship" and caps and notes is not None:
            notes.append(f"Other {adj(f)} losses included " + battle.listing(
                [_a(k) if n == 1 else battle.count(n, k) for k, n in kinds.most_common()]) + ".")
        elif len(caps) >= 2 and len(kinds) <= 3 or caps and flag and top["owner"] == f:
            shown = _model(top) if flag and top["owner"] == f else None
            listed = battle.listing([("another " + k if k == shown else _a(k)) if n == 1 else
                                     f"{battle.number(n)} more {k}s" if k == shown else battle.count(n, k)
                                     for k, n in kinds.most_common()])
            lines.append((1, 3, f"The {adj(f)} losses {'also ' if shown else ''}included {listed}."))
        elif len(caps) >= 2:
            lines.append((1, 3, f"The {adj(f)} losses {'also ' if flag and top['owner'] == f else ''}included {battle.count(len(caps), 'capital ship')}."))
        civil, ships = sides[f]["civil"], sides[f]["ships"]
        if ships >= 5 and civil * 5 >= ships * 3:
            lines.append((1, 2.5, f"{sentence(battle.number(civil))} of the {battle.number(ships)} {adj(f)} ships were traders, miners or other civilian craft."))
    ranked = sorted(places, key=lambda s: -places[s]["credits"])
    if len(ranked) > 1 and credit[a] + credit[b]:
        main = places[ranked[0]]["credits"] / (credit[a] + credit[b])
        locations_count = sum(r["sector"] == ranked[0] for r in rows)
        if (locations_count >= 5 and locations_count * 4 >= len(rows) * 3
                and not any(r["asset"] == "station" for r in rows)
                and not (pick["angle"] == "hulls" and credit[b])):
            lines.append((1, 1, f"{ranked[0]} accounted for {locations_count} of the {len(rows)} ships lost."))
        elif main > .5 and pick["angle"] not in ("flagship", "hulls"):
            lines.append((2, 4, f"Most of the value was lost in {ranked[0]}."))
    if credit[a] + credit[b] and len(pick.get("group", ())) != len(rows):
        lines.append((1, 0, f"Combined losses are estimated {'to be at least ' if unpriced else 'at '}{money(credit[a] + credit[b])}."))
    if unpriced:
        lines.append((2, 1.5, f"No estimate was available for {battle.count(unpriced, 'asset')}."))
    limit = CAMPAIGN_WORDS if pick["angle"] in ("flagship", "hulls") else WORDS
    return pick["title"], shorten(compose(lines, limit, notes, names), names), pick["angle"]


def _model(r):
    size, kind = gamedata.DATA["ships"].get(r["model"] or "", (None, None))
    return f"{r['model']} {gamedata.word(kind)}" if kind else (r["label"] or "").lower() or (
        "civilian ship" if r["civil"] else "capital ship")


def _share(share):
    return ("nearly all" if share >= .9 else "more than half" if share > .5 else "about half" if share >= .45 else
            f"about {round(share * 20) * 5}%")
