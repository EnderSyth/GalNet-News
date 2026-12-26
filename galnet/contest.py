"""One continuing story for each sector whose control is in dispute.

The game reports a change of owner, a new station and an invasion separately. This module puts
them in order. It says that one act answered another only if X4's faction logic recorded the link.
"""
import json
import re

if __package__:
    from . import angles, battle, campaign, frontpage, invasions, war
    from .combat import UNKNOWN
    from .voice import _verb, faction_name, prose_name, sentence, shorten
    from .figures import money
else:
    import angles, battle, campaign, frontpage, invasions, war
    from combat import UNKNOWN
    from voice import _verb, faction_name, prose_name, sentence, shorten
    from figures import money

HOUR = 3600
SPAN = 8 * HOUR
SOURCES = ("Territory", "Intel", "Construction", "Capture")
TURNS = ("control", "launch", "retreat", "end")
EVENTS = (*TURNS, "lost", "captured")  # Bigger news than a routine station opening.
SECRET = ("launch", "retreat", "end", "guard", "order")
NOBODY = (None, "unknown", "ownerless")
FREE = "ownerless"
SHORT_NAMES = {"split": "Zyarth", "argon": "The Federation", "terran": "The Protectorate",
               "teladi": "The Company", "antigone": "The Republic", "boron": "The Queendom"}


def _beat(t, kind, f, o=None, **more):
    return dict(more, t=t, kind=kind, f=f, o=o)


def _from_article(item):
    facts, t = item.get("facts", {}), item["time"]
    if item["tag"] == "Territory" and facts.get("current") and facts.get("previous") != facts["current"]:
        yield _beat(facts.get("last", t), "control", facts["current"], facts.get("previous") or FREE)
    elif item["tag"] == "Intel" and "attacker" in facts:
        launched = False
        for phase, when, reason in facts.get("steps") or [[facts["phase"], t, facts.get("reason")]]:
            if phase == "beachhead":
                launched = True
                yield _beat(when, "launch", facts["attacker"], facts.get("victim"), first=facts.get("first", when),
                            reason=reason)
            elif phase == "retreat" or phase == "handoff" and launched:
                outcome = _beat(when, "retreat" if phase == "retreat" else "end", facts["attacker"],
                                first=facts.get("first", when), reason=reason)
                if when == t and facts.get("field"):
                    outcome.update(field=facts["field"], defenders=facts.get("defenders", []))
                yield outcome
    elif item["tag"] == "Construction" and facts.get("asset") == "station":
        if facts.get("openings"):
            for site in facts["openings"]:
                yield _beat(site["time"], "built", facts["owner"], what=site["what"], code=site["code"])
            return
        name = item["body"].split(" (")[0].lower()
        what = next((w for w in ("defence platform", "shipyard", "wharf", "factory") if w in name), "station")
        yield _beat(t, "built", facts["owner"], what=what, code=facts["code"])
    elif item["tag"] == "Capture" and facts.get("asset") == "station":
        yield _beat(t, "captured", facts["owner"], facts.get("previous"))


def _records(db, run, prior):
    """Defences by sector. A saved story carries those from before the load."""
    found = {}
    rows = [dict(sector=s, f=f, mark=m, against=a.split("+"), code=c, ships=n, first=t, timed=bool(k), live=e is None)
            for s, f, m, a, c, n, t, k, e in db.execute("""SELECT sector, faction, mark, against, code, ships, first,
                timed, ended FROM defence_plans WHERE run=? ORDER BY first""", (run,))]
    for sector, stories in prior.items():
        rows += [dict(d, sector=sector, live=False) for _, item in stories for d in item["facts"].get("defences", ())]
    for d in sorted(rows, key=lambda d: (not d["timed"], d["first"])):
        if not (against := [f for f in d["against"] if f != d["f"]]):
            continue  # Recorded before read_defences() dropped a faction's defence against itself.
        d["against"] = against
        known = found.setdefault(d["sector"], [])
        same = next((k for k in known if (k["f"], k["mark"]) == (d["f"], d["mark"])
                     and (k["first"] == d["first"] or not d["timed"])), None)
        if same:
            same.update(ships=max(same["ships"], d["ships"]), live=same["live"] or d["live"])
        else:
            known.append(dict(d))
    return found


def _holder(beats, t, now):
    """Who held the sector at a time, judging by the recorded changes."""
    changes = [b for b in beats if b["kind"] == "control"]
    past = [b for b in changes if b["t"] <= t]
    return past[-1]["f"] if past else changes[0]["o"] if changes else now


def _segment(beats, owner, live):
    """The latest run of events. An hour of quiet ends it unless the sector is unclaimed or under attack."""
    chain = [b for b in beats if b["kind"] not in ("built", "captured")]
    if not chain:
        return []
    start, attackers = chain[0]["t"], set()
    for before, after in zip(chain, chain[1:]):
        if before["kind"] == "launch":
            attackers.add(before["f"])
        elif before["kind"] in ("retreat", "end"):
            attackers.discard(before["f"])
        settled = _holder(beats, before["t"], owner) != FREE and not attackers & live
        if settled and after["t"] - before["t"] > HOUR:
            start, attackers = after["t"], set()
    return [b for b in beats if b["t"] >= start]


def _relevant(beats, defences=()):
    """Keep events between the factions that hold, lost or attack the sector."""
    parties = {f for b in beats if b["kind"] in TURNS for f in (b["f"], b["o"]) if f not in NOBODY}
    # Whoever destroys a holder's station affects its claim, even without a reported invasion.
    parties |= {b["o"] for b in beats if b["kind"] == "lost" and b["f"] in parties and b["o"] not in NOBODY}
    # A defender belongs even if the sector was unclaimed when the attack began.
    parties |= {f for d in defences if parties & {d["f"], *d["against"]} for f in (d["f"], *d["against"])}
    kept = [b for b in beats if b["kind"] in TURNS or b["f"] in parties
            and (b["kind"] != "lost" or b["o"] in parties)]
    return kept, parties


def _clock(t):
    return war._clock(t)


def _merge(beats):
    """Say once that a faction opened or lost several stations in a row."""
    merged = []
    for b in beats:
        last = merged[-1] if merged else None
        if (last and b["kind"] == last["kind"] and b["kind"] in ("built", "lost") and not b.get("answer")
                and (b["kind"] != "built" or b["t"] - last["t"] < 60)
                and not last.get("answer") and (b["f"], b["o"], b.get("what")) == (last["f"], last["o"], last.get("what"))):
            last.update(n=last.get("n", 1) + 1, until=b["t"])
        else:
            merged.append(dict(b))
    return merged


