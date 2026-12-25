"""Shipping news: raiders who change hunting grounds, and sectors that traders have deserted."""
from collections import Counter

if __package__:
    from . import battle, economy, gamedata, risk, war
    from .combat import UNKNOWN, prose_name, sentence
    from .figures import money
else:
    import battle, economy, gamedata, risk, war
    from combat import UNKNOWN, prose_name, sentence
    from figures import money

HOUR = 3600
PIRATES = war.RAIDERS - {"xenon", "khaak"}
# A move needs a real campaign on both sides of it, and silence at the old end.
SHIFT_LOSSES, SHIFT_BEFORE, REPEAT = 3, 2 * HOUR, 3 * HOUR
# Traffic varies by a third from one survey to the next, so compare averages of busy sectors only.
BLOCKADE_LOSSES, BUSY, SURVEYS, REMAINING = 3, 8, 3, .5


def _told(db, run, end, kind, sector):
    return war._recent(db, run, "Shipping", end, REPEAT, """AND json_extract(original,'$.location')=?
        AND json_extract(original,'$.facts.kind')=?""", (sector, kind))[1]


def _losses(rows):
    """The facts that every loss story carries, so filters and links work the same."""
    owners, foes = Counter(r["owner"] for r in rows), Counter(r["attacker"] for r in rows)
    values = Counter()
    for r in rows:
        values[r["owner"]] += r["credits"]
    foe, n = foes.most_common(1)[0]
    return dict(start=rows[0]["time"], ships=len(rows), stations=0, credits=sum(values.values()), byOwner=dict(values),
                attackers=dict(foes), attacker=foe if n * 2 > len(rows) else None,
                lossesByOwner={f: {"ships": k, "stations": 0} for f, k in owners.items()})


def _victims(rows, names):
    owners = Counter(r["owner"] for r in rows)
    return battle.listing([battle.count(n, battle.adjective(f, names) + " ship") for f, n in owners.most_common()])


def _span(rows):
    first, last = war._clock(rows[0]["time"]), war._clock(rows[-1]["time"])
    return f"at {first}" if first == last else f"between {first} and {last}"


def shifts(db, run, end, names, rows):
    """A faction stopped killing traders in one sector and started in another close by."""
    since = db.execute("SELECT min(time) FROM war_log WHERE run=?", (run,)).fetchone()[0]
    if since is None or since > end - HOUR - SHIFT_BEFORE:
        return  # Too little history to call either end of a move new.
    by = {}
    for r in rows:
        if r["sector"] != UNKNOWN:
            by.setdefault((r["attacker"], r["sector"]), []).append(r)
    for (foe, sector), new in sorted(by.items()):
        if foe == "player" or len(new) < SHIFT_LOSSES or new[0]["time"] <= end - HOUR or new[-1]["time"] <= end - 60:
            continue
        near = set(gamedata.near(sector))
        reach = {s: 1 for s in near} | {s: 2 for n in near for s in gamedata.near(n) if s not in near}
        left = [(old, s) for (f, s), old in by.items() if f == foe and s != sector and s in reach
                and len(old) >= SHIFT_LOSSES and old[-1]["time"] <= end - HOUR]
        if not left or _told(db, run, end, "shift", sector):
            continue
        old, origin = max(left, key=lambda x: (len(x[0]), -reach[x[1]], x[1]))
        what = "raids" if foe in PIRATES else "attacks on trade ships"
        jumps = "one jump" if reach[origin] == 1 else "two jumps"
        facts = _losses(new)
        body = (f"{sentence(prose_name(foe, names))} destroyed {battle.count(len(old), 'civilian ship')} in {origin} {_span(old)}, "
                f"with none there since. Another {battle.number(len(new))} fell in {sector}, {jumps} away, {_span(new)}. "
                f"The latest losses were {_victims(new, names)}")
        body += f", worth an estimated {money(facts['credits'])}." if facts["credits"] else "."
        yield None, dict(
            tag="Shipping", location=sector, time=new[-1]["time"], body=body,
            title=f"{battle.adjective(foe, names)} {what} shift from {origin} to {sector}",
            channels=[f for f in (*facts["byOwner"], foe) if f in names],
            facts=dict(facts, kind="shift", topic=f"shift/{foe}/{origin}/{sector}/{new[0]['time']}",
                       sectors=[sector, origin], origin=origin))


def blockades(db, run, end, names, rows):
    """Civilian traffic in a busy sector at least halved after repeated losses there."""
    by = {}
    for r in rows:
        if r["sector"] != UNKNOWN and r["time"] > end - 2 * HOUR:
            by.setdefault(r["sector"], []).append(r)
    suspects = {s: hit for s, hit in by.items() if len(hit) >= BLOCKADE_LOSSES}
    if not suspects:
        return
    samples = risk.surveys(db, run, end - 4 * HOUR, end)
    # Only a new survey can change the answer.
    if len(samples) < 2 * SURVEYS or samples[-1][1] <= end - 6 * 60:
        return
    for sector, hit in sorted(suspects.items()):
        before = [s for s in samples if s[1] < hit[0]["time"]]
        after = [s for s in samples if s[0] > hit[BLOCKADE_LOSSES - 1]["time"]][-SURVEYS:]
        if len(before) < SURVEYS or len(after) < SURVEYS:
            continue
        def mean(group, count):
            return sum(count(s[2]) for s in group) / len(group)
        usual, now = (mean(g, lambda present: present.get(sector, 0)) for g in (before, after))
        everywhere = mean(after, lambda p: sum(p.values())) / max(1, mean(before, lambda p: sum(p.values())))
        # A quieter galaxy is not a blockade, so the sector must also halve against the rest.
        if usual < BUSY or now > REMAINING * usual * min(1, everywhere) or _told(db, run, end, "blockade", sector):
            continue
        facts = _losses(hit)
        foe = facts["attacker"]
        fall = round(10 * (1 - now / usual)) * 10
        title = (f"Traffic in {sector} {'dries up' if fall >= 100 else f'falls {fall}%'} after "
                 + (f"{battle.adjective(foe, names)} attacks" if foe else "repeated attacks"))
        found = "none" if now < .5 else f"about {round(now)}"
        body = (f"About {round(usual)} civilian ships at a time were in {sector} before the attacks. "
                f"The last {battle.number(len(after))} surveys found {found}. "
                f"{sentence(prose_name(foe, names)) if foe else 'Several factions'} destroyed "
                f"{battle.count(facts['attackers'][foe] if foe else len(hit), 'civilian ship')} there {_span(hit)}.")
        short = risk.shortage_line(db, run, end, sector)
        if short:
            body += " " + short
        yield None, dict(
            tag="Shipping", location=sector, time=after[-1][1], title=title, body=body,
            channels=[f for f in (*facts["byOwner"], *facts["attackers"]) if f in names],
            facts=dict(facts, kind="blockade", topic=f"blockade/{sector}/{hit[0]['time']}", sectors=[sector],
                       usual=round(usual, 1), now=round(now, 1)))


def reports(db, run, clock, names):
    end = clock // 60 * 60
    rows = risk.losses(db, run, end - HOUR - SHIFT_BEFORE, end)
    if rows:
        yield from shifts(db, run, end, names, rows)
        yield from blockades(db, run, end, names, rows)
