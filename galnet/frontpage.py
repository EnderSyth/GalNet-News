"""Editorial priorities and selection from the full retained pool."""
from collections import Counter

if __package__:
    from .combat import PLAYER_ALERT, SHIP_ALERT
else:
    from combat import PLAYER_ALERT, SHIP_ALERT

SIZE = 6
VIEWS = ("front", "major", "all")
MIN_SHORTAGE = 1_000_000
MAJOR_VALUE = {"Losses": 20_000_000, "Battle": 50_000_000, "Shortage": 5_000_000, "Trade": 20_000_000,
               "War": 100_000_000, "Capture": 20_000_000}


def _large_fight(facts):
    return facts.get("ships", 0) >= SHIP_ALERT or facts.get("playerKills", 0) >= PLAYER_ALERT


def _main_attacker(facts, channel):
    kills = facts.get("killsByFaction", {}).get(channel, 0)
    return kills >= 5 and kills * 2 > facts.get("ships", 0)


def _stake(tag, facts):
    """A battle counts for what it destroyed. The price of everything that was hit says nothing about damage."""
    return facts.get("destroyedCredits", 0) if tag == "Battle" else facts.get("credits", 0)


def conflict(item):
    """The two principal opponents, or None. Several reports can belong to one war."""
    facts, tag = item.get("facts", {}), item["tag"]
    if tag == "War":
        pair = facts.get("sides", {})
    elif tag == "Contest":
        pair = facts.get("parties", ())
    elif tag in ("Losses", "Battle"):
        outcome = facts.get("outcome")
        pair = (outcome["winner"], outcome["loser"]) if outcome else (facts.get("attacker"), facts.get("victim"))
    elif tag == "Intel":
        pair = facts.get("attacker"), facts.get("victim") or facts.get("sectorOwner")
    else:
        return None
    pair = {f for f in pair if f not in (None, "", "unknown", "ownerless")}
    return frozenset(pair) if len(pair) == 2 else None


def independent(item, clock):
    """A battle that deserves its own headline even when the war already has one."""
    facts = item.get("facts", {})
    recent = clock - facts.get("headlineAt", item["time"]) <= 1800
    return item["tag"] == "Losses" and recent and bool(
        facts.get("stations") or facts.get("angle") in ("flagship", "price", "player") or facts.get("credits", 0) >= MAJOR_VALUE["War"])


def importance(tag, facts):
    if tag == "Losses" and _large_fight(facts):
        return "Major"
    if tag in ("Diplomacy", "Territory", "Contest") or (tag == "Losses" and (facts.get("stations") or facts.get("capitals"))):
        return "Major"
    if (tag == "Intel" and (facts.get("phase") == "beachhead" or facts.get("kind") == "warning")
            or tag == "Capture" and (facts.get("large") or facts.get("asset") == "station")):
        return "Major"
    credits = _stake(tag, facts)
    if tag == "Shortage" and "uncovered" in facts:
        if facts.get("recovered"):
            return "Notable"
        if credits < MIN_SHORTAGE:
            return "Routine"
        return "Major" if facts.get("crisis") else "Notable"
    if tag in MAJOR_VALUE and credits >= MAJOR_VALUE[tag]:
        return "Major"
    if tag == "Shortage" and credits < MIN_SHORTAGE:
        # Bridge 1.01 did not measure stock. Only broad reports qualify without prices.
        if credits or facts.get("stations", 0) < 4:
            return "Routine"
    return "Notable"


