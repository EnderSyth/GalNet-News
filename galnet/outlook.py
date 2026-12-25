"""Decide which attack orders deserve a report, and say what the fleet surveys add.

X4 orders attacks all the time. Of 45 orders in six recorded hours, 40 ran into the ten-minute limit, most of them
without an opponent or a shot. A station has to follow before a sector can change hands, so a construction ship in
the sector is the best early sign: three orders had one and two of them took hold. Two real fleets in one sector
always fought. Everything else stays in Combat > Invasions > Record, where all attempts are listed.
"""
from collections import defaultdict
import json

if __package__:
    from . import battle, collection, invasions
    from .angles import ordinal, station
    from .figures import clock as at
    from .invasions import ATTACKING, ENDING, FIGHT, FRESH, HOUR, fought, uneventful
    from .saga import size
    from .voice import _verb, faction_name, prose_name, sentence
else:
    import battle, collection, invasions
    from angles import ordinal, station
    from figures import clock as at
    from invasions import ATTACKING, ENDING, FIGHT, FRESH, HOUR, fought, uneventful
    from saga import size
    from voice import _verb, faction_name, prose_name, sentence

FLEET, DEFENCE = 15, 10  # Warships on both sides that make a battle likely.
AFTER = 1800  # A transfer this soon after an attack belongs to it.


def tracked(item):
    """Reports about an attack order. A plan against the player's own sector is always news."""
    facts = item.get("facts") or {}
    return (item["tag"] == "Intel" and str(facts.get("topic", "")).startswith("plan/")
            and facts.get("attacker") and "player" not in (facts.get("victim"), facts["attacker"]))


def warned(item):
    """A fleet near the player's property that leaves the player alone. Older reports say so only in their text."""
    facts = item.get("facts") or {}
    return (item["tag"] == "Intel" and facts.get("kind") == "warning"
            and not facts.get("hostile", "do not currently attack" not in item["body"]))


class Outlook:
    def __init__(self):
        self.known, self.assignments = {}, {}
        self.waiting = False  # An attack is under way, so the next survey can change what is said about it.
        self.local = {}  # Sectors where the player's property decides whether a report shows.

    def wanted(self, news, clock):
        """The surveys needed for reports that are not settled yet."""
        periods = {}
        for item in news:
            if tracked(item) and (item["id"], item["recorded"]) not in self.known:
                start = max((t for p, t, _ in item["facts"].get("steps") or () if p == ATTACKING), default=item["time"])
                a, b = periods.get(item["location"], (start - FRESH, item["time"]))
                # An expedition can go on for an hour without another report.
                last = start + 2 * HOUR if item["facts"]["phase"] == ATTACKING else item["time"] + FRESH
                periods[item["location"]] = min(a, start - FRESH), max(b, min(clock, last))
        return periods

    def read(self, db, run, clock, news, field, assets, owners, names):
        """Reports worth showing, newest first, with what is known about each attack. Names go by report."""
        self.waiting, self.local, current, kept = False, {}, {}, []
        attempts = None

        def recorded():
            nonlocal attempts
            if attempts is None:
                attempts = defaultdict(list)
                fresh = [i for i in news if (i["id"], i.get("recorded")) not in self.known]
                wanted = {(i["facts"]["attacker"], i["location"]) for i in fresh if tracked(i) or warned(i)}
                wanted |= {(i["facts"]["current"], i["location"]) for i in fresh if i["tag"] == "Territory" and i.get("facts", {}).get("current")}
                steps = {k: v for k, v in invasions.chronicle(db, run, clock).items() if k in wanted}
                control = invasions._control(db, run, clock)
                for a in invasions.attacks(db, run, steps, clock, owners, self.assignments, control):
                    # The owner can become known after the order, or change while the attack goes on.
                    stop = a["ended"] or clock
                    a["mine"] = a["holder"] == "player" or any(
                        "player" in (e["previous"], e["current"]) and a["launched"] < e["time"] <= stop for e in control.get(a["sector"], ()))
                    attempts[a["faction"], a["sector"]].append(a)
            return attempts

        for item in news:
            key = item["id"], item.get("recorded")
            if item["tag"] == "Territory" and item.get("facts", {}).get("current"):
                if key not in self.known:
                    self.known[key] = _persistence(db, run, item, recorded(), names(item))
                current[key] = self.known[key]
                kept.append(_told(item, current[key]))
                continue
            if warned(item):
                # The same fleet, back again without a fight, is no threat to anyone it leaves alone.
                if key not in self.known:
                    past = recorded().get((item["facts"]["attacker"], item["location"]), ())
                    self.known[key] = uneventful([a for a in past if (a["ended"] or clock) <= item["time"]])
                current[key] = self.known[key]
                if not current[key]:
                    kept.append(item)
                continue
            if not tracked(item):
                kept.append(item)
                continue
            found = self.known.get(key)
            if not found:
                found, settled = _judge(db, run, clock, item, recorded(), field, names(item))
                if settled:
                    current[key] = found
            else:
                current[key] = found
            self.waiting |= bool(found.get("open"))
            here = any(assets.get(item["location"], (0, 0)))
            if not found["news"] and not found["routine"]:
                self.local[item["location"]] = here
            if found["news"] or here and not found["routine"]:
                kept.append(_told(item, found["patch"]))
        self.known = current
        return kept

    def moved(self, assets):
        """Has the player's property reached or left a sector where that decides what is news?"""
        return any(any(assets.get(sector, (0, 0))) != here for sector, here in self.local.items())


