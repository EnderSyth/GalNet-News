"""Ship losses and the course of an assault, for a contested sector's reporting period."""
from collections import Counter, defaultdict

if __package__:
    from . import angles, battle, gamedata, war
    from .voice import _verb, prose_name, sentence
else:
    import angles, battle, gamedata, war
    from voice import _verb, prose_name, sentence


def ledger(db, run, sector, start, end):
    return db.execute("""SELECT time, owner, other, asset, size, civil OR duty IS 'civilian', credits,
                          model, duty, label FROM war_log WHERE run=? AND sector=? AND time BETWEEN ? AND ?
                          ORDER BY time, code""", (run, sector, start, end)).fetchall()


def losses(rows, parties, start, end=float("inf")):
    """Filter once for the text, the ship table and individual attack intervals.

    Older records can identify a ship without identifying its model or duty.
    Keep those separate from confirmed combat ships.
    """
    sides, ships = {}, []
    for t, owner, killer, asset, size, civil, credits, *detail in rows:
        if (asset != "ship" or not start <= t <= end or owner == killer
                or owner not in parties or killer not in parties):
            continue
        model, duty, label = detail if detail else ("", None, "")
        kind = gamedata.DATA["ships"].get(model, (None, None))[1]
        name = model if kind else ""
        group = battle.GROUPS.get(kind, gamedata.word(kind)) or "ship"
        if not name and civil and (label or "").lower().endswith("miner"):
            group = "mining ship"
        if owner not in sides:
            sides[owner] = dict(war._side(), military=0, models=Counter())
        side = sides[owner]
        war._count(side, asset, size, civil, credits)
        side["military"] += int(not civil and duty == "military")
        side["models"][f"{name} {group}" if name else sentence(group) if group != "ship" else "Unidentified"] += 1
        ships.append(dict(time=t, owner=owner, killer=killer, group=group, model=name, credits=credits,
                          capital=gamedata.capital_hull(asset, size, civil)))
    recent = [s for s in ships if s["time"] > ships[-1]["time"] - 3600]
    killers = {s["killer"] for s in ships}
    return dict(sides=sides, ships=ships, attacker=next(iter(killers)) if len(killers) == 1 else None,
                credits=sum(s["credits"] for s in sides.values()),
                start=ships[0]["time"] if ships else None, last=ships[-1]["time"] if ships else 0,
                recent=dict(ships=len(recent), credits=sum(s["credits"] for s in recent),
                            capitals=sum(s["capital"] for s in recent),
                            playerKills=sum(s["killer"] == "player" for s in recent)))


def figures(loss):
    if not loss["sides"]:
        return {}
    return dict(shipLosses=loss["sides"], unpriced=sum(s["unpriced"] for s in loss["sides"].values()))


def attempts(beats):
    """Pair an order only with its own faction's next recorded outcome."""
    result, active = [], {}
    for b in beats:
        who = b["f"]
        if b["kind"] == "launch":
            attempt = dict(attacker=who, start=b["t"], end=None, outcome=None)
            result.append(attempt)
            active[who] = attempt
        elif b["kind"] in ("end", "retreat") and who in active:
            active.pop(who).update(end=b["t"], outcome=b["kind"], reason=b.get("reason"))
    return result


def surveys(beats, readings, end, parties, loss):
    """Show the last nearby pre-order observation and the latest survey during each attack.

    These are counts in the sector at a point in time, never fleet sizes at launch.
    """
    def snapshot(point):
        return dict(time=point["time"], counts={f: sum(point["ships"].get(f, {}).values()) for f in sorted(parties)})

    result = attempts([b for b in beats if b["t"] <= end])
    fields = {(b["f"], b["t"]): b for b in beats if b.get("field")}
    for i, attack in enumerate(result):
        who, start = attack["attacker"], attack["start"]
        stop = attack["end"] if attack["end"] is not None else end
        if attack["end"] is None:
            stop = next((a["start"] for a in result[i+1:] if a["attacker"] == who), stop)
        before, peak, during, most = None, None, None, 0
        for point in readings:
            t = point["time"]
            if not start - 300 <= t <= stop:
                continue
            if t < start and (before is None or before["time"] < t):
                before = point
            elif t >= start:
                if during is None or during["time"] < t:
                    during = point
                n = sum(point["ships"].get(who, {}).values())
                if n > most:
                    peak, most = point, n
        if before:
            attack["before"] = snapshot(before)
        if during:
            attack["during"] = snapshot(during)
        if attack["end"] is not None:
            # An older dispatch can retain the final reading after the local survey expires.
            # A combined defender count cannot be attributed to any individual faction.
            outcome = fields.get((who, stop))
            field = outcome and outcome["field"]
            if field and start <= field["time"] <= stop and (not during or during["time"] < field["time"]):
                counts = {who: field["attackers"]}
                defenders = outcome["defenders"]
                if len(defenders) == 1 and defenders[0] in parties and field.get("defenders") is not None:
                    counts[defenders[0]] = field["defenders"]
                attack["during"] = dict(time=field["time"], counts=counts)
            attack["lost"] = sum(s["owner"] == who and start <= s["time"] <= stop for s in loss["ships"])
        if peak and most > attack["during"]["counts"][who]:
            attack["peak"] = snapshot(peak)
    return [a for a in result if a["end"] is not None or "during" in a or "before" in a]