def _station_actions(beats, head):
    """Group adjacent actions for the prose only. Keep the headline event and all source records."""
    launches = any(b["kind"] == "launch" for b in beats)
    if head["kind"] == "lost" and head["o"] not in NOBODY and not head.get("n"):
        earlier = [b for b in beats if b["kind"] == "lost" and b["f"] == head["f"]
                   and b["o"] == head["o"] and b["t"] < head["t"]]
        if len(earlier) == 1 and not earlier[0].get("n"):
            earlier[0]["first_station"] = True
            head["second_station"] = True
        elif earlier:
            head["loss_number"] = 1 + sum(b.get("n", 1) for b in earlier)

    def eligible(b):
        return (b["kind"] in ("lost", "captured", "built") and not b.get("answer")
                and not (launches and b.get("what") == "factory"))

    grouped = []
    for b in beats:
        prev = grouped[-1] if grouped else None
        if (prev and eligible(prev) and eligible(b) and "pair" not in prev
                and prev["kind"] != b["kind"] and _subject(b) not in NOBODY and _subject(prev) == _subject(b)
                and b["t"] - prev.get("until", prev["t"]) <= HOUR):
            # A loss names the victim first. Only the destroyer can share the next verb.
            anchor = b if b is head else prev
            anchor["pair"] = (prev.copy(), b.copy())
            grouped[-1] = anchor
        else:
            grouped.append(b)
    return grouped


def _mark_repeats(beats):
    """The second station or order of a kind is another one, not the same news again."""
    seen = set()
    for b in beats:
        if b["kind"] in ("lost", "captured", "built", "order"):
            key = b["kind"], b["f"], b["o"], b.get("what")
            b["again"] = key in seen
            seen.add(key)


def _tries(beats, f, sector, timeline, until):
    """Attack orders and how each ended, from the invasion log or else from the reports."""
    logged = invasions.history(timeline.get((f, sector), ()), until) if timeline else []
    told = []
    for b in beats:
        if b["f"] == f and b["t"] <= until:
            if b["kind"] == "launch":
                told.append(dict(start=b["t"], phase=None, reason=None))
            elif b["kind"] in ("retreat", "end") and told and not told[-1]["phase"]:
                told[-1].update(phase=invasions.RETREATING if b["kind"] == "retreat" else invasions.ENDING, reason=b.get("reason"))
    return logged if len(logged) >= len(told) else told


