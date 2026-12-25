"""Ownership transfers and completed construction. These need bridge 1.09."""
import json

if __package__:
    from . import battle, gamedata
    from .combat import UNKNOWN, _verb, faction_name, prose_name, sentence
    from .figures import money
else:
    import battle, gamedata
    from combat import UNKNOWN, _verb, faction_name, prose_name, sentence
    from figures import money

CAPTURE_CREDITS = 5_000_000
HOUR = 3600


def _article(tag, e, names, title, body, **facts):
    parties = [f for f in dict.fromkeys((e["owner"], e["other"])) if f in names]
    return dict(tag=tag, location=e["sector"], time=e["time"], title=title, body=body, channels=parties,
                facts=dict(facts, credits=e["credits"], code=e["code"], sectorOwner=e.get("sectorOwner")))


def capture(e, names):
    """The bridge records the two owners but cannot distinguish sales from boarding."""
    large = gamedata.capital(e)
    if not (e["asset"] == "station" or large or e["credits"] >= CAPTURE_CREDITS or "player" in (e["owner"], e["other"])):
        return None
    new, kind = faction_name(e["owner"], names), gamedata.hull(e)[1]
    noun = "station" if e["asset"] == "station" else gamedata.word(kind) if kind else "ship"
    derelict = e["other"] == "ownerless"
    prior = "derelict" if derelict else battle.adjective(e["other"], names)
    title = f"{new} {_verb(e['owner'], 'claims' if derelict else 'acquires', 'claim' if derelict else 'acquire')} " \
            f"{prior} {noun} in {e['sector']}"
    body = f"{e['name'] or 'The ' + noun} ({e['code']}) now belongs to {new}."
    if not derelict:
        body += f" It was previously held by {faction_name(e['other'], names)}."
    if e["credits"]:
        body += f" Its estimated value is {money(e['credits'])}."
    return _article("Capture", e, names, title, body, topic=f"capture/{e['code']}/{e['time']}", owner=e["owner"],
                    previous=e["other"], large=large, asset=e["asset"], confirmedCapture=False)


def built(db, run, e, names):
    if e["asset"] == "station":
        return None, openings([e], names)
    owner = faction_name(e["owner"], names)
    kind = gamedata.hull(e)[1]
    if kind not in gamedata.WARSHIPS:
        return None
    # Group an hour's launches so a busy shipyard produces one report.
    topic = f"launch/{e['owner']}/{int(e['time'] // HOUR)}"
    row = db.execute("""SELECT id, original FROM articles WHERE run=? AND json_extract(original,'$.facts.topic')=?
                        ORDER BY id DESC LIMIT 1""", (run, topic)).fetchone()
    launched = json.loads(row[1])["facts"]["launched"] if row else []
    launched = [*launched, [gamedata.hull_name(e["name"]), kind]]
    names_of = {}
    for hull, sort in launched:
        names_of[hull, sort] = names_of.get((hull, sort), 0) + 1
    ships = battle.listing([f"{battle.article(h)} {h} {gamedata.word(k)}" if n == 1 else
                            battle.count(n, f"{h} {gamedata.word(k)}") for (h, k), n in names_of.items()])
    title = (f"{owner} {_verb(e['owner'], 'launches', 'launch')} {ships}" if len(names_of) == 1 else
             f"{owner} {_verb(e['owner'], 'launches', 'launch')} {battle.count(len(launched), 'large warship')}")
    body = f"New to the fleet this hour: {ships}. The latest was completed in {e['sector']}."
    return (row[0] if row else None), _article("Construction", e, names, title, body, topic=topic, owner=e["owner"],
                                               asset="ship", launched=launched)


def openings(events, names):
    """One owner, sector and survey minute. Keep each station addressable by defence orders."""
    sites = []
    seen = set()
    for e in events:
        if e["code"] and e["code"] in seen:
            continue
        seen.add(e["code"])
        what = next((w for w in ("defence platform", "shipyard", "wharf", "factory")
                     if w in (e.get("name") or "").lower()), "station")
        sites.append(dict(time=e["time"], code=e["code"], name=e.get("name"), what=what, credits=e["credits"]))
    e = events[-1]
    owner, sector = e["owner"], e["sector"]
    n = len(sites)
    kind = sites[0]["what"] if len({b["what"] for b in sites}) == 1 else "station"
    noun = {"factory": "factories", "wharf": "wharves"}.get(kind, kind + "s")
    what = "a " + kind if n == 1 else f"{battle.number(n)} {noun}"
    body = f"{sentence(prose_name(owner, names))} opened {what} in {sector}."
    if n > 1:
        body = f"{sentence(battle.number(n))} {battle.adjective(owner, names)} {noun} opened in {sector}."
    value = sum(b["credits"] for b in sites)
    if value:
        amount = "at least " if not all(b["credits"] for b in sites) else ""
        body += f" {'Their combined' if n > 1 else 'Its'} estimated value is {amount}{money(value)}."
    story = _article("Construction", dict(e, credits=value), names,
                     f"{faction_name(owner, names)} {_verb(owner, 'opens', 'open')} {what} in {sector}",
                     body, topic=f"built/{sites[0]['code']}", owner=owner, asset="station", openings=sites)
    story["notes"] = [f"{b['name'] or 'Station'} ({b['code']})" for b in sites]
    return story


def advance(db, run, end, names):
    groups = {}
    for kind, raw in db.execute("""SELECT kind, after_value FROM events WHERE run=? AND pending=2
            AND kind IN ('capture','built') AND game_time<? ORDER BY game_time, id""", (run, end)).fetchall():
        e = json.loads(raw)
        if e["sector"] == UNKNOWN:
            continue
        if kind == "built" and e["asset"] == "station":
            key = e["sector"], e["owner"], e.get("sectorOwner"), int(e["time"] // 60)
            groups.setdefault(key, []).append(e)
        elif kind == "capture":
            story = capture(e, names)
            if story:
                yield None, story
        else:
            made = built(db, run, e, names)
            if made:
                yield made
    for group in groups.values():
        yield None, openings(group, names)