def _burst(ships, start, end, victim=None):
    """Only link a burst to one attacker when every kill in that group is attributed."""
    groups = defaultdict(list)
    for ship in ships:
        if start <= ship["time"] <= end and (not victim or ship["owner"] == victim):
            groups[ship["owner"], ship["killer"]].append(ship)
    best = []
    for group in groups.values():
        n, (i, j) = angles.densest([s["time"] for s in group], 60)
        if n >= 4 and n > len(best):
            best = group[i:j+1]
    return best


def _noun(ships):
    groups = {s["group"] for s in ships}
    return next(iter(groups)) if len(groups) == 1 else "ship"


def _burst_text(group, names):
    first = group[0]
    seconds = round(group[-1]["time"] - first["time"])
    span = battle.count(seconds, "second") if seconds >= 2 else "a matter of seconds"
    who = battle.adjective(first["killer"], names)
    what = battle.count(len(group), battle.adjective(first["owner"], names) + " " + _noun(group))
    return f"{who} forces destroyed {what} in {span}."


def comparison(loss, names):
    """Use ratios only when all sides' ship values are known. Never compare rounded display amounts."""
    sides, ships = loss["sides"], loss.get("ships")
    if not ships or any(s["unpriced"] for s in sides.values()):
        return ""
    ranked = sorted(sides, key=lambda f: -sides[f]["credits"])
    top = ranked[0]
    costly = sides[top]
    big = max((s for s in ships if s["owner"] == top), key=lambda s: s["credits"])
    who = sentence(prose_name(top, names))
    # Compare a named ship to the losses of the faction that destroyed it.
    # A third party passing through can otherwise make an arbitrary ratio look decisive.
    foe = big["killer"]
    other = sides.get(foe)
    if len(ranked) > 1 and costly["credits"] >= 2 * sides[ranked[1]]["credits"] and costly["civil"] > costly["ships"] / 2:
        prefix = f"{who} paid the highest price, losing {battle.count(costly['civil'], 'civilian ship')}."
    else:
        prefix = ""
    if other and big["model"] and big["credits"] >= 2 * other["credits"]:
        ratio = _ratio(big["credits"], other["credits"])
        lost = [s for s in ships if s["owner"] == foe]
        noun = battle.adjective(foe, names) + " " + _noun(lost)
        total = battle.count(len(lost), noun) + " combined" if len(lost) > 1 else noun
        label = f"{big['model']} {big['group']}"
        if not prefix:
            label = battle.adjective(top, names) + " " + label
        return (prefix + " " if prefix else "") + (
            f"A single {label} was worth {ratio} as much as the {total}.")
    other = sides[ranked[-1]]
    if len(ranked) == 2 and costly["ships"] < other["ships"] and costly["credits"] >= 1.2 * other["credits"]:
        return f"{who} lost fewer ships than {prose_name(ranked[1], names)} but took the heavier financial hit."
    if big["model"] and costly["ships"] >= 3 and big["credits"] * 2 > costly["credits"]:
        return (f"One {big['model']} {big['group']} accounted for more than half the value of the ships "
                f"{prose_name(top, names)} lost.")
    if len(ranked) == 2 and costly["credits"] >= 3 * other["credits"]:
        return (f"{who} lost ships worth {_ratio(costly['credits'], other['credits'])} as much as those lost by "
                f"{prose_name(ranked[1], names)}.")
    return prefix


def _ratio(value, base):
    times, remainder = divmod(value, base)
    if remainder >= base * .85:
        return f"nearly {battle.number(times + 1)} times"
    return ("more than " if remainder else "") + ("twice" if times == 2 else f"{battle.number(times)} times")


def highlight(loss, names):
    """The ledger table carries the full tally. Explain the most telling comparison in prose."""
    ships = loss.get("ships", ())
    if len(ships) < 4:
        return ""
    value = comparison(loss, names)
    if value:
        return value
    burst = _burst(ships, loss["start"], loss["last"])
    if burst:
        return _burst_text(burst, names)
    sides = loss["sides"]
    if len(sides) == 2:
        high, low = sorted(sides, key=lambda f: -sides[f]["ships"])
        a, b = sides[high]["ships"], sides[low]["ships"]
        if a >= 2 * b:
            return sentence(f"{prose_name(high, names)} lost {battle.count(a, 'ship')} to {battle.number(b)} "
                            f"for {prose_name(low, names)}.")
    count = sum(s["civil"] for s in sides.values())
    if count > len(ships) / 2:
        return sentence(f"{battle.number(count)} of the {battle.number(len(ships))} ships destroyed were civilian vessels.")
    return ""


