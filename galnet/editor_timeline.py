"""Chronology of reconciled losses in one GalNet report, in game seconds."""
from collections import Counter
from itertools import groupby
import math

if __package__:
    from . import editor_evidence
else:
    import editor_evidence


class InvalidWindow(ValueError):
    pass


def event(row):
    return dict(time=row["time"], sector=row["sector"], owner=row["owner"], killer=row["other"],
                asset=row["asset"], code=row["code"], model=row["model"],
                ship_class=editor_evidence.ship_class(row["model"]) if row["asset"] == "ship" else None)


def totals(rows):
    ships, stations, kills = Counter(), Counter(), Counter()
    for r in rows:
        if r["asset"] == "ship":
            ships[r["owner"]] += 1
            kills[r["other"]] += 1
        else:
            stations[r["owner"]] += 1
    return dict(ships_lost=ships, stations_lost=stations, ships_destroyed_by=kills)


def _window(rows, args, start, end):
    """Select an inclusive window without inventing an ordering within a game tick."""
    filters = {k: args[k] for k in ("owner", "sector", "model") if k in args}
    if any(not isinstance(v, str) or not v for v in filters.values()):
        raise InvalidWindow("Use nonempty strings for owner, sector and model.")
    if "first_code" in args or "last_code" in args:
        if filters or "start" in args or "end" in args or "first_code" not in args:
            raise InvalidWindow("Give first_code and optionally last_code alone.")
        def lookup(code):
            found = [r["time"] for r in rows if r["code"] == code and code]
            if len(found) != 1:
                raise InvalidWindow("No unique event for this code in the story. Use exact times.")
            return found[0]
        left = lookup(args["first_code"])
        right = lookup(args["last_code"]) if "last_code" in args else left
    elif filters:
        if "start" in args or "end" in args:
            raise InvalidWindow("Use either a model/owner/sector selection or precise game times.")
        hits = [r for r in rows if all(r[k] == v for k, v in filters.items())]
        if not hits:
            raise InvalidWindow("No matching losses. Check faction IDs and exact model and sector names.")
        left, right = hits[0]["time"], hits[-1]["time"]
    else:
        left, right = args.get("start", start), args.get("end", end)
    if (not all(type(t) in (int, float) and math.isfinite(t) for t in (left, right))
            or not start <= left <= right <= end):
        raise InvalidWindow("Times must be ordered and within the stated report window.")
    return left, right


def _run(rows):
    """Longest run of consecutive ship kills in one direction. Tied opposites break it."""
    current, best, last = [], [], None
    for _, batch in groupby(rows, key=lambda r: r["time"]):
        group = list(batch)
        pairs = {(r["other"], r["owner"]) for r in group if r["asset"] == "ship"}
        pair = next(iter(pairs)) if len(pairs) == 1 else None
        if (not pair or pair[0] == pair[1] or any(k in (None, "", "unknown", "ownerless") for k in pair)
                or any(r["asset"] != "ship" for r in group)):
            current, last = [], None
            continue
        if pair != last:
            current = []
        last = pair
        current.extend(group)
        if len(current) >= len(best):
            best = current
    if len(best) >= 2:
        return dict(killer=best[0]["other"], victim=best[0]["owner"], ships=len(best),
                    first=event(best[0]), last=event(best[-1]))


def timeline(item, rows, args):
    facts = item["facts"]
    start = facts["start"]
    end = min(item["time"], facts.get("lastContact", item["time"]))
    left, right = _window(rows, args, start, end)
    before = [r for r in rows if r["time"] < left]
    during = [r for r in rows if left <= r["time"] <= right]
    after = [r for r in rows if r["time"] > right]
    result = dict(story_start=start, story_end=end, window_start=left, window_end=right,
                  duration_seconds=round(right-left, 3), whole_report=totals(rows),
                  before=totals(before), during=totals(during), after=totals(after),
                  scope="Counts use the full story scope. Filters locate the inclusive window only. "
                        "Equal timestamps have no known order. A gap in losses is not proof of a lull.")
    for label, group, index, boundary in (("previous", before, -1, left), ("next", after, 0, right)):
        if group:
            result[label] = dict(event(group[index]), seconds_from_window=round(abs(group[index]["time"]-boundary), 3))
    if during:
        result.update(first_in_window=event(during[0]), last_in_window=event(during[-1]))
    if len(during) > 1:
        a, b = max(zip(during, during[1:]), key=lambda ab: ab[1]["time"] - ab[0]["time"])
        result["longest_gap_between_losses"] = dict(seconds=round(b["time"]-a["time"], 3),
                                                    previous_code=a["code"], next_code=b["code"])
    # A partial ledger (e.g. only civilian losses) cannot establish an unanswered sequence.
    if item["tag"] in ("Battle", "Losses", "War"):
        result["longest_consecutive_ship_kills_in_window"] = _run(during)
        if after:
            result["longest_consecutive_ship_kills_after_window"] = _run(after)
    return result