def channel_story(item, channel):
    """A mention is enough for the archive. Headlines need a material stake."""
    if not channel:
        return True
    if channel not in item["channels"]:
        return False
    if item["tag"] not in ("Losses", "Battle"):
        return True
    facts = item.get("facts", {})
    if channel in (facts.get("sectorOwner"), facts.get("attacker")) or _main_attacker(facts, channel):
        return True
    if facts.get("lossesByOwner", {}).get(channel, {}).get("stations"):
        return True
    if channel == facts.get("victim") and (facts.get("stations") or facts.get("shipClass") in ("ship_l", "ship_xl")):
        return True
    losses = facts.get("byOwner", {})
    total = sum(losses.values())
    if total:
        # Use unrounded destruction, never the value of everything that took fire.
        own = losses.get(channel, 0)
        return own * 4 >= total or own >= MAJOR_VALUE["Losses"]
    # No priced losses. Don't treat a passing participant as a principal combatant.
    parties = facts.get("factions") or item["channels"]
    return channel == facts.get("victim") or len(parties) <= 2


def rank(item, clock, local=None, channel="", bonus=0):
    tag, facts = item["tag"], item.get("facts", {})
    credits = _stake(tag, facts)
    # A foreign battle's overall cost can dwarf this faction's actual losses.
    if (channel and tag in ("Losses", "Battle") and channel in facts.get("byOwner", {})
            and channel not in (facts.get("sectorOwner"), facts.get("attacker")) and not _main_attacker(facts, channel)):
        credits = facts["byOwner"][channel]
    base = {"Territory": 100, "Diplomacy": 90, "Defence": 50, "Dispatch": 40, "Briefing": 0, "Contest": 100,
            "War": 72, "Intel": 68, "Trade": 64, "Shipping": 66, "Capture": 62, "Tension": 48, "Construction": 42}.get(tag, 30)
    if tag == "Contest" and channel and channel not in facts.get("principals", [channel]):
        base = 65  # A defender or bystander. The sector's holder and its attackers get the headline.
    if tag == "Losses":
        base = (95 if facts.get("stations") else 85 if facts.get("capitals") else
                80 if credits >= MAJOR_VALUE[tag] or _large_fight(facts) else 60)
    elif tag == "War" and item.get("dispatches"):
        # Joining a major battle must not bury it below an unrelated skirmish.
        base = max(base, 85 if any(s.get("capitals") for s in facts["sides"].values()) else 80)
    elif tag == "Battle":
        base = 76 if credits >= MAJOR_VALUE["Battle"] else 55
    elif tag == "Shortage":
        base = 70 if facts.get("crisis") else 35 if facts.get("recovered") else 25
    elif item["importance"] == "Major" and tag in ("Intel", "Capture"):
        base += 18
    age = max(0, int(clock // 60) - int(item["time"] // 60))
    # Distinguish fleet losses up to 160M Cr. Keep exposure and supply capped lower.
    impact = min(16 if tag == "Losses" else 8, credits / MAJOR_VALUE.get(tag, 1) * 2)
    proximity = 4 if local and local == item.get("location") else 0
    personal = 12 if "player" in facts.get("factions", []) else 0
    score = base + impact + max(proximity + personal, bonus) - age * .75
    if channel and tag == "Shortage" and facts.get("sectorOwner") == channel and channel in facts.get("operators", []):
        # A domestic supply story competes with local battles on the faction desk.
        score += 25
    if item.get("location") == "Unknown Sector":
        score -= 80
    return (tag != "Briefing", score, item["time"], item["id"])


def select(pool, clock, hours, view, channel, local=None, stakes=None):
    """Stakes maps an article ID to its bonus for touching the player's property."""
    stakes = stakes or {}
    items = [item for item in pool if clock - hours * 3600 <= item["time"] <= clock
             and (not channel or channel in item["channels"])]
    if view == "all":
        return items
    if channel:
        items = [item for item in items if channel_story(item, channel)]
    if view == "major":
        return [item for item in items if item["importance"] == "Major"]

    # Candidates arrive newest first. Once the outcome is known, never put an
    # earlier alert back on the front page just to fill a different category.
    candidates, covered, linked = [], set(), {}
    def score(item):
        return rank(item, clock, local, channel, stakes.get(item["id"], 0))
    for item in items:
        if item["importance"] == "Routine":
            continue
        if item["tag"] in ("Battle", "Losses") and item.get("location"):
            if item["location"] in covered:
                continue
            # A raid that moved between sectors is one story, told by its latest fight. A few
            # ships seen in both do not make another war, or a more important battle, the same story.
            later = linked.get(item["location"], ())
            if any((not conflict(item) or not conflict(x) or conflict(item) == conflict(x)) and score(x) >= score(item) for x in later):
                continue
            covered.add(item["location"])
            for place in places(item) - {item["location"]}:
                linked.setdefault(place, []).append(item)
        candidates.append(item)
    ranked = sorted(candidates, key=score, reverse=True)
    def slot(item):
        if item["tag"] in ("Battle", "Losses", "Shortage", "Defence", "Trade", "Shipping") and item.get("location"):
            return ("sector", item["location"])
        return ("story", item["id"])

    # Select in priority order. A shortage cannot bump a higher-ranked loss in its sector.
    leads, tags, chosen, wars, angles, fronts = set(), set(), [], Counter(), Counter(), set()

    def crowded(item):
        """One report speaks for a war, unless a battle elsewhere in it stands on its own."""
        pair, angle = conflict(item), item.get("facts", {}).get("angle")
        return bool(pair and wars[pair] and (wars[pair] > 1 or (pair, item.get("location")) in fronts
                                             or not independent(item, clock))
                    or angle and angle not in ("totals", "clash") and angles[angle] >= 2)

    def note(item):
        wars[conflict(item)] += 1
        fronts.add((conflict(item), item.get("location")))
        angles[item.get("facts", {}).get("angle")] += 1

    for item in ranked:
        if item["tag"] in tags or slot(item) in leads or crowded(item):
            continue
        note(item)
        leads.add(slot(item))
        tags.add(item["tag"])
        chosen.append(item)
        if len(chosen) == SIZE:
            break
    counts = Counter(item["tag"] for item in chosen)

    def topic(item):
        return item.get("facts", {}).get("topic") or (item["tag"], item["title"])

    topics = {topic(item) for item in chosen}
    # A quiet galaxy, or one faction's page, may hold little beyond a single war.
    for item, strict in [(item, True) for item in ranked] + [(item, False) for item in ranked]:
        if len(chosen) == SIZE:
            break
        tag = item["tag"]
        if (counts[tag] >= 2 or tag == "Shortage" or topic(item) in topics or slot(item) in leads
                or strict and crowded(item)):
            continue
        note(item)
        chosen.append(item)
        leads.add(slot(item))
        topics.add(topic(item))
        counts[tag] += 1
    # The page always shows territory totals. An opening count is only news on an empty desk.
    return [item for item in chosen if item["tag"] != "Briefing"] or chosen


def places(item):
    """Every sector a report covers, for the map."""
    sectors = item.get("facts", {}).get("sectors")  # A briefing holds counts by faction here.
    return {item.get("location"), *(sectors if isinstance(sectors, list) else [])} - {None}


def tally(pool, clock, hours, public=False):
    def reports(items):
        for item in items:
            if public and item["tag"] == "Intel":
                continue
            if public and item["tag"] == "Contest":
                visible = item.get("facts", {}).get("public")
                if visible:
                    yield dict(item, time=visible.get("time", item["time"]))
                else:
                    yield from reports(item.get("dispatches", ()))
            else:
                yield item
    return Counter(p for item in reports(pool) if clock - hours * 3600 <= item["time"] <= clock for p in places(item))


def wire(pool, clock, hours, shown, size=8, channel=""):
    """The newest reports that missed the front page."""
    used = {item["id"] for item in shown}
    return [item for item in pool if clock - hours * 3600 <= item["time"] <= clock and item["id"] not in used
            and item["tag"] != "Briefing" and item["importance"] != "Routine"
            and channel_story(item, channel)][:size]