class _Teller:
    """Turns ordered events into sentences. All claims come from the events alone."""

    def __init__(self, sector, beats, owner, names):
        self.sector, self.beats, self.owner, self.names = sector, beats, owner, names

    def name(self, f):
        return faction_name(f, self.names)

    def subject(self, f, short=False):
        if short and f in SHORT_NAMES:
            return SHORT_NAMES[f]
        return sentence(prose_name(f, self.names))

    def renewed(self, b):
        return any(x["f"] == b["f"] and x["kind"] == "launch" and x["t"] < b["t"] for x in self.beats)

    def threat(self, against, t):
        if len(against) > 1:
            return "invasion plans by " + battle.listing([self.name(f) for f in against])
        launched = any(b["kind"] == "launch" and b["f"] == against[0] and b["t"] <= t + 60 for b in self.beats)
        return f"the {battle.adjective(against[0], self.names)} invasion" if launched else f"{battle.adjective(against[0], self.names)} invasion plans"

    def former(self, b):
        return "derelict" if b["o"] in NOBODY else battle.adjective(b["o"], self.names)

    def returning(self, b):
        return any(x["kind"] == "control" and x["o"] == b["f"] and x["t"] < b["t"] for x in self.beats)

    def prior_claim(self, b):
        """Tie an attack to an observed change of control, never infer a motive."""
        change = next((x for x in reversed(self.beats) if x["kind"] == "control" and x["t"] < b["t"]), None)
        return change if change and change["f"] == self.owner else None

    def unclaimed(self, b):
        if b["kind"] != "control" or b["o"] != FREE:
            return None
        last = next((x for x in reversed(self.beats) if x["kind"] == "control" and x["t"] < b["t"]), None)
        return last if last and last["f"] == FREE else None

    def attack(self, b):
        who, f, s = self.subject(b["f"]), b["f"], self.sector
        again = self.renewed(b)
        order = f"{who} ordered {_verb(f, 'its', 'their')} warships {'back ' if again else ''}into {s}"
        claim = self.prior_claim(b)
        if claim and self.owner not in (*NOBODY, f):
            gap = b["t"] - claim["t"]
            verb = "reclaimed" if self.returning(claim) else "took control of"
            when = battle.elapsed(gap)
            if 60 <= gap < 15 * 60:
                when = "just " + when
            return f"{order} {when} after {prose_name(self.owner, self.names)} {verb} it."
        if self.owner == FREE:
            return f"{order}. No faction currently holds the sector."
        if self.owner not in (*NOBODY, f):
            return f"{order}, held by {prose_name(self.owner, self.names)}."
        return order + "."

    def title(self, b):
        s, f, who = self.sector, b["f"], self.name(b["f"])
        v = lambda one, many: _verb(f, one, many)
        if b["kind"] == "control":
            if f == FREE:
                return f"{self.name(b['o'])} {_verb(b['o'], 'loses', 'lose')} control of {s}"
            if self.returning(b):
                return f"{who} {v('retakes', 'retake')} {s}"
            return f"{who} {v('claims', 'claim')} {s}" if b["o"] == FREE else \
                f"{who} {v('takes', 'take')} {s} from {self.name(b['o'])}"
        if b["kind"] == "launch":
            if self.renewed(b):
                return f"{who} {v('renews', 'renew')} bid for {s}"
            return f"{who} {v('launches', 'launch')} an invasion of {s}"
        if b["kind"] == "retreat":
            if self.renewed(b) and any(x["kind"] == "retreat" and x["f"] == f and x["t"] < b["t"] for x in self.beats):
                if self.owner not in (*NOBODY, f):
                    hold = _verb(self.owner, "holds", "hold")
                    return f"{SHORT_NAMES.get(self.owner, self.name(self.owner))} {hold} {s} as {who} {v('pulls', 'pull')} back again"
                return f"{who} {v('withdraws', 'withdraw')} again from {s}"
            return f"{who} {v('pulls', 'pull')} back from {s}"
        if b["kind"] == "end":
            return f"{who} {v('gains', 'gain')} a foothold in {s}" if b["reason"] == "claimed" else \
                f"{who} {v('ends', 'end')} the operation in {s}"
        if b["kind"] == "captured":
            return f"{who} {v('acquires', 'acquire')} {self.former(b)} station in {s}"
        if b["kind"] == "lost":
            if b.get("second_station"):
                return f"{who} {v('loses', 'lose')} second station in {s}"
            what = "station" if b.get("n", 1) == 1 else "stations"
            return f"{who} {v('loses', 'lose')} {what} in the struggle for {s}"
        # A platform ordered before a takeover can open under a different flag.
        holder = _holder(self.beats, b["t"], self.owner)
        if holder != f:
            if holder == FREE:
                s = f"unclaimed {s}"
            elif holder == "player":
                s = f"{s}, held by {prose_name(holder, self.names)}"
            elif holder not in NOBODY:
                s = f"{battle.adjective(holder, self.names)}-held {s}"
            if b["kind"] == "guard":
                return f"{who} {v('assigns', 'assign')} {battle.count(b['ships'], 'lead ship')} to {s}"
            action = v("opens", "open") if b["kind"] == "built" else v("orders", "order")
            return f"{who} {action} a defence platform in {s}"
        against = b["against"]
        foe = f" against {self.name(against[0])}" if len(against) == 1 else ""
        return f"{who} {v('reinforces', 'reinforce') if b['kind'] == 'guard' else v('fortifies', 'fortify')} {s}{foe}"

    def station_action(self, b):
        n = b.get("n", 1)
        if b["kind"] == "captured":
            return f"acquired {'another' if b.get('again') else battle.article(self.former(b))} {self.former(b)} station"
        if b["kind"] == "lost":
            noun = battle.adjective(b["f"], self.names) + " station"
            if b.get("first_station"):
                return "destroyed the first station"
            if b.get("second_station"):
                return f"destroyed a second {noun}"
            if b.get("loss_number"):
                nth = angles.ordinal(b["loss_number"])
                article = "an" if nth.startswith(("eighth", "8", "11", "18")) else "a"
                return f"destroyed {article} {nth} {noun}"
            stations = (f"{'another' if b.get('again') else battle.article(noun)} {noun}" if n == 1 else
                        battle.count(n, "more " * b.get("again", False) + noun))
            return f"destroyed {stations}"
        what = f"{'another' if b.get('again') else 'a'} {b['what']}" if n == 1 else battle.number(n) + " more" * b.get("again", False) + " " + (
            "factories" if b["what"] == "factory" else b["what"] + ("es" if b["what"] == "wharf" else "s"))
        return f"opened {what}"

    def told(self, b, who, first=False, attempts=()):
        """The dateline already tells the reader when the latest event happened."""
        f = b["f"]
        s = self.sector if first else "the sector"
        there = f"in {self.sector}" if first else "there"
        if b["kind"] == "control":
            if f == FREE:
                return f"{who} lost control of {s}, leaving it unclaimed."
            verb = "retook" if self.returning(b) else "claimed" if b["o"] == FREE else "took"
            source = "" if b["o"] in NOBODY else f" from {prose_name(b['o'], self.names)}"
            text = f"{who} {verb} {s}{source}."
            if first and (vacant := self.unclaimed(b)):
                text += f" The sector had gone unclaimed for {battle.elapsed(b['t'] - vacant['t'])}."
            return text
        if b["kind"] == "launch":
            if first:
                return self.attack(b)
            if self.prior_claim(b) and self.owner not in (*NOBODY, f):
                return self.attack(b)
            action = "return" if self.renewed(b) else "attack"
            return f"At {_clock(b['t'])}, {battle.adjective(f, self.names)} warships received orders to {action}."
        if b["kind"] == "retreat":
            earlier = [x for x in self.beats if x["kind"] == "retreat" and x["f"] == f and x["t"] < b["t"]]
            if first and earlier and self.renewed(b) and len(attempts) <= 2:
                order = "a second withdrawal" if len(earlier) == 1 else "another withdrawal"
                text = f"{who} {_verb(f, 'has', 'have')} ordered {order} from {s}."
                if b.get("reason") == "expired":
                    again = "As in the first assault, the" if len(earlier) == 1 and earlier[0].get("reason") == "expired" else "The"
                    text += f" {again} fleet ran out of time to establish a station."
                return text
            why = " after failing to establish a station in time" if b.get("reason") == "expired" else ""
            return f"{who} began withdrawing{' from ' + s if first else ''}{why}."
        if b["kind"] == "end":
            if b.get("reason") == "claimed":
                return f"{who} established a station {there} capable of claiming the sector."
            why = " because the sector was no longer a target" if b.get("reason") == "invalid" else ""
            return f"{who} stood down the invasion force {there}{why}."
        if b["kind"] == "guard":
            return f"{who} assigned {battle.count(b['ships'], 'lead ship')} to defend {s} in response to {self.threat(b['against'], b['t'])}."
        if b["kind"] == "order":
            return f"{who} ordered {'another' if b.get('again') else 'a'} defence platform {there} in response to {self.threat(b['against'], b['t'])}."
        if "pair" in b:
            a, c = b["pair"]
            link = ", then " if a.get("until", a["t"]) < c["t"] else " and "
            place = f" in {self.sector}" if first else ""
            return f"{who} {self.station_action(a)}{place}{link}{self.station_action(c)}."
        if b["kind"] == "lost" and b["o"] in NOBODY:
            who = "An unidentified attacker"
        text = f"{who} {self.station_action(b)} {there}"
        if b.get("answer"):
            text += f", ordered in response to {self.threat(b['answer'], b['t'])}"
        return text + "."


def _headline(beats):
    """Neither routine construction nor an operation dropping off the list can displace bigger news."""
    for i in reversed(range(len(beats))):
        b = beats[i]
        if b["kind"] in ("guard", "order"):
            # An assignment is a detail once a station falls, control changes or a fleet pulls out.
            turn = next((x for x in reversed(beats[:i]) if x["kind"] in EVENTS), None)
            if turn and turn["kind"] != "launch":
                continue
        if b["kind"] == "built" and not b.get("answer"):
            # Openings are supporting notices while the sector is in play.
            # Later construction can still revive a settled sector story.
            if b.get("n", 1) == 1 or any(x["kind"] in EVENTS and b["t"] - x.get("until", x["t"]) < HOUR
                                         for x in beats[:i]):
                continue
        if b["kind"] == "end":
            prior = next((x for x in reversed(beats[:i]) if x["kind"] in TURNS), None)
            if prior and prior["kind"] == "control" and prior["f"] == b["f"]:
                continue
        return b
    return beats[-1]


