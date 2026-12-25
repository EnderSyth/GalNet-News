"""The shape of a fight: who was there, what they lost, how fast and who came out ahead."""
from collections import Counter

if __package__:
    from . import gamedata
else:
    import gamedata

ADJECTIVES = {
    "terran": "Terran", "argon": "Argon", "antigone": "Antigone", "teladi": "Teladi", "paranid": "Paranid",
    "holyorder": "Holy Order", "split": "Zyarth", "boron": "Boron", "xenon": "Xenon", "scaleplate": "Scale Plate",
    "loanshark": "Vigor", "hatikvah": "Hatikvah", "khaak": "Kha'ak", "ministry": "Ministry",
    "freesplit": "Free Families", "fallensplit": "Fallen Families", "scavenger": "Riptide", "kaori": "Quettanaut",
    "alliance": "Alliance", "pioneers": "Pioneer", "yaki": "Yaki", "buccaneers": "Buccaneer", "player": "independent",
    "ownerless": "unclaimed"
}
NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
GROUPS = {"fighter": "fighter", "heavyfighter": "fighter", "scout": "scout", "corvette": "light warship",
          "gunboat": "light warship", "frigate": "light warship", "police": "police ship", "miner": "mining ship",
          "largeminer": "mining ship", "transporter": "freighter", "courier": "freighter", "freighter": "freighter"}
BURST = 180


def adjective(faction, names=None):
    if faction == "player" and names and names.get("player"):
        return names["player"]
    return ADJECTIVES.get(faction) or faction.replace("_", " ").title()


def number(n):
    return NUMBERS[n] if 0 <= n < len(NUMBERS) else f"{n:,}"


def count(n, noun):
    return f"{number(n)} {noun}" + ("" if n == 1 else "s")


def listing(parts):
    return parts[0] if len(parts) < 2 else ", ".join(parts[:-1]) + " and " + parts[-1]


def article(name):
    first = name.split(" ")[0]
    return "an" if first[0].upper() in ("AEFHILMNORSX" if len(first) == 1 else "AEIOU") else "a"


def join(forces, e):
    """Count each hull once, whether it was hit, lost or both."""
    side = forces.setdefault(e["owner"], {"hulls": {}, "lost": []})
    if e["asset"] == "ship":
        side["hulls"][e["code"]] = 1
    if e["kind"] == "loss":
        size, kind = gamedata.hull(e)
        side["lost"].append(dict(time=e["time"], code=e["code"], asset=e["asset"], owner=e["owner"],
                                 name=e["name"], role=e.get("role"), size=size, type=kind,
                                 credits=e["credits"], other=e["other"], crew=e.get("crew"), fleet=e.get("fleet"),
                                 civil=gamedata.civil(e)))


def roster(lost):
    """Name the large ships and count the rest. Returns the phrase and whether it covers every ship."""
    ships = [e for e in lost if e["asset"] == "ship"]
    large = sorted((e for e in ships if e["size"] in ("l", "xl")), key=gamedata.rank)
    parts = []
    names = Counter((gamedata.base_name(e["name"]), e["type"]) for e in large if e["type"])
    for (name, kind), n in list(names.items())[:4]:
        label = f"{name} {gamedata.word(kind)}"
        parts.append(f"{article(name)} {label}" if n == 1 else count(n, label))
    covered = sum(list(names.values())[:4])
    groups = Counter(GROUPS.get(e["type"]) for e in ships if e not in large)
    for noun, n in groups.most_common():
        if noun:
            parts.append(count(n, noun))
            covered += n
    # When every ship is the same sort, the count alone can carry it.
    same = groups.most_common(1)[0][0] if not large and len(groups) == 1 else None
    return (listing(parts) if parts else ""), covered == len(ships), same