def _told(item, patch):
    if not patch or item.get("original"):
        return item
    return dict(item, **{k: v for k, v in patch.items() if k != "facts"}, facts=dict(item["facts"], **patch.get("facts", {})))


def _judge(db, run, clock, item, attempts, field, names):
    """What came of this attack, or what is likely to. Only a finished attack is settled."""
    facts, sector, faction = item["facts"], item["location"], item["facts"]["attacker"]
    before = [a for a in attempts.get((faction, sector), ()) if a["launched"] <= item["time"]]
    attack = before[-1] if before else None
    launched = any(step[0] == ATTACKING for step in facts.get("steps") or ()) or facts["phase"] == ATTACKING
    if not launched:
        return dict(news=False, routine=False, patch={}), True
    if not attack:
        # The log no longer reaches back that far. Use what the report recorded at the time.
        toll = [facts.get(k) or {} for k in ("lost", "destroyed")]
        ships, stations = (sum(t.get(k, 0) for t in toll) for k in ("ships", "stations"))
        return dict(news=bool(facts.get("reason") == "claimed" or facts.get("builder") or stations or ships >= FIGHT),
                    routine=False, patch={}), True
    end = attack["ended"] or clock
    seen = field.seen(db, run, sector, attack["launched"] - FRESH, end, clock)
    during = [p for p in seen if p["time"] >= attack["launched"] - 5]
    builder = next((p for p in reversed(during) if p["builders"].get(faction)), None)

    def strength(p):
        return size(p, faction), sum(size(p, f) for f in attack["defenders"])

    # Both fleets have to be in the same survey. The attackers' largest one can come after the defenders are gone.
    facing = [p for p in during if strength(p)[0] >= FLEET and strength(p)[1] >= DEFENCE]
    top = max(facing or during, key=strength, default=None)
    result = attack["outcome"] in ("foothold", "captured") or facts.get("reason") == "claimed"
    news = bool(result or builder or facing or attack["mine"] or fought(attack))
    patch = {}
    if news and facts["phase"] == ATTACKING and top:
        patch = _launch(item, attack, before, builder, bool(facing), top, during[-1], names)
    elif news and facts["phase"] == ENDING and builder and facts.get("reason") is None:
        patch = _building(item, attack, builder, names)
    elif facts.get("reason") == "claimed":
        patch = _again(item, before)
    if attack["mine"]:
        patch = dict(patch, facts=dict(patch.get("facts", {}), victim="player"))
    # The last losses and surveys can arrive after the order has ended.
    over = attack["ended"] is not None and clock - attack["ended"] >= FRESH
    return (dict(news=news, routine=uneventful(before[:-1]) and not news, patch=patch, open=not over),
            over and facts["phase"] != ATTACKING)


def _target(sector, holder, names):
    if holder == "ownerless":
        return f"the unclaimed sector of {sector}"
    return sector if holder in invasions.NOBODY else f"{sector}, held by {prose_name(holder, names)}"