def _battle_leads(head, losses):
    """An hour of serious fighting outranks the routine openings it overlaps."""
    if head["kind"] != "built" or head.get("answer") or not losses.get("last"):
        return False
    if head["t"] - losses["last"] >= HOUR:
        return False
    recent = losses.get("recent") or dict(ships=sum(s["ships"] for s in losses["sides"].values()),
                                          credits=losses["credits"])
    return frontpage.importance("Losses", recent) == "Major"


def _published(beats, losses):
    head = _headline(_merge(beats))
    if _battle_leads(head, losses):
        return losses["last"]
    return max(head.get("until", head["t"]), losses["last"])


def _subject(b):
    return b["o"] if b["kind"] == "lost" or b["kind"] == "control" and b["f"] == FREE else b["f"]


def _timeline(sector, beats, owner, names, end, assaults=()):
    """Use individual observations before prose merges nearby station losses."""
    grouped = {(a["attacker"], t) for a in assaults for t in (a["start"], a["end"])}
    events = [b for b in beats if b["t"] <= end and b["kind"] in (*EVENTS, "built")
              and not (b["kind"] in ("launch", "retreat", "end") and (b["f"], b["t"]) in grouped)]
    if not events or len(events) < 2 and not assaults:
        return []
    say = _Teller(sector, events, owner, names)
    if len(events) > 6:
        # Preserve the endpoints and prefer station losses over routine openings.
        middle = sorted(events[1:-1], key=lambda b: (b["kind"] != "lost", b["kind"] == "built", -b["t"]))
        events = [events[0], *sorted(middle[:4], key=lambda b: b["t"]), events[-1]]
    steps = []
    for b in events:
        who = _subject(b)
        subject = battle.adjective(who, names) if who not in NOBODY else "Unidentified"
        if b["kind"] == "launch":
            text = f"{subject} warships received orders to attack."
        elif b["kind"] == "retreat":
            text = f"{subject} forces began withdrawing."
        elif b["kind"] == "end" and b.get("reason") != "claimed":
            text = f"{subject} forces stood down."
        elif b["kind"] == "lost":
            text = f"{subject} forces {say.station_action(b)}."
        elif b["kind"] in ("built", "captured"):
            text = f"{subject} {say.station_action(b)}."
        else:
            text = say.told(b, say.subject(who))
        steps.append(dict(time=b["t"], text=text))
    return steps


def _campaign(say, head, attempts):
    """After three attacks the pattern matters more than each order. The reports below keep the detail."""
    f, names, beats = head["f"], say.names, say.beats
    adjective, n = battle.adjective(f, names), len(attempts)
    span = battle.elapsed(attempts[-1]["start"] - attempts[0]["start"])
    done = attempts if head["kind"] == "retreat" else attempts[:-1]
    tense = "was" if head["kind"] == "retreat" else "is"
    summary = f"It {tense} the {angles.ordinal(n)} {adjective} attack there in {span}."
    if done and all(e["phase"] == invasions.RETREATING for e in done):
        which = f"All {battle.number(n)}" if len(done) == n else f"The previous {battle.number(len(done))}"
        summary += f" {which} ended in withdrawal."
    # Keep the count with its antecedent. Rank confirmed control changes
    # above station losses, and station losses above uncompleted orders.
    yield 0, summary
    changes = [b for b in beats if b["kind"] == "control"]
    for lost, won in zip(changes, changes[1:]):
        if lost["f"] == FREE and won["f"] == lost["o"]:
            yield .25, f"{say.subject(won['f'])} retook the sector {battle.elapsed(won['t'] - lost['t'])} after losing control."
            break
    else:
        for b in changes:
            yield .25, say.told(b, say.subject(_subject(b)))
    fallen = {}
    for b in beats:
        if b["kind"] == "lost" and b["o"] not in NOBODY:
            fallen[b["o"], b["f"]] = fallen.get((b["o"], b["f"]), 0) + b.get("n", 1)
    for (by, owner), count in fallen.items():
        yield 1, f"{battle.adjective(by, names)} forces have destroyed {battle.count(count, battle.adjective(owner, names) + ' station')} there."
    ordered = {b["code"] for b in beats if b["kind"] == "order" and b["f"] == say.owner and b["against"] == [f]}
    if ordered:
        yield 2, (f"{say.subject(say.owner)} ordered {battle.count(len(ordered), 'defence platform')} "
               f"in response to {say.threat([f], 1e18)}.")


def _repeats(body):
    told = re.split(r"(?<=[.])\s+", body)
    return len(told) != len(set(told))


def _guard(b):
    return b["kind"] == "guard" and (b["f"], tuple(b["against"]), b["ships"])


def _pattern(say, head, f, tries):
    """Two or more attacks by one faction, told once instead of order by order."""
    adjective, n = battle.adjective(f, say.names), len(tries)
    span = battle.elapsed(tries[-1]["start"] - tries[0]["start"])
    closed = tries
    if head["kind"] == "end" and head["f"] == f:
        text, closed = f"It was the {angles.ordinal(n)} {adjective} attack there in {span}.", tries[:-1]
    else:
        text = f"{say.subject(f)} ordered {battle.count(n, 'attack')} there in {span}."
        if tries[-1]["phase"] != invasions.RETREATING:
            closed = tries[:-1]
    if closed and all(a["phase"] == invasions.RETREATING for a in closed):
        m = len(closed)
        which = ("Both" if m == 2 else f"All {battle.number(m)}") if m == n else \
            "The first" if m == 1 else f"The {'previous' if head['kind'] == 'end' and head['f'] == f else 'first'} {battle.number(m)}"
        expired = all(a.get("reason") == "expired" for a in closed)
        text += f" {which} ended in withdrawal{' before the fleet could establish a station' if expired else ''}."
    return text


