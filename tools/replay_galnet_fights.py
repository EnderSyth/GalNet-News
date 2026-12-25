"""Replay retained combat events through GalNet without opening the archive for writes.

Compare each session with a mid-session restore, then drain the retained
save snapshots in isolation. No events from a later branch enter a save.
"""
import argparse
from collections import Counter
from contextlib import closing
import itertools
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "galnet"))
import archive_copy
import combat
import incidents
import newsroom


def restore(desk, key, stamp, names):
    desk.run = "restored"
    desk.frame = dict(time=stamp, playerOrganization=names.get("player"))
    desk.restore_save(desk.run, key, stamp)
    return desk.run


def replay(events, names, checkpoint=None):
    desk = newsroom.Newsroom(":memory:")
    with closing(desk.db) as db:
        run = "replay"
        end = None
        for minute, batch in itertools.groupby(events, key=lambda r: int(r[1] // 60)):
            if end is None:
                end = minute * 60
            while end < minute * 60:
                end += 60
                yield from publish(desk, run, end, names)
            if checkpoint is not None and end >= checkpoint and run == "replay":
                desk.remember_save(run, "midway", end)
                run = restore(desk, "midway", end, names)
            db.executemany("""INSERT INTO events(run, recorded, game_time, kind, subject, before_value, after_value, pending)
                              VALUES (?, 0, ?, ?, ?, '{}', ?, 2)""",
                           ((run, time, kind, subject, raw) for _, time, kind, subject, raw in batch))
        if end is not None:
            # A run with just one minute still exercises restoration at the quiet cutoff.
            for _ in range(2 + combat.QUIET // 60):
                if checkpoint is not None and run == "replay" and end >= checkpoint:
                    desk.remember_save(run, "midway", end)
                    run = restore(desk, "midway", end, names)
                end += 60
                yield from publish(desk, run, end, names)


def publish(desk, run, end, names):
    for key, item in combat.advance(desk.db, run, end, incidents.LOSS_CREDITS, names):
        desk._store(run, item, end, key)
        yield item
    desk.db.execute("UPDATE events SET pending=0 WHERE pending=2")


def signature(item):
    f = item["facts"]
    return (f["topic"], item["time"], item["tag"], f["ships"], f["stations"], f["destroyedCredits"],
            tuple(sorted(f["byOwner"].items())), item["title"], item["body"])


def check_saves(source, names, counts):
    """Test real save boundaries, including the incomplete minute and old-format saves."""
    for key, recorded, stamp, ids, payload in source.execute("""
            SELECT fingerprint, recorded, game_time, article_ids, payload
            FROM save_editions JOIN saved_combat USING(fingerprint) ORDER BY game_time"""):
        desk = newsroom.Newsroom(":memory:")
        with closing(desk.db) as db:
            db.execute("INSERT INTO save_editions VALUES(?,?,?,?)", (key, recorded, stamp, ids))
            db.execute("INSERT INTO saved_combat VALUES(?,?)", (key, payload))
            # Preserve publication metadata. restore_save must reject post-save revisions.
            db.executemany("""INSERT INTO articles(id, run, recorded, original, model, status)
                               VALUES (?, 'parent', ?, ?, '', 'original')""", source.execute("""
                SELECT id, recorded, original FROM articles WHERE id IN (SELECT value FROM json_each(?))
                AND json_extract(original,'$.tag') IN ('Losses','Battle')""", (ids,)))
            # The source database retains ancestry for the active run only.
            # Restore each save's own ancestry and bounded combat evidence here.
            lineage = source.execute("SELECT ranges FROM collection_saves WHERE fingerprint=?", (key,)).fetchone()
            if lineage:
                db.execute("INSERT INTO collection_saves VALUES(?,?)", (key, lineage[0]))
            run = restore(desk, key, stamp, names)
            if lineage:
                for parent, cutoff in json.loads(lineage[0]):
                    db.executemany("""INSERT INTO events(run,game_time,kind,subject,after_value,pending)
                                      VALUES(?,?,?,?,?,0)""", source.execute("""
                        SELECT run,game_time,kind,subject,after_value FROM events WHERE run=?
                        AND kind IN ('hit','loss') AND game_time BETWEEN ? AND ? ORDER BY game_time,id""",
                        (parent, stamp - max(newsroom.HOURS)*3600, min(stamp, cutoff))))
            counts["saves"] += 1
            previous = {}
            for when, raw in db.execute("SELECT recorded, original FROM edition_articles WHERE run=?", (run,)):
                item = json.loads(raw)
                if when > recorded or item["time"] > stamp:
                    raise ValueError("Future article inherited across a save boundary")
                f = item["facts"]
                if item["tag"] == "Losses" and item.get("copyVersion") != archive_copy.VERSION:
                    patch = archive_copy.refresh(db, run, item, names, incidents.LOSS_CREDITS)
                    if patch:
                        if patch["title"] != item["title"]:
                            counts["refreshed"] += 1
                        f = patch["facts"]
                previous[f["topic"]] = f
            end = int(stamp // 60) * 60
            for _ in range(2 + combat.QUIET // 60):
                end += 60
                for item in publish(desk, run, end, names):
                    f = item["facts"]
                    if f["lastContact"] > stamp:
                        raise ValueError("Post-save event in restored combat")
                    counts["restored"] += 1
                    old = previous.get(f["topic"])
                    # Previously published wording can predate the current templates.
                    # Compare the subject and event time where the old editor recorded both.
                    if (old and old.get("angle") and item["tag"] == "Losses"
                            and all(old.get(k) == f[k] for k in ("ships", "stations", "destroyedCredits"))):
                        counts["comparable"] += 1
                        if old["angle"] != f["angle"] or old.get("headlineAt") != f.get("headlineAt"):
                            counts["changed"] += 1
                            print(f"Changed restored lead at {stamp} in {item['location']}", file=sys.stderr)
                    previous[f["topic"]] = f


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--organization", default="Independent operator", help="Name to use for the player in this replay")
    parser.add_argument("--jsonl", action="store_true", help="Print each generated version to stdout")
    args = parser.parse_args()
    names = {f: name for f, (_, name) in newsroom.FACTIONS.items()} | {"player": args.organization}
    counts = Counter()
    with closing(sqlite3.connect(args.archive.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        for kind, n in source.execute("SELECT kind, count(*) FROM events WHERE kind IN ('hit','loss') GROUP BY kind"):
            counts[kind] = n
        events = source.execute("""SELECT run, game_time, kind, subject, after_value FROM events
                                   WHERE kind IN ('hit','loss') ORDER BY run, game_time, id""")
        for _, batch in itertools.groupby(events, key=lambda row: row[0]):
            counts["sessions"] += 1
            rows = list(batch)
            checkpoint = (int(rows[len(rows)//2][1] // 60) + 1) * 60
            direct = list(replay(rows, names))
            resumed = list(replay(rows, names, checkpoint))
            if sorted(map(signature, direct)) != sorted(map(signature, resumed)):
                counts["mismatches"] += 1
                print(f"Different output after reload in session {counts['sessions']}", file=sys.stderr)
            previous = {}
            for item in direct:
                counts[item["tag"]] += 1
                if args.jsonl:
                    print(json.dumps(dict(session=counts["sessions"], story=item)))
                if item["tag"] != "Losses":
                    continue
                facts = item["facts"]
                topic = facts["topic"]
                toll = (facts["ships"], facts["stations"])
                old = previous.get(topic)
                if old and old[0] == toll and old[1] != item["title"]:
                    counts["flips"] += 1
                    print(f"Unchanged toll in {item['location']} · {old[1]} -> {item['title']}", file=sys.stderr)
                previous[topic] = toll, item["title"]
        check_saves(source, names, counts)
    print(f"{counts['mismatches']} sessions differed after a mid-session reload. "
          f"{counts['saves']} archived saves produced {counts['restored']} updates, "
          f"{counts['comparable']} with comparable prior leads, {counts['changed']} changed. "
          f"{counts['refreshed']} older titles refreshed before comparison.", file=sys.stderr)
    print(f"{counts['sessions']} sessions, {counts['loss']} losses and {counts['hit']} hits. "
          f"{counts['Losses']} Losses and {counts['Battle']} Battle versions. "
          f"{counts['flips']} Losses headline changes without a new loss.", file=sys.stderr)
    return int(bool(counts["flips"] or counts["mismatches"] or counts["changed"]))


if __name__ == "__main__":
    sys.exit(main())