def assault_lead(say, loss):
    """Highlight a sudden loss during a new offensive without claiming the operation has ended."""
    if not loss.get("ships") or any(b["kind"] not in ("launch", "guard", "order") for b in say.beats):
        return None
    orders = [b for b in say.beats if b["kind"] == "launch"]
    if len(orders) != 1:
        return None
    order = orders[0]
    burst = _burst(loss["ships"], order["t"], loss["last"])
    if not burst:
        return None
    victim = burst[0]["owner"]
    noun = _noun(burst)
    span = "under a minute" if burst[-1]["time"] - burst[0]["time"] < 60 else "a minute"
    title = f"{say.name(victim)} {_verb(victim, 'loses', 'lose')} {battle.count(len(burst), noun)} in {span} at {say.sector}"
    return title, f"{say.attack(order)} {_burst_text(burst, say.names)}"


def siege(say, head):
    """Count repeated station losses once when a single attacker failed to dislodge the holder."""
    owner = say.owner
    if (head["kind"] != "lost" or owner != head["f"] or owner in (None, "unknown", "ownerless")
            or head["o"] in (None, "unknown", "ownerless", owner)
            or any(b["kind"] in ("control", "captured") for b in say.beats)):
        return None
    fallen = [b for b in say.beats if b["kind"] == "lost"]
    n = sum(b.get("n", 1) for b in fallen)
    if n < 4 or any((b["f"], b["o"]) != (owner, head["o"]) for b in fallen):
        return None
    span = battle.elapsed(head.get("until", head["t"]) - fallen[0]["t"])
    title = f"{say.name(owner)} {_verb(owner, 'holds', 'hold')} {say.sector} despite losing {n} stations"
    text = (f"{say.subject(head['o'])} destroyed {battle.count(n, battle.adjective(owner, say.names) + ' station')} "
            f"in {span}. {say.subject(owner)} {_verb(owner, 'remains', 'remain')} in control of {say.sector}.")
    builders = {b["f"] for b in say.beats if b["kind"] == "built" and b.get("what") == "defence platform"}
    if {owner, head["o"]} <= builders:
        text += " Both sides also opened defence platforms."
    return title, text


def withdrawal(say, loss):
    """A completed attempt to take an unchanged sector outranks routine defence orders."""
    attacks = attempts(say.beats)
    if (not attacks or any(b["kind"] in ("control", "lost", "captured", "built", "end") for b in say.beats)
            or len({a["attacker"] for a in attacks}) != 1
            or any(a["outcome"] != "retreat" for a in attacks)):
        return None
    first, last = attacks[0], attacks[-1]
    attacker, owner = first["attacker"], say.owner
    if owner in (None, "unknown", "ownerless", attacker) or len(attacks) > 2:
        return None
    ships = loss.get("ships", [])
    if len(ships) < 4 and len(attacks) < 2:
        return None
    adj = battle.adjective(attacker, say.names)
    burst = _burst(ships, first["start"], first["end"], attacker)
    if len(attacks) == 2:
        title = f"{say.name(owner)} {_verb(owner, 'holds', 'hold')} {say.sector} through two {adj} assaults"
        if burst:
            opening = _burst_text(burst, say.names)[:-1] + " during the first assault."
            gap = last["start"] - first["end"]
            delay = "just over an hour" if 3600 < gap <= 4500 else battle.elapsed(gap)
            opening += f" {sentence(delay)} after pulling back, {prose_name(attacker, say.names)} tried again."
        else:
            opening = f"{say.subject(attacker)} ordered two assaults on {say.sector} in {battle.elapsed(last['start'] - first['start'])}."
        opening += " Both attacks ended in withdrawal"
        if all(a.get("reason") == "expired" for a in attacks):
            opening += " before the fleet could establish a station"
        opening += "."
    else:
        title = f"{say.name(owner)} {_verb(owner, 'holds', 'hold')} {say.sector} as {say.name(attacker)} {_verb(attacker, 'pulls', 'pull')} back"
        length = battle.elapsed(last["end"] - first["start"])
        opening = f"{say.subject(attacker)} ordered a withdrawal {length} into the assault on {say.sector}."
        if last.get("reason") == "expired":
            opening += " The fleet ran out of time to establish a station."
        if burst:
            opening = _burst_text(burst, say.names) + " " + opening
    return title, opening