def _recap(say, head, tries):
    """Keep the turns that explain today's position. Minor construction stays in dispatches."""
    beats = say.beats
    if head["kind"] == "control":
        # Lead with the recapture, then group the same owner's construction.
        beats = [b for b in beats if b is not head]
    claim = say.prior_claim(head) if head["kind"] == "launch" else None
    mentioned = {_subject(head)}
    if head["kind"] != "control":
        mentioned.add(say.owner)
    launches = [b for b in beats if b["kind"] == "launch"]
    attempts = [b for b in launches if b["f"] == head["f"]]
    repeated = head["kind"] in ("launch", "retreat") and len(attempts) > 1
    built = {(b["f"], b["code"]) for b in beats if b["kind"] == "built" and b.get("answer")}
    i, patterns, guards = 0, set(), {_guard(head)}
    while i < len(beats):
        b = beats[i]
        i += 1
        if b is head:
            continue
        f = _subject(b)
        if b["kind"] in ("launch", "retreat", "end") and f in tries:
            if f not in patterns:
                patterns.add(f)
                mentioned.add(f)
                yield _pattern(say, head, f, tries[f])
            continue
        if b["kind"] == "guard":
            if _guard(b) in guards or (head["kind"] == "guard" and _guard(b)[:2] == _guard(head)[:2]):
                continue
            guards.add(_guard(b))
        who = say.subject(f, short=f in mentioned)
        if b["kind"] == "order" and (f, b["code"]) in built:
            continue
        if b["kind"] == "built" and launches and not b.get("answer") and b["what"] == "factory":
            continue
        if b["kind"] == "control" and b["f"] == FREE and any(
                say.unclaimed(c) is b and c["f"] == b["o"] for c in say.beats):
            # The recapture explains the interruption in control.
            continue
        mentioned.add(f)
        follow = beats[i] if i < len(beats) else None
        if repeated and b["kind"] in ("launch", "retreat") and f == head["f"]:
            if b is attempts[0]:
                holder = _holder(say.beats, b["t"], say.owner)
                if holder == FREE:
                    yield f"No one held {say.sector} when the {battle.adjective(f, say.names)} fleet first received orders to attack."
                elif holder not in NOBODY and holder != say.owner:
                    yield f"{say.subject(holder)} held the sector when the first attack order came."
                if head["kind"] == "launch" and follow and follow["kind"] == "retreat" and follow["f"] == f:
                    reason = " without establishing a station" if follow.get("reason") == "expired" else ""
                    yield f"{sentence(battle.elapsed(follow['t'] - b['t']))} later, the fleet began pulling back{reason}."
            continue
        if (b["kind"] == "launch" and follow and follow is not head and follow["kind"] == "end"
                and follow["f"] == f and follow.get("reason") not in ("claimed", "invalid")):
            side = battle.adjective(f, say.names)
            gap = battle.elapsed(follow["t"] - b["t"])
            yield f"At {_clock(b['t'])}, {side} warships received orders to attack. The force stood down {gap} later."
            i += 1
            continue
        if (b["kind"] == "control" and f != FREE and follow and follow is not head and follow["kind"] == "lost"
                and follow["o"] == f and not follow.get("pair") and not follow.get("second_station")):
            link = " and " if b["t"] == follow["t"] else ", then "
            yield f"{say.told(b, who)[:-1]}{link}{say.station_action(follow)}."
            i += 1
            continue
        if (b["kind"] == "built" and follow and follow is not head and follow["kind"] == "built"
                and b["what"] == follow["what"] == "defence platform" and f != follow["f"]
                and not any(x.get(k) for x in (b, follow) for k in ("pair", "n", "answer", "again"))):
            yield f"{who} and {prose_name(follow['f'], say.names)} each opened a defence platform."
            i += 1
            continue
        if b["kind"] == "launch" and follow and follow["kind"] == "retreat" and follow["f"] == f:
            if follow is head:
                # The withdrawal is already in the lead.
                yield f"The order to attack had come {battle.elapsed(follow['t'] - b['t'])} earlier."
            else:
                unclaimed = _holder(beats, b["t"], say.owner) == FREE
                adjective = battle.adjective(f, say.names)
                start = ("When the first attack order came, the sector was unclaimed."
                         if unclaimed and b is launches[0] else f"{who} had already made a bid for the sector.")
                gap = sentence(battle.elapsed(follow["t"] - b["t"]))
                why = " It had run out of time to establish a station." if follow.get("reason") == "expired" else ""
                if head["kind"] == "lost" and head["o"] == f and head["t"] - follow["t"] >= 60:
                    yield f"The {adjective} fleet began pulling back {gap.lower()} into the assault. The fighting continued after the withdrawal order."
                else:
                    yield f"{start} {gap} later, the {adjective} fleet began pulling back.{why}"
            i += 1
            continue
        if b["kind"] == "control" and b["f"] != FREE and follow and follow is not head and (
                follow["kind"] == "built" and follow["f"] == f and not follow.get("answer")
                and not follow.get("n") and not follow.get("pair") and _clock(follow["t"]) == _clock(b["t"])):
            i += 1
            order = beats[i] if i < len(beats) else None
            another = (order and order is not head and order["kind"] == "order" and order["f"] == f
                    and follow["what"] == "defence platform" and order["code"] != follow["code"]
                    and _clock(order["t"]) == _clock(b["t"]))
            if b is claim:
                text = f"{who} brought a {follow['what']} online"
            else:
                if repeated and attempts[0]["t"] < b["t"] < attempts[-1]["t"] and say.returning(b):
                    subject = prose_name(f, say.names) if who.startswith("The ") else who
                    text = f"By the next assault, {subject} had retaken the sector"
                else:
                    text = say.told(b, who)[:-1]
                text += (", " if another else " and ") + f"opened a {follow['what']}"
            if another:
                text += f" and ordered another in response to {say.threat(order['against'], order['t'])}"
                i += 1
            yield text + "."
            continue
        if b is claim and say.owner not in (*NOBODY, head["f"]):
            if _holder(beats, head.get("first", head["t"]), say.owner) == FREE and not say.renewed(head):
                yield f"The sector was still unclaimed when the first reports of {battle.adjective(head['f'], say.names)} preparations emerged."
            continue
        if not repeated and b["kind"] == "control" and any(say.prior_claim(x) is b and x["f"] != f for x in launches):
            continue
        if b["kind"] == "built" and not launches and follow and follow is not head and (
                follow["kind"] == "built" and f == follow["f"] and not b.get("n") and not follow.get("n")
                and not b.get("answer") and not follow.get("answer") and not b.get("pair") and not follow.get("pair")):
            yield f"{who} opened a {b['what']} there, followed by a {follow['what']}."
            i += 1
            continue
        if (b["kind"] == head["kind"] == "lost" and b.get("n") == 2 and not b.get("again")
                and not b.get("pair") and b["f"] == head["f"] and b["o"] == head["o"]
                and _clock(b["t"]) != _clock(b["until"])):
            yield f"The first two {battle.adjective(b['f'], say.names)} stations fell at {_clock(b['t'])} and {_clock(b['until'])}."
        else:
            yield say.told(b, who)


