"""Select evidence for one story, independently of the editor and of the current save."""
import json

if __package__:
    from . import battle, economy, figures, gamedata, newsroom, saga
else:
    import battle, economy, figures, gamedata, newsroom, saga


def draft(db, row):
    item = figures.present(newsroom.report_voice(json.loads(row["original"])))
    if saga.large(item):
        field = saga.Field()
        end, facts = item["time"], item["facts"]
        field.load(db, row["run"], {item["location"]: (facts["start"] - saga.BEFORE, end)}, end)
        item.update(saga.tell(db, row["run"], item, field, newsroom.report_names(facts)))
    item["title"] = newsroom._headline(item["title"], item.get("facts", {}), item.get("location"))
    return item


def _related(story, earlier):
    facts, past = story["facts"], earlier.get("facts", {})
    if story["tag"] == "Territory" and "to" in facts:
        faction = story["channels"][0]
        return (earlier["tag"] == "Briefing" and faction in past.get("sectors", {}) or
                earlier["tag"] == "Territory" and earlier["channels"] == [faction] and "to" in past)
    if facts.get("topic") and facts["topic"] == past.get("topic"):
        return True
    if story["tag"] == "Diplomacy":
        return earlier["tag"] == "Diplomacy" and story["channels"] == earlier["channels"]
    if (story["tag"] in ("Contest", "Intel") and earlier["tag"] == "Intel"
            and story.get("location") and story["location"] == earlier.get("location")):
        parties = facts.get("parties") or [facts.get("attacker")]
        return (past.get("attacker") and past["attacker"] in parties and
                earlier["time"] >= facts.get("start", story["time"] - 7200))
    return False


def _background(db, row, current):
    # Earlier headlines can explain a continuing campaign. Never import their totals.
    history, events = [], []
    for raw, in db.execute("""SELECT original FROM edition_articles WHERE run=? AND id<? AND recorded<=?
               AND status!='source' ORDER BY id DESC LIMIT 100""", (row["run"], row["id"], row["recorded"])):
        old = json.loads(raw)
        if old["time"] < current["time"] and _related(current, old):
            history.append(dict(time=figures.clock(old["time"]), title=newsroom.report_voice(old)["title"]))
            if len(history) == 2:
                break
    kind = current["tag"].lower()
    if kind == "diplomacy" or kind == "territory" and "to" in current["facts"]:
        subject = "/".join(current["channels"])
        for event in db.execute("""SELECT game_time, before_value, after_value FROM events
                     WHERE run=? AND kind=? AND subject=? AND game_time BETWEEN ? AND ? AND recorded<=?
                     ORDER BY game_time DESC, id DESC LIMIT 3""",
                     (row["run"], kind, subject, current["facts"].get("first", 0), current["time"], row["recorded"])):
            events.append({"kind": kind, "subject": subject, "time": figures.clock(event[0]),
                           "from": json.loads(event[1]), "to": json.loads(event[2])})
    return history, events


def _nearby(db, row, current):
    """Confirm the place and time of a stock reading already mentioned in the trade warning."""
    sector, end = current["location"], current["time"]
    notes = [s for s in current.get("notes", ()) if s.startswith("Stations within one jump")]
    if not notes:
        return
    places = {sector, *gamedata.near(sector)}
    seen, reported = set(), set()
    for stamp, raw in db.execute("""SELECT game_time,after_value FROM events WHERE run=? AND kind='shortage'
            AND game_time BETWEEN ? AND ? AND recorded<=? ORDER BY game_time DESC, id DESC LIMIT 4096""",
            (row["run"], end - economy.RAW, end, row["recorded"])):
        event = json.loads(raw)
        key = event.get("code"), event.get("other")
        if key in seen or not all(key):
            continue
        seen.add(key)
        ware, place = event.get("name"), event.get("sector")
        if (place in places and ware and ware not in reported and ware in notes[0]
                and event.get("uncovered", 0) > 0 and event.get("credits", 0) > 0):
            reported.add(ware)
            yield f"{figures.clock(stamp)} stock reading in {place} (within one jump): short of {ware}."
            if len(reported) == 3:
                break


def _support(db, row, current):
    facts, tag = current["facts"], current["tag"]
    names = newsroom.report_names(facts)

    def name(f):
        return battle.adjective(f, names)

    def losses(sides):
        return ", ".join(f"{name(f)} lost {battle.count(s.get('ships', 0), 'ship')}" +
                         (f" and {battle.count(s['stations'], 'station')}" if s.get("stations") else "")
                         for f, s in sides.items())

    if tag == "War" and facts.get("breakdown"):
        areas = facts["breakdown"]
        yield f"Across {battle.count(len(areas), 'sector')} combined: {losses(facts['sides'])}."
        for sector, local in list(areas.items())[:10]:
            yield f"{sector} only: {losses(local['sides'])}."
    if tag in ("Battle", "Losses", "Trade") and facts.get("lossesByOwner"):
        yield f"Confirmed losses across this report: {losses(facts['lossesByOwner'])}."
    if tag in ("Losses", "Battle") and facts.get("periodCredits") and "periodStart" in facts:
        yield (f"Since {figures.clock(facts['periodStart'])} only: estimated "
               f"{figures.money(facts['periodCredits'])}, included in the total.")
    if tag == "Trade":
        yield from _nearby(db, row, current)
    if tag == "Construction":
        for line in facts.get("production", ())[:6]:
            product = gamedata.DATA.get("wareNames", {}).get(line["product"])
            if product:
                yield f"{figures.clock(line['time'])} factory survey: {line['code']} had a running {product} line."
    if tag == "Contest":
        for order in sorted(facts.get("defences", ()), key=lambda d: d["first"])[-10:]:
            if order.get("timed") and order.get("against") and order["first"] <= current["time"]:
                against = battle.listing([name(f) for f in order["against"]])
                yield (f"{figures.clock(order['first'])} {name(order['f'])} assignment against {against}: "
                       f"{battle.count(order['ships'], 'lead ship')}.")
    if tag in ("Contest", "Losses", "Battle", "Intel"):
        for point in (facts.get("timeline") or ())[-12:]:
            if point["time"] <= current["time"]:
                yield f"{figures.clock(point['time'])} {point['text']}"


def context(db, row):
    current = draft(db, row)
    history, observations = _background(db, row, current)
    return dict(current=current, earlier=history, observations=observations, support=list(_support(db, row, current)))


def model_packet(packet):
    """Only the checker needs the internal ledger, ranking fields and unrounded values."""
    item = packet["current"]
    copy = {k: item[k] for k in ("title", "body", "tag", "notes") if item.get(k)}
    if item["tag"] != "War":
        copy["location"] = item.get("location")
    if item["tag"] == "Losses" and item["facts"].get("public"):
        copy["coverage"] = ("The headline and confirmed losses cover the entire battle, including fighting "
                            "outside the surveyed attacks. Keep the total separate from the waves, even in "
                            "the headline. Describe waves in the body with their own reported losses.")
    if item["tag"] in ("Territory", "Briefing", "Shortage", "Diplomacy"):
        facts = item["facts"]
        copy["facts"] = {k: facts[k] for k in ("sectors", "current_status", "previous_status") if k in facts}
        if item["tag"] == "Shortage":
            copy["facts"].update({k: figures.units(facts[k]) for k in ("target", "current", "incoming", "uncovered")
                                  if k in facts})
    return dict(current=copy, **{k: packet[k] for k in ("support", "earlier", "observations") if packet.get(k)})