def shape(forces):
    """Compare the side that lost most ships with the faction that destroyed most of them."""
    lost = {f: [e for e in s["lost"] if e["asset"] == "ship"] for f, s in forces.items()}
    if not any(lost.values()):
        return None
    loser = max(lost, key=lambda f: (len(lost[f]), sum(e["credits"] for e in lost[f])))
    killers = Counter(e["other"] for e in lost[loser] if e["other"] not in ("unknown", "ownerless", loser))
    if not killers:
        return None
    winner, confirmed = killers.most_common(1)[0]
    # Unknown kills, accidents and ties cannot be credited to a named victor.
    if confirmed * 2 <= len(lost[loser]):
        return None
    ours, theirs = lost[loser], lost.get(winner, [])
    sole = confirmed == len(ours)
    a, b = (sum(e["credits"] for e in side) for side in (ours, theirs))
    kind = "open"
    if len(ours) >= 3 and len(ours) >= 2 * len(theirs) and a >= 3 * b:
        # Observed targets are not a fleet manifest.
        kind = "one-sided"
    elif len(ours) >= 3 and len(theirs) >= 3:
        kind = "costly"
    times = sorted(e["time"] for s in forces.values() for e in s["lost"])
    # The densest three minutes show whether a fight was one clash or a slow grind.
    first = burst = 0
    for i, t in enumerate(times):
        while times[first] + BURST < t:
            first += 1
        burst = max(burst, i - first + 1)
    return dict(kind=kind, winner=winner, loser=loser, sole=sole, confirmed=confirmed,
                seconds=round(times[-1] - times[0]), burst=burst, losses=len(times))


def duration(seconds):
    if seconds < 60:
        return "in under a minute"
    return ("in " if seconds <= 600 else "over ") + elapsed(seconds)


def elapsed(seconds):
    """A short interval for prose, at the precision of a sampled event."""
    if seconds < 60:
        return "less than a minute"
    minutes = round(seconds / 60)
    if 10 <= minutes <= 12:
        return ("ten", "eleven", "twelve")[minutes - 10] + " minutes"
    if minutes < 15:
        return count(minutes, "minute")
    if minutes < 55:
        return "about half an hour" if 27 <= minutes <= 33 else "about " + count(5 * round(minutes / 5), "minute")
    if minutes < 60:
        return "nearly an hour"
    if minutes <= 65:
        return "about an hour"
    if minutes < 80:
        return "about an hour and a quarter"
    if minutes < 105:
        return "about an hour and a half"
    if minutes < 115:
        return "nearly two hours"
    return "about " + count(round(minutes / 60), "hour")


def describe(forces, outcome, owner, names=None):
    """Plain sentences about the main two sides. Money and stations are covered elsewhere."""
    loser, winner = outcome["loser"], outcome["winner"]
    lost = [e for e in forces[loser]["lost"] if e["asset"] == "ship"]
    who, _, same = roster(lost)
    span = duration(max(e["time"] for e in lost) - min(e["time"] for e in lost)) if len(lost) > 1 else ""
    total = count(len(lost), f"{adjective(loser, names)} {same or 'ship'}")
    lead = (f"{owner(winner)} destroyed {total}" if outcome["sole"]
            else f"{total[0].upper()}{total[1:]} were destroyed")
    lead += f" {span}" if span else ""
    lines = [lead + ("." if same or not who else f", including {who}.")]
    if not outcome["sole"]:
        lines.append(f"{owner(winner)} destroyed {number(outcome['confirmed'])} of them.")
    fleet = next((e["fleet"] for e in lost if e.get("fleet")), None)
    if fleet:
        lines.append(f"The fleet was listed as {fleet}.")
    engaged = len(forces[loser]["hulls"])
    if engaged > len(lost):
        lines.append(f"At least {count(engaged - len(lost), 'other ' + adjective(loser, names) + ' ship')} came under fire.")
    other = forces.get(winner, {"hulls": {}, "lost": []})
    hit, gone = len(other["hulls"]), sum(e["asset"] == "ship" for e in other["lost"])
    if hit:
        if not gone:
            lines.append(f"At least {count(hit, adjective(winner, names) + ' ship')} took fire, with no confirmed losses.")
        else:
            losses = count(gone, adjective(winner, names) + ' ship')
            lines.append(f"{losses[0].upper()}{losses[1:]} {'was' if gone == 1 else 'were'} also lost.")
    if outcome["losses"] >= 8 and outcome["seconds"] > 300 and .6 <= outcome["burst"] / outcome["losses"] < 1:
        lines.append(f"{outcome['burst']} of the {outcome['losses']} losses came within three minutes.")
    crew = sum(e["crew"] or 0 for e in lost)
    if crew >= 20:
        lines.append(f"About {crew:,} people were aboard the lost {adjective(loser, names)} ships. Their fate is unknown.")
    return lines