def _casualties(losses, names, head, beats):
    sides = losses["sides"]
    if not sides:
        return ""
    if head["kind"] != "built" and (highlight := campaign.highlight(losses, names)):
        return highlight
    # Do not attribute an earlier loss to a renewed offensive.
    prefix = ""
    if head["kind"] in ("launch", "retreat"):
        attacks = [b for b in beats if b["kind"] == "launch" and b["f"] == head["f"]]
        if attacks and losses["last"] < attacks[-1]["t"]:
            withdrew = any(b["kind"] == "retreat" and b["f"] == head["f"] and b["t"] < losses["start"] for b in beats)
            prefix = "Between the two assaults, " if withdrew and len(attacks) == 2 else "Before the latest attack order, "
    if not prefix and losses.get("period"):
        first, last = losses["period"]
        if last - first >= 60:
            prefix = f"From {_clock(first)} to {_clock(last)}, "
    if len(sides) == 1:
        victim, side = next(iter(sides.items()))
        attacker = losses.get("attacker")
        if attacker:
            noun = battle.adjective(victim, names) + " ship"
            ships = f"{battle.article(noun)} {noun}" if side["ships"] == 1 else battle.count(side["ships"], noun)
            text = f"{prefix}{battle.adjective(attacker, names)} forces destroyed {ships}"
        else:
            text = sentence(f"{prefix}{prose_name(victim, names)} lost {war._toll(side)}")
        if side["credits"]:
            text += f" worth {'at least' if side['unpriced'] else 'an estimated'} {money(side['credits'])}"
        return text + "."
    ranked = sorted(sides.items(), key=lambda x: -x[1]["credits"])
    if losses.get("attacker"):
        # Both victims fell to one faction. Naming it matters more than two separate tolls.
        parts = [battle.count(side["ships"], battle.adjective(f, names) + " ship") for f, side in ranked]
        text = f"{prefix}{battle.adjective(losses['attacker'], names)} forces destroyed {battle.listing(parts)}."
    else:
        text = sentence(f"{prefix}{battle.listing([f'{prose_name(f, names)} lost {war._toll(side)}' for f, side in ranked])}.")
    if losses["credits"]:
        estimate = "at least" if any(side["unpriced"] for side in sides.values()) else "an estimated"
        text += f" The ships were worth {estimate} {money(losses['credits'])} in total."
    return text