def _launch(item, attack, before, builder, facing, top, latest, names):
    """An attack under way, with the two fleets and the prospect of a claim. Name only defenders that were seen."""
    faction, sector, holder = attack["faction"], attack["sector"], attack["holder"]
    who, The = faction_name(faction, names), sentence(prose_name(faction, names))
    adjective, n = battle.adjective(faction, names), len(before)
    nth = f"{ordinal(n)} assault" if n > 1 else "assault"
    ours = size(top, faction)
    present = sorted((f for f in attack["defenders"] if size(top, f)), key=lambda f: -size(top, f))
    if facing:
        against = battle.listing([battle.adjective(f, names) for f in present[:2]])
        title = f"{who} {_verb(faction, 'sends', 'send')} {ours} warships against {against} fleet{'s' if len(present) > 1 else ''} in {sector}"
    elif builder is latest:
        title = f"{who} {_verb(faction, 'moves', 'move')} to claim {sector}"
    else:
        title = item["title"]
    text = [f"{The} {_verb(faction, 'has', 'have')} launched {'its' if n > 1 and _verb(faction, 1, 0) else 'their' if n > 1 else 'an'} {nth} on {_target(sector, holder, names)}."]
    # Others can be there without an order to defend. Whose side they are on is not known.
    others = sorted((f for f in top["ships"] if f not in (faction, *present, *invasions.NOBODY) and size(top, f)), key=lambda f: -size(top, f))
    counted = lambda sides: battle.listing([f"{battle.number(size(top, f))} from {prose_name(f, names)}" for f in sides])
    text.append(f"At {at(top['time'])} a survey counted {battle.count(ours, adjective + ' warship')} there"
                + (f", against {counted(present)}." if present else f", and {counted(others[:2])}." if others else ", with no fleet to oppose them."))
    more = []
    if builder:
        more.append(f"A construction ship was in the sector at {at(builder['time'])}. A completed station would give the attackers a claim to it.")
    if n > 1 and all(a["outcome"] == "withdrew" for a in before[:-1]):
        more.append(f"{'The previous attempt' if n == 2 else f'All {battle.number(n - 1)} earlier attempts today'} ended in withdrawal.")
    return dict(title=title, body=" ".join(text) + ("\n\n" + " ".join(more) if more else ""), facts=dict(builder=bool(builder)))


def _building(item, attack, builder, names):
    """X4 can drop the order between two readings. The surveys still show what was going on."""
    faction, sector = attack["faction"], attack["sector"]
    lead, *rest = item["body"].split("\n\n")
    text = (f"{sentence(prose_name(faction, names))} ended {_verb(faction, 'its', 'their')} assault on {_target(sector, attack['holder'], names)}, after "
            f"{battle.elapsed(attack['ended'] - attack['launched'])}, but no withdrawal was reported. A construction ship was in the sector at {at(builder['time'])}. "
            "A completed station would give the attackers a claim to it.")
    return dict(title=f"{faction_name(faction, names)} {_verb(faction, 'brings', 'bring')} builders into {sector}",
                body="\n\n".join([text, *rest]), facts=dict(builder=True))


def _again(item, before):
    n = len(before)
    if n < 2 or any(a["outcome"] != "withdrew" for a in before[:-1]):
        return {}
    first, *rest = item["body"].split("\n\n")
    return dict(title=f"{item['title']} on {ordinal(n)} attempt",
                body="\n\n".join([f"{first} {_earlier(before)}", *rest]))


def _earlier(before):
    n = len(before) - 1
    return (f"The first attempt, at {at(before[0]['launched'])}, ended in withdrawal." if n == 1 else
            f"GalNet News recorded {battle.number(n)} earlier assaults there since {at(before[0]['launched'])}, and all of them ended in withdrawal.")


def _persistence(db, run, item, attempts, names):
    """A takeover after several failed assaults. This is what the failures were leading up to."""
    facts, sector = item["facts"], item["location"]
    stamp, faction = facts.get("last", item["time"]), facts["current"]
    before = [a for a in attempts.get((faction, sector), ()) if a["launched"] <= stamp]
    if (len(before) < 2 or stamp - (before[-1]["ended"] or stamp) > AFTER
            or any(a["outcome"] != "withdrew" for a in before[:-1])):
        return {}
    text = _earlier(before)
    site = None
    for source, cutoff in collection.sources(db, run, stamp):
        for raw, in db.execute("""SELECT after_value FROM events WHERE run=? AND kind='built' AND game_time BETWEEN ? AND ?
                AND json_extract(after_value,'$.sector')=? ORDER BY game_time""", (source, stamp - 2 * 3600, cutoff, sector)):
            e = json.loads(raw)
            if e.get("asset") == "station" and e["owner"] == faction and (not site or e["time"] > site["time"]):
                site = e
    if site:
        text += f" The faction opened a {station(site)} at {at(site['time'])}."
    lead, *rest = item["body"].split(". ", 1)
    public = {k: item[k] for k in ("title", "body")}
    return dict(title=f"{item['title']} on {ordinal(len(before))} attempt",
                body=f"{lead}. {text}" + ("\n\n" + rest[0] if rest else ""), facts=dict(public=public))