def _write(sector, beats, owner, names, losses, standing=(), preparing=(), timeline=None, notes=None):
    """Lead with the outcome or a decisive loss, then explain how control changed."""
    if losses["sides"]:
        losses = dict(losses, period=(beats[0]["t"], _published(beats, losses)))
    beats = _merge(beats)
    head = _headline(beats)
    say = _Teller(sector, beats, owner, names)
    summary = campaign.siege(say, head)
    if not summary:
        attack = campaign.withdrawal(say, losses) or campaign.assault_lead(say, losses)
        if attack:
            attacker = next(b["f"] for b in beats if b["kind"] == "launch")
            if len(_tries(beats, attacker, sector, timeline, head["t"])) <= 2:
                summary = attack
    if summary:
        title, opening = summary
        if notes is not None:
            until = _published(beats, losses)
            notes.extend(dict.fromkeys(say.told(b, say.subject(b["f"])) for b in beats
                                       if b["kind"] == "order" and b["t"] <= until))
            notes.extend(f"{say.subject(f)} {_verb(f, 'is', 'are')} preparing an invasion." for f, _ in preparing)
        detail = campaign.highlight(losses, names)
        if detail in opening:
            detail = ""
        return title, shorten(opening + ("\n\n" + detail if detail else ""), names)
    if head["kind"] == "built" and not head.get("answer"):
        f = head["f"]
        action = say.station_action(head)
        battle_first = _battle_leads(head, losses)
        casualties = _casualties(losses, names, head, beats)
        if battle_first:
            ships = sum(side["ships"] for side in losses["sides"].values())
            if len(losses["sides"]) == 1:
                victim = next(iter(losses["sides"]))
                title = f"{say.name(victim)} {_verb(victim, 'loses', 'lose')} {battle.count(ships, 'ship')} in {sector}"
            else:
                title = f"{ships} ships lost in fighting in {sector}"
            body = casualties
        else:
            title = f"{say.name(f)} {_verb(f, 'opens', 'open')} {action.removeprefix('opened ')} within a minute in {sector}"
            body = f"{say.subject(f)} {action} in {sector}."
        # The last major event explains why the sector is worth watching.
        earlier = [b for b in beats if b["kind"] in EVENTS and b["t"] < head["t"]]
        if earlier and not battle_first:
            past = _headline(earlier)
            actor = _subject(past)
            text = say.told(past, say.subject(actor, short=actor == f))
            if text.startswith(("The ", "An ")):
                text = text[0].lower() + text[1:]
            body += f" {sentence(battle.elapsed(head['t'] - past.get('until', past['t'])))} earlier, {text}"
        if any(b["kind"] == "built" and b["f"] == f and b["what"] == "defence platform"
               and b["t"] < head["t"] for b in beats):
            body += f" {say.subject(f, True)} had already opened a defence platform there."
        if earlier and not battle_first and past["kind"] == "control" and past["f"] == owner:
            pass  # The change of control already says who holds it.
        elif owner not in NOBODY:
            body += f" {say.subject(owner)} {_verb(owner, 'holds', 'hold')} the sector."
        elif owner == FREE:
            body += " The sector remains unclaimed."
        if battle_first and head.get("until", head["t"]) <= losses["last"]:
            body += f"\n\n{say.subject(f)} also {action} in {sector}."
        elif not battle_first and casualties:
            body += "\n\n" + casualties
        return title, shorten(body, names)
    lead = dict(head, against=head["answer"]) if head["kind"] == "built" else head
    # Dispatches can expire, or be folded into an earlier story. Count orders
    # from the same save-bounded history as the invasion panel, as of this beat.
    attempts = []
    if timeline and head["kind"] in ("launch", "retreat"):
        attempts = invasions.history(timeline.get((head["f"], sector), ()), head["t"])
        stamp = "start" if head["kind"] == "launch" else "end"
        if attempts and attempts[-1][stamp] != head["t"]:
            attempts = []
    # Other headlines leave each faction's repeated attacks to one summary.
    tries = {}
    for f in {b["f"] for b in beats if b["kind"] == "launch"}:
        if sum(b["kind"] == "launch" and b["f"] == f for b in beats) > 1 and not (
                head["kind"] in ("launch", "retreat") and head["f"] == f):
            tries[f] = _tries(beats, f, sector, timeline, head["t"])
    _mark_repeats(beats)
    # Campaign summaries total all station losses separately.
    say = _Teller(sector, beats if len(attempts) >= 3 else _station_actions(beats, head), owner, names)
    opening = say.told(head, say.subject(_subject(head)), first=True, attempts=attempts)
    takeover = None
    if head["kind"] == "control" and timeline and head["f"] == owner and owner not in NOBODY:
        orders = timeline.get((owner, sector), ())
        past = invasions.history(orders, head["t"])
        if (len(past) >= 2 and past[-1]["end"] is None
                and any(b["kind"] == "launch" and b["f"] == owner and b["t"] == past[-1]["start"] for b in beats)):
            nth = angles.ordinal(len(past))
            takeover = f"{say.name(owner)} {_verb(owner, 'takes', 'take')} {sector} on {nth} attempt"
            delay = head["t"] - past[-1]["start"]
            when = f" {battle.elapsed(delay)} into the assault" if delay >= 60 and any(
                b["time"] == past[-1]["start"] and b["timed"] for b in orders) else ""
            source = "the previously unclaimed sector" if head["o"] == FREE else "the sector"
            if head["o"] not in NOBODY:
                source += f" from {prose_name(head['o'], names)}"
            opening = f"{say.subject(owner)} took control of {source}{when}."
            if all(a["phase"] == invasions.RETREATING for a in past[:-1]):
                prior = "attempt" if len(past) == 2 else battle.count(len(past) - 1, "attempt")
                opening += f" The previous {prior} ended in withdrawal."
    if head["kind"] not in ("control", "launch"):
        if owner == FREE:
            opening += " The sector remains unclaimed."
        elif owner not in NOBODY and owner != _subject(head):
            opening += f" {say.subject(owner)} {_verb(owner, 'remains', 'remain')} in control."
    lines = [(0, 0, opening)]
    if len(attempts) >= 3:
        lines.extend((1, priority, text) for priority, text in _campaign(say, head, attempts))
    elif takeover:
        lines.extend((1, 1, say.told(b, say.subject(_subject(b)))) for b in beats if b["kind"] in ("lost", "captured"))
    else:
        lines.extend((1, 1, text) for text in _recap(say, head, tries))
    lines.append((1, 0, _casualties(losses, names, head, beats)))
    now = []
    for d in standing:
        now.append(f"{say.subject(d['f'])} {_verb(d['f'], 'has', 'have')} {battle.count(d['ships'], 'lead ship')} assigned to its defence "
                   f"in response to {say.threat(d['against'], 1e18)}.")
    for f, since in preparing:
        renewed = any(b["kind"] == "retreat" and b["f"] == f and b["t"] < since for b in beats)
        if renewed:
            now.append(f"Preparations for another {battle.adjective(f, names)} invasion are under way.")
        else:
            now.append(f"{say.subject(f)} {_verb(f, 'is', 'are')} preparing an invasion.")
    lines += [(2, 2, line) for line in now]
    title = say.title(lead)
    if head["kind"] == "lost" and head["f"] == owner and owner not in NOBODY:
        lost = sum(b.get("n", 1) for b in beats if b["kind"] == "lost" and b["f"] == owner)
        if lost >= 2 and not head.get("second_station"):
            title = f"{say.name(owner)} {_verb(owner, 'holds', 'hold')} {sector} despite losing {lost} stations"
    attacks = len(attempts)
    if attacks >= 3 and head["kind"] == "retreat" and owner not in (*NOBODY, head["f"]):
        title = f"{say.name(owner)} {_verb(owner, 'holds', 'hold')} {sector} through {angles.ordinal(attacks)} {battle.adjective(head['f'], names)} attack"
    elif attacks >= 3 and head["kind"] == "launch":
        title = f"{say.name(head['f'])} {_verb(head['f'], 'orders', 'order')} {angles.ordinal(attacks)} assault on {sector}"
    return takeover or title, shorten(angles.compose(lines, angles.CAMPAIGN_WORDS, notes, names), names)


def _principals(beats, owner, losses=None):
    """Who the story is about: the holder, every attacker and both sides of the headline event."""
    head = _headline(_merge(beats))
    found = {owner, *(b["f"] for b in beats if b["kind"] == "launch")}
    if losses and _battle_leads(head, losses):
        found.update(losses["sides"])
        found.add(losses.get("attacker"))
    else:
        found.update((head["f"], head["o"]))
    return sorted(f for f in found if f not in NOBODY)


_losses = campaign.losses


def _tenure(beats, owner, last):
    """Who held the sector and for how long, for the chart."""
    spans, start = [], beats[0]["t"]
    for b in (b for b in beats if b["kind"] == "control"):
        if b["t"] - start >= 60:
            spans.append([b["o"], start, b["t"]])
        start = b["t"]
    if owner not in (None, "unknown"):
        spans.append([owner, start, max(last, start)])
    return spans


def _qualifies(beats):
    # All the stages of one invasion come from a single report, which can tell them alone.
    reports = {("invasion", b["f"]) if b["kind"] in ("launch", "retreat", "end") else i for i, b in enumerate(beats)}
    return len(reports) > 1 and any(b["kind"] in ("control", "launch") for b in beats)


def update(db, run, clock, owners, names, repaired=()):
    """Yield new and changed stories as an article ID to replace, or None, and the article."""
    beats, prior = {}, {}
    timeline = local = None
    for key, raw in db.execute(f"""SELECT id, original FROM edition_articles WHERE run=? AND status!='source'
            AND json_extract(original,'$.tag') IN ({','.join('?' * (len(SOURCES) + 1))})
            AND json_extract(original,'$.time')>? ORDER BY json_extract(original,'$.time'), id""",
                               (run, *SOURCES, "Contest", clock - SPAN)).fetchall():
        item = json.loads(raw)
        if item["location"] == UNKNOWN:
            continue
        if item["tag"] == "Contest":
            prior.setdefault(item["location"], []).append((key, item))
        else:
            for b in _from_article(item):
                beats.setdefault(item["location"], []).append(b)
    records = _records(db, run, prior)
    plans = db.execute("SELECT sector, faction, phase, first FROM war_plans WHERE run=?", (run,)).fetchall()
    for sector in [s for s, found in beats.items() if any(b["kind"] in ("control", "launch") for b in found)]:
        rows = campaign.ledger(db, run, sector, clock - SPAN, clock)
        found = beats[sector] + [_beat(r[0], "lost", r[1], r[2]) for r in rows if r[3] == "station"]
        defences = records.get(sector, [])
        found += [_beat(d["first"], "order" if d["code"] else "guard", d["f"], against=d["against"], ships=d["ships"],
                        code=d["code"]) for d in defences if d["timed"]]
        answers = {(d["f"], d["code"]): d["against"] for d in defences if d["code"]}
        for b in found:
            if b["kind"] == "built" and (b["f"], b["code"]) in answers:
                b.update(answer=answers[b["f"], b["code"]], what="defence platform")
        found.sort(key=lambda b: b["t"])
        live = {f for s, f, phase, _ in plans if s == sector and phase in ("beachhead", "retreat")}
        owner = owners.get(sector)
        segment = _segment(found, owner, live)
        if not segment:
            continue
        defences = [d for d in defences if d["live"] or d["first"] >= segment[0]["t"]]
        story, parties = _relevant(segment, defences)
        if not _qualifies(story):
            continue
        losses = _losses(rows, parties, story[0]["t"])
        last = max(story[-1]["t"], losses["last"])
        same = [(k, i) for k, i in prior.get(sector, ()) if i["facts"]["last"] >= story[0]["t"]]
        own = [k for k, _ in same if db.execute("SELECT 1 FROM articles WHERE id=? AND run=?", (k, run)).fetchone()]
        # Older reports leave the archive. That alone must not shorten a story, but it
        # may not preserve one that repeats itself or sets a faction against itself.
        mistaken = any(_repeats(i["body"]) or any(d["f"] in d["against"] for d in i["facts"].get("defences", ()))
                       for _, i in same)
        if sector not in repaired and not mistaken and any(i["facts"]["last"] >= last and i["facts"]["events"] > len(story) for _, i in same):
            continue
        standing = [d for d in defences if d["live"] and not d["code"]
                    and (not d["timed"] or d["first"] < story[0]["t"])]
        preparing = [(f, since) for s, f, phase, since in plans
                     if s == sector and phase == "prepare_for_invasion" and f != owner]
        if timeline is None:
            timeline = invasions.chronicle(db, run, clock)
        notes = []
        title, body = _write(sector, story, owner, names, losses, standing, preparing, timeline, notes)
        published = _published(story, losses)
        current = next((i for k, i in same if k in own[:1] or not own), None)
        # A new casualty can change the ship table without changing the lead.
        if current and (current["title"], current["body"]) == (title, body):
            published = min(published, max(current["time"], losses["last"]))
        if local is None:
            local = invasions._local_surveys(db, run, clock - SPAN - 300, clock)
        assaults = campaign.surveys(story, local.get(sector, ()), published, parties, losses)
        # Readers can hide intelligence. Give them the same story from public events alone.
        known, sides = _relevant([{k: v for k, v in b.items() if k != "answer"} for b in segment
                                  if b["kind"] not in SECRET])
        public = None
        if _qualifies(known):
            public_losses = _losses(rows, sides, known[0]["t"])
            public = dict(zip(("title", "body"), _write(sector, known, owner, names, public_losses)),
                          channels=[f for f in names if f in sides and f != "player"], parties=sorted(sides),
                          notes=[], start=known[0]["t"], time=_published(known, public_losses),
                          credits=public_losses["credits"], **campaign.figures(public_losses))
            public["tenure"] = _tenure(known, owner, public["time"])
            public["timeline"] = _timeline(sector, known, owner, names, public["time"])
        topic = min(same, key=lambda s: s[1]["facts"]["start"])[1]["facts"]["topic"] if same else \
            f"contest/{sector}/{story[0]['t']:.0f}"
        involved = parties | {f for f, _ in preparing}
        article = dict(tag="Contest", location=sector, time=published, title=title, body=body, notes=notes,
                       channels=[f for f in names if f in involved and f != "player"],
                       facts=dict(topic=topic, start=story[0]["t"], last=last, events=len(story), parties=sorted(parties),
                                  principals=_principals(story, owner, losses),
                                  **({"playerOrganization": names.get("player")} if "player" in involved else {}),
                                  sectorOwner=owner, tenure=_tenure(story, owner, published), credits=losses["credits"],
                                  defences=[{k: v for k, v in d.items() if k not in ("sector", "live")} for d in defences],
                                  timeline=_timeline(sector, story, owner, names, published, assaults),
                                  assaults=assaults, **campaign.figures(losses), public=public))
        article = json.loads(json.dumps(article))
        if current != article or len(same) > 1:
            # A story that began before the load and one from after it are the same story.
            db.executemany("DELETE FROM articles WHERE id=? AND run=?", ((k, run) for k in own[1:]))
            db.executemany("DELETE FROM inherited WHERE article_id=? AND run=?",
                           ((k, run) for k, _ in same if k not in own))
            yield own[0] if own else None, article


def join(news):
    """Put the reports that a sector story covers underneath it."""
    stories = [n for n in news if n["tag"] == "Contest"]
    kept = []
    for item in news:
        facts = item.get("facts", {})
        for story in stories if item["tag"] in (*SOURCES, "Losses", "Battle") else ():
            about = story["facts"]
            # A warning about the player's own property stays in sight.
            if (item["location"] != story["location"] or not about["start"] <= item["time"]
                    or facts.get("kind") == "warning"):
                continue
            if item["tag"] in ("Losses", "Battle"):
                # A fight that also involved others remains a story of its own.
                sides = set(facts.get("factions") or item["channels"])
                fits = (facts.get("start", 0) >= about["start"] and facts.get("lastContact", 1e18) <= about["last"]
                        and len(sides) > 1 and sides <= set(about["parties"]) and not facts.get("linked"))
            else:
                party = facts.get("attacker") if item["tag"] == "Intel" else facts.get("owner") or facts.get("current")
                # A later minor opening stays on the wire if it did not advance the parent's lead.
                until = story["time"] if item["tag"] == "Construction" else about["last"]
                fits = item["time"] <= until and (
                    item["tag"] == "Territory" and "current" in facts
                    or party in about["parties"] and (item["tag"] == "Intel" or facts.get("asset") == "station"))
            if fits:
                story.setdefault("dispatches", []).append(item)
                break
        else:
            kept.append(item)
    for story in stories:
        story.get("dispatches", []).sort(key=lambda d: (d["time"], d["id"]))
    return kept
