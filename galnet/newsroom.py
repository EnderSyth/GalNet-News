"""One writer consumes the bridge, independently of viewers and model inference."""
import json
import math
import re
import sqlite3
import time
import zlib
from uuid import uuid4

if __package__:
    from . import (archive_copy, incidents, intel, frontpage, combat, economy, figures, war, contest, collection, raids, threats,
                   invasions, battle, voice, outlook, saga)
else:
    import archive_copy, incidents, intel, frontpage, combat, economy, figures, war, contest, collection, raids, threats, invasions, battle, voice, outlook, saga

FACTIONS = {
    "terran": ("TER", "Terran Protectorate"), "argon": ("ARG", "Argon Federation"),
    "antigone": ("ANT", "Antigone Republic"), "teladi": ("TEL", "Teladi Company"),
    "paranid": ("PAR", "Godrealm of the Paranid"), "holyorder": ("HOP", "Holy Order of the Pontifex"),
    "split": ("ZYA", "Zyarth Patriarchy"), "boron": ("BOR", "Queendom of Boron"), "xenon": ("XEN", "Xenon")
}
RELATIONS = {"A": "ally", "W": "hostile", "E": "enemy", "N": "neutral"}
EVENT_LIMIT, ARTICLE_LIMIT, SAVE_LIMIT = 100_000, 4096, 500
ARCHIVE_VERSION = 1  # Earlier GalNet News archives used SQLite's default of zero.
RECENT_SAVES = 50  # Their reports outlast others when the archive is full.
HOURS = (1, 2, 4, 8)
DEFAULT_HOURS = 2
DESK_LIMIT = 20
DAY = 86400
# One article follows these stories as they develop, including across a loaded save.
EVOLVING = ("Losses", "Battle", "Shortage", "Trade", "War", "Contest")
THREADED = (*EVOLVING, "Territory", "Intel", "Capture", "Construction", "Defence", "Shipping")

# Use the map's faction labels in headlines. Keep the full names in running copy.
HEADLINE_NAMES = {name: battle.ADJECTIVES[f] for f, (_, name) in FACTIONS.items()}
HEADLINE_NAMES.update({voice.OTHER_NAMES[f]: battle.ADJECTIVES[f]
                       for f in ("scaleplate", "loanshark", "ministry", "hatikvah")})
HEADLINE_NAMES[voice.OTHER_NAMES["pioneers"]] = "Pioneers"
HEADLINE_COUNTS = {word: str(n) for n, word in enumerate(battle.NUMBERS) if n > 0}
HEADLINE_COUNTS.update(dict(second="2nd", third="3rd", fourth="4th", fifth="5th", sixth="6th",
                            seventh="7th", eighth="8th", ninth="9th", tenth="10th", eleventh="11th", twelfth="12th"))
HEADLINE_WORDS = re.compile(r"\b(?:" + "|".join(map(re.escape, HEADLINE_NAMES)) + "|" +
                            "|".join(HEADLINE_COUNTS) + r")\b|^(?:" +
                            "|".join(w.capitalize() for w in HEADLINE_COUNTS) + r")\b")


def _headline(title, facts, location):
    """Format generated headlines only. Names can include numbers or even a faction's name."""
    names = [location, facts.get("playerOrganization"), facts.get("assetName"),
             facts.get("stationName"), facts.get("wareName")]
    protected = [(start, start + len(name)) for name in names if name and (start := title.rfind(name)) >= 0]

    def replace(match):
        if any(start <= match.start() and match.end() <= end for start, end in protected):
            return match[0]
        return HEADLINE_NAMES.get(match[0]) or HEADLINE_COUNTS[match[0].lower()]

    return HEADLINE_WORDS.sub(replace, title)


def report_names(frame):
    names = {key: name for key, (_, name) in FACTIONS.items()}
    if frame.get("playerOrganization"):
        names["player"] = frame["playerOrganization"]
    return names


def _legacy_names(item, boron):
    def corrected(text):
        text = text.replace("Kingdom of Boron", FACTIONS["boron"][1])
        if boron and "Kingdom" in text:
            text = re.sub(r"\b([Tt]he) Kingdom\b(?! End\b)", r"\1 Queendom", text)
        return text

    for key in ("title", "body"):
        if key in item:
            item[key] = corrected(item[key])
    if item.get("notes"):
        item["notes"] = [corrected(line) for line in item["notes"]]


def report_voice(item):
    """Read older GalNet News copy in third person without rewriting saved or imported news."""
    facts = item.get("facts", {})
    if item.get("sourceKey") or item.get("status") == "source":
        return item
    boron = "boron" in item.get("channels", ())
    _legacy_names(item, boron)
    if facts.get("public"):
        facts["public"] = dict(facts["public"])
        _legacy_names(facts["public"], boron)
    if item["tag"] == "Capture" and not facts.get("confirmedCapture"):
        item["title"] = item["title"].replace(" takes control of ", " acquires ", 1).replace(
            " take control of ", " acquire ", 1)
    if not item.get("original"):
        for copy in (item, facts.get("public")):
            if copy:
                copy["title"] = _headline(copy["title"], facts, item.get("location"))
    if item["tag"] in ("Battle", "Losses"):
        if item.get("notes"):
            item["notes"] = [s for s in item["notes"] if not s.endswith(
                " came under fire and survived the reported fighting.")]
        if facts.get("angle") == "sweep" and item["title"].endswith(" without a loss"):
            item["title"] = item["title"].removesuffix(" without a loss") + " with no reported losses"
        item["body"] = re.sub(r"The (?:fighting|shooting) has since stopped\.",
                              "No further fighting has been reported.", item["body"])
        if facts.get("angle") == "player":
            org = facts.get("playerOrganization")
            if org and not org.lower().endswith(" forces"):
                item["body"] = item["body"].replace(org + " destroyed ", org + " forces destroyed ", 1)
            item["body"] = re.sub(r", and ([^,.\n]+) another (\w+)\.", r", while \1 accounted for another \2.",
                                  item["body"], count=1)
    if "playerOrganization" in facts:
        return item
    if item["tag"] in ("Losses", "Battle", "War", "Contest") and (
            "player" in facts.get("factions", []) or "player" in facts.get("sides", {})
            or "player" in facts.get("parties", []) or facts.get("attacker") == "player"):
        item["title"] = item["title"].replace("Your forces destroy ", "Independent operator destroys ")
        item["body"] = item["body"].replace("Your forces ", "An independent operator ").replace(
            "your forces ", "an independent operator ")
    elif item["tag"] == "Intel" and facts.get("kind") == "warning":
        item["body"] = (item["body"].replace("You have ", "An independent operator has ")
                        .replace("attack all your ships", "attack all of its ships")
                        .replace("attack your military ships", "attack its military ships")
                        .replace("attack you on sight", "attack its ships on sight"))
    return item


def valid(frame):
    try:
        rows = frame["factions"]
        ids = {r["id"] for r in rows}
        mission = frame["mission"]
        return (frame["schema"] == 1 and 0 < len(rows) == len(ids) and ids <= FACTIONS.keys()
                and all(isinstance(frame[k], str) and 0 < len(frame[k]) <= 512 for k in ("session", "ship", "sector"))
                and math.isfinite(frame["time"]) and 0 <= frame["time"] < 1e15
                and type(frame["published"]) is int and type(frame["offers"]) is int and frame["offers"] >= 0
                and all(type(r["sectors"]) is int and 0 <= r["sectors"] <= 2**32 - 1
                        and set(r["relations"]) == ids - {r["id"]}
                        and all(v in RELATIONS for v in r["relations"].values()) for r in rows)
                and (mission is None or all(isinstance(mission[k], str) for k in ("id", "title", "body", "reward"))))
    except (TypeError, KeyError, AttributeError, OverflowError):
        return False


def readings(frame):
    # Local changes are useful for the record but are not galaxy news.
    yield "navigation", "player", [frame["ship"], frame["sector"]]
    yield "blackboard", "player", [frame["offers"], (frame["mission"] or {}).get("id")]
    for faction in frame["factions"]:
        name = faction["id"]
        yield "territory", name, faction["sectors"]
        for other, status in faction["relations"].items():
            yield "diplomacy", name + "/" + other, status


def changes(old, frame):
    previous = {(kind, key): value for kind, key, value in readings(old)}
    for kind, key, value in readings(frame):
        before = previous.get((kind, key))
        if before is not None and before != value:
            yield kind, key, before, value


def owner_updates(page, known):
    """Read one page of current map state. Omitted sectors keep their last reading."""
    if not isinstance(page, dict):
        return {}
    return {sector: owner for sector, owner in page.items()
            if isinstance(sector, str) and 0 < len(sector) <= 512 and sector.strip()
            and sector not in (combat.UNKNOWN, "Unknown System")
            and isinstance(owner, str) and owner != "unknown"
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", owner) and known.get(sector) != owner}


def transfer(first, last, changes, names=None):
    """Report the confirmed owners at either end of one sector's reporting window."""
    previous, current = first["previous"], last["current"]
    sector = last["sector"]
    old = first["previousName"].strip() or FACTIONS.get(previous, ("", previous))[1]
    new = last["currentName"].strip() or FACTIONS.get(current, ("", current))[1]
    if previous == "player":
        old = combat.faction_name("player", names or {})
    if current == "player":
        new = combat.faction_name("player", names or {})
    if current == "ownerless":
        status = "contested" if last["contested"] else "unclaimed"
        title = f"{sector} {status} as {old} loses control"
        body = f"No faction took over {sector} when {old} lost control."
    elif previous == "ownerless":
        claimant = combat.faction_name(current, names or {}) if current in FACTIONS else new
        title = f"{claimant} claims {sector}"
        subject = combat.prose_name(current, names or {}) if current in FACTIONS else new
        body = f"{sector}, previously unclaimed, now belongs to {subject}."
    else:
        title = f"{new} takes control of {sector} from {old}"
        body = f"{new} now holds {sector}, previously controlled by {old}."
    if current != "ownerless" and last["contested"]:
        body += " The sector remains contested."
    if changes > 1:
        body += f" GalNet News recorded {changes} ownership changes during this reporting window."
    return dict(tag="Territory", location=sector, time=last["time"], title=title, body=body,
                channels=[f for f in (previous, current) if f in FACTIONS],
                facts=dict(topic="control/" + first["code"], sector=sector, previous=previous, current=current,
                           **({"playerOrganization": (names or {}).get("player")} if "player" in (previous, current) else {}),
                           previousName=old, currentName=new, contested=last["contested"], changes=changes,
                           first=first["time"], last=last["time"]))


def sector_counts(article, counts):
    article["facts"]["sectors"] = counts
    for faction, count in counts.items():
        unit = "sector" if count == 1 else "sectors"
        article["body"] += f" {FACTIONS[faction][0]} now controls {count} {unit}."
    return article


def compose(events, names=None):
    """Render only persisted observations. Never infer a conquest from a count."""
    groups = {}
    transfers = {}
    for event in events:
        kind, key = event["kind"], event["subject"]
        if kind == "control":
            transfers.setdefault(key, []).append(json.loads(event["after_value"]))
            continue
        group = groups.setdefault((kind, key), {
            "from": json.loads(event["before_value"]), "first": event["game_time"], "changes": 0})
        group.update(to=json.loads(event["after_value"]), last=event["game_time"], changes=group["changes"] + 1)

    for updates in transfers.values():
        first, last = updates[0], updates[-1]
        if first["previous"] != last["current"]:
            yield transfer(first, last, len(updates), names)

    for (kind, key), facts in sorted(groups.items(), key=lambda entry: entry[1]["last"]):
        before, after = facts["from"], facts["to"]
        if before == after:
            continue
        ids = key.split("/")
        code, name = FACTIONS[ids[0]]
        if kind == "territory":
            delta = after - before
            units = "sector" if abs(delta) == 1 else "sectors"
            verb = "gains" if delta > 0 else "loses"
            title = f"{name} {verb} {abs(delta)} {units}"
            body = (f"The latest survey puts {after} {'sector' if after == 1 else 'sectors'} under {code} control, "
                    f"{'up' if delta > 0 else 'down'} from {before} at the start of the reporting window.")
            body += " This survey recorded only faction totals. The sector and ownership change remain unconfirmed."
            if facts["changes"] > 1:
                body += f" GalNet News recorded {facts['changes']} changes to the tally over that period."
        elif kind == "diplomacy":
            # X4 relations are directional. Collapse only identical reciprocal changes.
            reverse = groups.get((kind, "/".join(reversed(ids))))
            mutual = reverse == facts
            if mutual and ids[0] > ids[1]:
                continue
            other_code, other = FACTIONS[ids[1]]
            code += (" ↔ " if mutual else " → ") + other_code
            old, new = RELATIONS[before], RELATIONS[after]
            facts = dict(facts, mutual=mutual, previous_status=old, current_status=new)
            if mutual:
                if after == "A":
                    title = f"{name} and {other} now list each other as allies"
                elif after == "W":
                    title = f"Relations between {name} and {other} turn hostile"
                else:
                    title = f"{name} and {other} revise diplomatic ties"
                body = f"Both factions changed their assessment of each other from {old} to {new}."
            else:
                title = f"{name} revises its stance toward {other}"
                body = f"The {FACTIONS[ids[0]][0]} assessment of {other} changed from {old} to {new}."
        else:
            continue
        yield dict(tag=kind.title(), location=code, channels=ids, time=facts["last"],
                   title=title, body=body, facts=facts)


def briefing(frame):
    counts = {r["id"]: r["sectors"] for r in frame["factions"]}
    ordered = sorted(counts, key=counts.get, reverse=True)
    totals = ", ".join(f"{FACTIONS[k][0]} {counts[k]}" for k in ordered)
    return dict(tag="Briefing", location="GalNet", channels=ordered, time=frame["time"],
                title=f"Territory survey covers {sum(counts.values())} sectors",
                body=f"Opening count across {len(ordered)} monitored factions. Sectors held by faction — {totals}.",
                facts={"sectors": counts})


class Newsroom:
    def __init__(self, path, window=300, model="", loss_credits=incidents.LOSS_CREDITS):
        if window < 1:
            raise ValueError("Window must be positive")
        if loss_credits < 1:
            raise ValueError("Loss threshold must be positive")
        self.loss_credits = loss_credits
        self.news_revision = 0
        self._archive_copy = {}
        self._field, self._outlook, self._sagas = saga.Field(), outlook.Outlook(), {}
        self.collector = collection.Collector(track_products=bool(model))
        self.planned, self.briefed, self.defended = None, False, None
        self.window, self.model = window, model
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        try:
            self._open_archive()
        except Exception:
            self.db.close()
            raise

    def _open_archive(self):
        # Check identity and compatibility before switching journal modes, upgrading or pruning.
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, ARCHIVE_VERSION):
            raise sqlite3.DatabaseError(f"Unsupported GalNet News archive version {version}. Check the companion version.")
        tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and "checkpoint" not in tables:
            raise sqlite3.DatabaseError("Unrecognised GalNet News archive. Check the database path.")
        state = self.db.execute("SELECT * FROM checkpoint").fetchone() if tables else None
        self.frame = json.loads(state["frame"]) if state else None
        if state and not valid(self.frame):
            raise sqlite3.DatabaseError("Invalid GalNet News checkpoint. Check the archive and bridge version.")
        self.run = state["run"] if state else None
        self.end = state["window_end"] if state else None
        upgrade = not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='engagements'").fetchone()
        self.db.executescript("""
            PRAGMA auto_vacuum=INCREMENTAL;
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA wal_autocheckpoint=256;
            PRAGMA journal_size_limit=1048576;
            CREATE TABLE IF NOT EXISTS checkpoint (
                id INTEGER PRIMARY KEY CHECK(id=1), run TEXT, frame TEXT, window_end REAL);
            CREATE TABLE IF NOT EXISTS engagements (
                run TEXT, sector TEXT, state TEXT, PRIMARY KEY(run, sector));
            CREATE TABLE IF NOT EXISTS recent_fights (
                run TEXT, sector TEXT, state TEXT, PRIMARY KEY(run, sector));
            CREATE TABLE IF NOT EXISTS fight_frames (
                run TEXT, boundary REAL, states BLOB, PRIMARY KEY(run,boundary));
            CREATE TABLE IF NOT EXISTS saved_combat (fingerprint TEXT PRIMARY KEY, payload BLOB);
            CREATE TABLE IF NOT EXISTS fight_restore (run TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS sector_owners (
                run TEXT, sector TEXT, owner TEXT, seen REAL, PRIMARY KEY(run, sector));
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, run TEXT, recorded REAL, game_time REAL, kind TEXT,
                subject TEXT, before_value TEXT, after_value TEXT, pending INTEGER);
            CREATE INDEX IF NOT EXISTS event_pending ON events(run, pending, id);
            CREATE INDEX IF NOT EXISTS event_subject ON events(run, kind, subject, game_time);
            CREATE INDEX IF NOT EXISTS event_time ON events(run, kind, game_time);
            CREATE INDEX IF NOT EXISTS event_sector ON events(run, kind, json_extract(after_value, '$.sector'), game_time);
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT, recorded REAL, original TEXT,
                model TEXT, status TEXT, rewrite TEXT);
            CREATE INDEX IF NOT EXISTS article_run ON articles(run, id);
            CREATE INDEX IF NOT EXISTS article_topic ON articles(run, json_extract(original, '$.facts.topic'), id);
            CREATE INDEX IF NOT EXISTS article_time ON articles(run, json_extract(original, '$.time') DESC, id DESC);
            CREATE UNIQUE INDEX IF NOT EXISTS public_item ON articles(run, json_extract(original, '$.sourceKey'))
                WHERE json_extract(original, '$.sourceKey') IS NOT NULL;
            CREATE TABLE IF NOT EXISTS save_editions (
                fingerprint TEXT PRIMARY KEY, recorded REAL, game_time REAL, article_ids TEXT);
            CREATE TABLE IF NOT EXISTS inherited (
                article_id INTEGER PRIMARY KEY, run TEXT);
            CREATE TABLE IF NOT EXISTS saved_reports (fingerprint TEXT PRIMARY KEY, payload BLOB);
            CREATE TABLE IF NOT EXISTS report_versions (
                replaced REAL, id INTEGER, run TEXT, original TEXT, model TEXT, status TEXT, rewrite TEXT);
            CREATE TABLE IF NOT EXISTS restored_charts (
                article_id INTEGER PRIMARY KEY, recorded REAL, counts TEXT);
            CREATE VIEW IF NOT EXISTS edition_articles AS
                SELECT id, run, recorded, original, model, status, rewrite FROM articles
                UNION ALL
                SELECT a.id, i.run, a.recorded, a.original, a.model, a.status, a.rewrite
                FROM inherited i JOIN articles a ON a.id=i.article_id;
        """)
        collection.setup(self.db)
        economy.setup(self.db)
        intel.setup(self.db)
        ledger = self.db.execute("SELECT 1 FROM sqlite_master WHERE name='war_log'").fetchone()
        war.setup(self.db)
        threats.setup(self.db)
        invasions.setup(self.db)
        if version == 0:
            self.db.execute(f"PRAGMA user_version={ARCHIVE_VERSION}")
        if upgrade and self.frame:
            with self.db:
                combat.resume(self.db, self.run, self.frame["time"])
        if self.frame and (not ledger or war.incomplete(self.db, self.run)):
            with self.db:
                war.seed(self.db, self.run)
        self.owners = self._load_owners()
        self.assets, self.scores, self.plans = {}, {}, intel.published(self.db, self.run)
        self.inventory_ready = False
        self._stock_ready_at = self._stock_gap = self._stock_latest = None
        self.prune(time.time())
        if self.frame:
            with self.db:
                names = report_names(self.frame)
                for key, story in combat.upgrade_fights(self.db, self.run, self.frame["time"], self.loss_credits, names):
                    self._store(self.run, story, time.time(), key)
                invasions.seed(self.db, self.run)
                war.recover_hulls(self.db, self.run)
                war.recover_owners(self.db, self.run)
                war.recover_values(self.db, self.run)
                combat.revalue_fights(self.db, self.run)
                repaired = self._reconcile_invasions()
                self._refresh_wars()
                self._refresh_contests(self.run, self.frame["time"], time.time(), repaired=repaired)

    def _reconcile_invasions(self):
        repaired = set()
        for key, story in invasions.reconcile(self.db, self.run, self.frame["time"], report_names(self.frame)):
            self._store(self.run, story, time.time(), key)
            repaired.add(story["location"])
        self.plans = intel.published(self.db, self.run)
        return repaired

    def _refresh_contests(self, run, clock, now, names=None, repaired=()):
        names = names or report_names(self.frame)
        owners = dict(self.db.execute("SELECT sector, owner FROM sector_owners WHERE run=?", (run,)))
        for key, story in contest.update(self.db, run, clock, owners, names, repaired):
            self._store(run, story, now, key)

    def _refresh_wars(self):
        names = report_names(self.frame)
        end = self.frame["time"] // 60 * 60
        for key, story in war.balance(self.db, self.run, end, names, refresh_only=True):
            self._store(self.run, story, time.time(), key)

    def _load_owners(self):
        """The latest observed owner of each sector in this run."""
        saved = "SELECT sector, owner FROM sector_owners WHERE run=?"
        found = dict(self.db.execute(saved, (self.run,)).fetchall())
        if found or not self.run:
            return found
        # On upgrade, recover owners from the observations already recorded.
        with self.db:
            for raw, in self.db.execute("""SELECT after_value FROM events WHERE run=? AND kind IN
                    ('hit','loss','shortage','control') ORDER BY game_time, id""", (self.run,)).fetchall():
                self._note_owner(self.run, json.loads(raw))
        return dict(self.db.execute(saved, (self.run,)).fetchall())

    def _note_owner(self, run, event):
        owner = event["current"] if event["kind"] == "control" else event.get("sectorOwner")
        if owner and owner != "unknown" and event["sector"] != combat.UNKNOWN:
            self.db.execute("""INSERT INTO sector_owners VALUES(?,?,?,?) ON CONFLICT(run, sector)
                               DO UPDATE SET owner=excluded.owner, seen=excluded.seen
                               WHERE excluded.seen >= seen""", (run, event["sector"], owner, event["time"]))

    def _cap_economy(self):
        # Bound abandoned timelines as well as each run's rolling day of operator data.
        self.db.execute("""DELETE FROM operator_history WHERE rowid <= (
            SELECT rowid FROM operator_history ORDER BY rowid DESC LIMIT 1 OFFSET 6000)""")
        # Only the active session can still drain a partial minute of readings.
        self.db.execute("""DELETE FROM events WHERE kind='shortage'
            AND (pending=0 OR run IS NOT (SELECT run FROM checkpoint)) AND id <= (
            SELECT id FROM events WHERE kind='shortage' ORDER BY id DESC LIMIT 1 OFFSET 40000)""")
        self.db.execute("""DELETE FROM economic_history WHERE rowid <= (
            SELECT rowid FROM economic_history ORDER BY rowid DESC LIMIT 1 OFFSET 150000)""")

    def prune(self, now, clock=None):
        self.news_revision += 1
        if clock is None and self.frame:
            clock = self.frame["time"]
        with self.db:
            # Count rows, never days. Someone who returns after a month expects the save's history.
            self.db.execute("""DELETE FROM events WHERE id <= (
                SELECT id FROM events WHERE kind!='shortage' ORDER BY id DESC LIMIT 1 OFFSET ?)
                AND kind!='shortage'""", (EVENT_LIMIT,))
            if self.db.execute("SELECT count(*) FROM articles").fetchone()[0] > ARTICLE_LIMIT:
                # Keep the full selectable edition first, including exact-save links, then what recent saves need.
                # A battle update changes publication time without changing its ID.
                self.db.execute("""DELETE FROM articles WHERE id IN (
                    SELECT id FROM articles ORDER BY id IN (
                        SELECT id FROM edition_articles WHERE run=?
                        AND json_extract(original,'$.time') BETWEEN ? AND ?
                    ) DESC, id IN (
                        SELECT ids.value FROM (SELECT article_ids FROM save_editions ORDER BY recorded DESC LIMIT ?),
                        json_each(article_ids) ids
                    ) DESC, recorded DESC, id DESC LIMIT -1 OFFSET ?)""",
                    (self.run, (clock or 0) - max(HOURS) * 3600, clock, RECENT_SAVES, ARTICLE_LIMIT))
            self.db.execute("DELETE FROM inherited WHERE article_id NOT IN (SELECT id FROM articles)")
            self._cap_economy()
            collection.prune(self.db, self.run)
            invasions.prune(self.db)
            self.db.execute("DELETE FROM restored_charts WHERE article_id NOT IN (SELECT id FROM articles)")
            self.db.execute("""DELETE FROM save_editions WHERE fingerprint IN (
                SELECT fingerprint FROM save_editions ORDER BY recorded DESC LIMIT -1 OFFSET ?)""", (SAVE_LIMIT,))
            self.db.execute("DELETE FROM saved_combat WHERE fingerprint NOT IN (SELECT fingerprint FROM save_editions)")
            self.db.execute("DELETE FROM saved_reports WHERE fingerprint NOT IN (SELECT fingerprint FROM save_editions)")
            self.db.execute("DELETE FROM saved_supply WHERE fingerprint NOT IN (SELECT fingerprint FROM save_editions)")
            self.db.execute("""DELETE FROM saved_stock WHERE fingerprint NOT IN (
                SELECT fingerprint FROM save_editions ORDER BY recorded DESC LIMIT ?)""", (2 * RECENT_SAVES,))
            self.db.execute("DELETE FROM saved_war WHERE fingerprint NOT IN (SELECT fingerprint FROM save_editions)")
            self.db.execute("PRAGMA incremental_vacuum(256)")
        self.next_prune = now + 3600

    def _store(self, run, article, now, article_id=None):
        self.news_revision += 1
        # A named organisation is a participant, not a selectable faction channel.
        if "player" in article["channels"]:
            article = dict(article, channels=[f for f in article["channels"] if f != "player"])
        if article["tag"] in ("Trade", "Shortage", "War", "Losses", "Battle", "Intel", "Construction", "Territory"):
            article = dict(article, copyVersion=archive_copy.VERSION)
        if article["tag"] in figures.VALUED:
            article = dict(article, roundedFigures=True)
        status = "pending" if self.model else "original"
        topic = article.get("facts", {}).get("topic")
        if article["tag"] in (*EVOLVING, "Intel") and topic:
            # Debriefing can recover the original plan topic after a reload,
            # including when updating an existing local article.
            self.db.execute("""DELETE FROM inherited WHERE run=? AND article_id IN (
                SELECT id FROM articles WHERE json_extract(original,'$.facts.topic')=?)""", (run, topic))
            if article_id is None and article["tag"] == "Intel" and topic.startswith("plan/"):
                row = self.db.execute("""SELECT id FROM articles WHERE run=?
                    AND json_extract(original,'$.facts.topic')=?""", (run, topic)).fetchone()
                if row:
                    article_id = row[0]
        if article_id is not None:
            # A save is noticed some seconds after X4 writes it. It needs the text from before that.
            self.db.execute("DELETE FROM report_versions WHERE replaced NOT BETWEEN ? AND ?", (now - 600, now))
            self.db.execute("""INSERT INTO report_versions SELECT ?, id, run, original, model, status, rewrite
                               FROM articles WHERE run=? AND id=?""", (now, run, article_id))
            self.db.execute("""UPDATE articles SET original=?, recorded=?, model=?, status=?, rewrite=NULL
                               WHERE run=? AND id=?""",
                            (json.dumps(article), now, self.model, status, run, article_id))
            return
        self.db.execute("""INSERT INTO articles(run, recorded, original, model, status)
                           VALUES(?, ?, ?, ?, ?)""",
                        (run, now, json.dumps(article), self.model, status))

    def first_frame(self):
        """The game time and the real time at which this run began."""
        row = self.db.execute("""SELECT json_extract(original,'$.time'), recorded FROM articles WHERE run=?
                                 AND json_extract(original,'$.tag')='Briefing' ORDER BY id LIMIT 1""", (self.run,)).fetchone()
        return tuple(row) if row else None

    def remember_save(self, run, fingerprint, stamp):
        """Freeze the edition for this exact file: its report IDs, and the text of those that can still change."""
        ids = [row[0] for row in self.db.execute("""
            SELECT id FROM edition_articles WHERE run=? AND status!='source'
              AND json_extract(original,'$.tag')!='Briefing'
              AND json_extract(original,'$.time') BETWEEN ? AND ?
              AND (json_extract(original,'$.tag')!='Shortage' OR
                   json_extract(original,'$.facts.uncovered') IS NOT NULL)
            ORDER BY id""", (run, stamp - max(HOURS) * 3600, stamp))]
        # Older runs are finished, so only this run's reports can change after the save.
        fields = "id, run, original, model, status, rewrite"
        texts = {row[0]: list(row) for row in self.db.execute(f"""
            SELECT {fields} FROM articles WHERE run=? AND id IN (SELECT value FROM json_each(?))
              AND json_extract(original,'$.tag') IN (SELECT value FROM json_each(?))
              AND json_extract(original,'$.facts.topic') IS NOT NULL""",
            (run, json.dumps(ids), json.dumps([*EVOLVING, "Intel", "Territory"])))}
        for row in self.db.execute(f"""SELECT {fields} FROM report_versions v WHERE run=?
                AND json_extract(original,'$.time') BETWEEN ? AND ? AND id IN (
                    SELECT id FROM articles WHERE run=v.run AND json_extract(original,'$.time')>?)
                ORDER BY replaced, rowid""", (run, stamp - max(HOURS) * 3600, stamp, stamp)):
            texts[row[0]] = list(row)
        ids = sorted({*ids, *texts})
        with self.db:
            inserted = self.db.execute("INSERT OR IGNORE INTO save_editions VALUES(?,?,?,?)",
                            (fingerprint, time.time(), stamp, json.dumps(ids)))

            if inserted.rowcount:
                if texts:
                    self.db.execute("INSERT OR REPLACE INTO saved_reports VALUES(?,?)",
                                    (fingerprint, zlib.compress(json.dumps(list(texts.values())).encode())))
                combat.save_fights(self.db, run, stamp, fingerprint)
                economy.remember(self.db, run, stamp, fingerprint)
                war.remember(self.db, run, stamp, fingerprint)
                collection.remember(self.db, run, fingerprint, stamp)

    def _recover_reports(self, run, fingerprint, stamp):
        """A report revised or deleted after this save comes back as a copy with the text it had then."""
        row = self.db.execute("""SELECT payload, article_ids, recorded FROM saved_reports JOIN save_editions USING(fingerprint)
                                 WHERE fingerprint=? AND game_time=?""", (fingerprint, stamp)).fetchone()
        if not row:
            return
        texts, copies = json.loads(zlib.decompress(row[0])), {}
        for text in texts:
            key, parent, original, model, status, rewrite = text
            now = self.db.execute("SELECT original, recorded FROM articles WHERE id=?", (key,)).fetchone()
            if parent == run or now and now[0] == original and now[1] <= row[2]:
                continue
            text[0] = copies[key] = self.db.execute("""INSERT INTO articles(run, recorded, original, model, status, rewrite)
                VALUES(?,?,?,?,?,?)""", (parent, row[2], original, model, status, rewrite)).lastrowid
        if copies:
            # The copies never change. Everyone who loads this save again shares them.
            self.db.execute("UPDATE save_editions SET article_ids=? WHERE fingerprint=?",
                            (json.dumps(sorted(copies.get(i, i) for i in json.loads(row[1]))), fingerprint))
            self.db.execute("UPDATE saved_reports SET payload=? WHERE fingerprint=?",
                            (zlib.compress(json.dumps(texts).encode()), fingerprint))

    def restore_save(self, run, fingerprint, stamp):
        """Reuse immutable history only. A live battle may have been revised since this save."""
        if run != self.run or not self.frame or stamp > self.frame["time"] + .011:
            return
        with self.db:
            fights = False
            self._recover_reports(run, fingerprint, stamp)
            if self.frame["time"] - stamp <= 120:
                fights = combat.restore_fights(self.db, run, fingerprint, stamp)
                economy.restore(self.db, run, fingerprint, stamp)
            added = self.db.execute("""
                INSERT OR IGNORE INTO inherited(article_id, run)
                SELECT a.id, ? FROM save_editions s, json_each(s.article_ids) ids
                JOIN articles a ON a.id=ids.value
                WHERE s.fingerprint=? AND s.game_time=? AND a.run!=?
                  AND json_extract(a.original,'$.time') <= s.game_time
                  AND a.recorded <= s.recorded""", (run, fingerprint, stamp, run))
            # Legacy saves have no ledger blob. Their inherited IDs identify the
            # parent runs, so link those before rebuilding, even on a late load.
            linked, repaired = False, set()
            if self.db.execute("SELECT 1 FROM save_editions WHERE fingerprint=? AND game_time=?",
                               (fingerprint, stamp)).fetchone():
                linked = collection.restore(self.db, run, fingerprint, stamp)
                war.restore(self.db, run, fingerprint, stamp)
                combat.revalue_fights(self.db, run)
                repaired = self._reconcile_invasions()
            # A companion restart can identify the save again after a local update.
            # Drop superseded links only, preserving the original save's articles.
            superseded = self.db.execute("""
                DELETE FROM inherited WHERE run=? AND article_id IN (
                    SELECT id FROM articles WHERE json_extract(original,'$.facts.topic') IN (
                        SELECT json_extract(original,'$.facts.topic') FROM articles WHERE run=?
                        AND json_extract(original,'$.tag') IN ('Losses','Battle','Shortage','Trade','War','Contest','Intel')))""",
                (run, run))
            missing = combat.unreported(self.db, run, self.loss_credits, report_names(self.frame)) if fights else ()
            for story in missing:
                self._store(run, story, time.time())
            if linked or repaired or added.rowcount or superseded.rowcount or missing:
                self._forget_copy()
                self.news_revision += 1
                self._refresh_wars()
                self._refresh_contests(run, self.frame["time"], time.time(), repaired=repaired)

    def import_news(self, run, stories):
        """Import public game reports once, retaining their actual game timestamps."""
        if not self.frame or self.run != run:
            return
        self.news_revision += 1
        now = time.time()
        game_time = self.frame["time"]
        with self.db:
            for item in stories:
                if game_time - max(HOURS) * 3600 <= item["time"] <= game_time:
                    self.db.execute("""INSERT OR IGNORE INTO articles(run, recorded, original, model, status)
                                       VALUES(?, ?, ?, '', 'source')""", (run, now, json.dumps(item)))
        if self.db.execute("SELECT count(*) FROM articles").fetchone()[0] > ARTICLE_LIMIT:
            self.prune(now)

    def _publish(self, now):
        rows = self.db.execute("SELECT * FROM events WHERE run=? AND pending=1 ORDER BY id", (self.run,))
        for article in compose(rows, report_names(self.frame)):
            if article["tag"] == "Territory":
                if "current" in article["facts"]:
                    counts = {f["id"]: f["sectors"] for f in self.frame["factions"] if f["id"] in article["channels"]}
                    sector_counts(article, counts)
                else:
                    self._territory_trend(article)
            self._store(self.run, article, now)
        self.db.execute("UPDATE events SET pending=0 WHERE run=? AND pending=1", (self.run,))

    def _territory_trend(self, article):
        # Compare with the last recorded count at least one game hour earlier.
        facts = article["facts"]
        anchor = self.db.execute("""
            SELECT game_time, after_value FROM events
            WHERE run=? AND kind='territory' AND subject=? AND game_time<=?
            ORDER BY id DESC LIMIT 1""", (self.run, article["channels"][0], facts["last"] - 3600)).fetchone()
        if not anchor:
            return
        count = json.loads(anchor["after_value"])
        minutes = int((facts["last"] - anchor["game_time"]) / 60)
        facts.update(prior_count=count, prior_time=anchor["game_time"])
        if count == facts["to"]:
            article["body"] += f" That returns the faction to its tally from {minutes} minutes ago."
        else:
            article["body"] += f" The same faction held {count} sectors {minutes} minutes earlier."

    @property
    def stock_ready(self):
        """The live point needs recent evidence too, even if an old inventory is cached."""
        return (self._stock_ready_at is not None and self._stock_latest is not None
                and self._stock_ready_at <= self.frame["time"] // 60 * 60
                and self.frame["time"] - self._stock_latest <= economy.FRESH)

    def _stock_coverage(self, run, frame, prior, inventory):
        # Assets arrive only after a sweep that began and ended in the current session.
        # A UI reload may keep the run but resets the bridge's own survey cursors.
        if not prior or not frame.get("stockReadings"):
            self._stock_ready_at = self._stock_gap = self._stock_latest = None
        if not frame.get("stockReadings"):
            return
        if frame["missedIncidents"] > (prior or {}).get("missedIncidents", 0):
            self._stock_gap = frame["time"]
            self._stock_ready_at = None
        if inventory is None or self._stock_ready_at is not None:
            return
        if self._stock_gap is not None:
            # Assets stay available after a dropped incident. Require a new complete
            # pass through the same sector loop before trusting stock again.
            if not self.db.execute("""SELECT 1 FROM collection_history WHERE run=? AND kind='fleet'
                    AND bucket>=? AND started>=? AND finished<=? LIMIT 1""",
                    (run, self._stock_gap - economy.STEP, self._stock_gap, frame["time"])).fetchone():
                return
            self._stock_gap = None
        self._stock_ready_at = frame["time"]

    def observe(self, frame, now=None, resumed=False, samples=()):
        now = time.time() if now is None else now
        if not valid(frame):
            return False
        old = self.frame
        if old and old["session"] == frame["session"] and frame["published"] <= old["published"]:
            # The publisher uses Windows wall time. A clock correction must not freeze
            # the desk until the previous timestamp comes around again.
            corrected = (old["published"] - now * 1000 > 10000 and abs(frame["published"] - now * 1000) < 10000
                         and frame["time"] >= old["time"])
            if not corrected:
                return False
            self.next_prune = now + 3600
        fresh = not old or (old["session"] != frame["session"] and not resumed) or frame["time"] < old["time"]
        run = uuid4().hex if fresh else self.run
        if fresh:
            self._forget_copy()
        cursor = dict(old, incidentSeq=0) if resumed and not fresh else old
        frame, batch = incidents.consume(frame, None if fresh else cursor)
        # Never substitute the pilot, ship or a previous playthrough's organisation.
        raw = frame.pop("playerOrganization", None)
        if isinstance(raw, str) and len(raw) <= 512:
            organization = " ".join(re.sub(r"\[\\033\](?:#[\dA-Fa-f]{8}#|X)", "", raw).split())
            if organization:
                frame["playerOrganization"] = organization
        renamed = not fresh and old.get("playerOrganization") != frame.get("playerOrganization")
        if renamed:
            self._forget_copy()
        prior = old if not fresh and old["session"] == frame["session"] else None
        collecting = collection.valid(frame.get("collection"))
        if collecting and prior and prior["time"] == frame["time"] and collection.valid(prior.get("collection")):
            if prior["collection"]["through"] == frame["collection"]["through"]:
                collecting = False
                frame["collection"] = prior["collection"]
        if not collecting and prior and "collection" not in frame and "collection" in prior:
            # A full news payload can omit optional readings. Keep the last cursor.
            frame["collection"] = prior["collection"]
        # Store the survey once per change, outside the incident log and checkpoint.
        survey = owner_updates(frame.pop("sectorOwners", None), {} if fresh else self.owners)
        # Current state belongs in its own tables. Only changes are news.
        planned = intel.read_plans(frame.pop("plans", None))
        defended = intel.read_defences(frame.pop("defences", None))
        scores = intel.read_scores(frame.pop("scores", None), {r["id"] for r in frame["factions"]})
        assets = frame.pop("assets", None)
        inventory = intel.read_assets(assets) if isinstance(assets, dict) else None
        moved = scores and (fresh or scores != self.scores)
        replanned = planned is not None and (fresh or not self.planned or planned != self.planned)
        manned = defended is not None and (fresh or defended != self.defended)
        end = self.end
        delta = [] if fresh else list(changes(old, frame))
        transfers = [e for e in batch if e["kind"] == "control"]
        detailed = frame.get("controlEvents") is True or bool(transfers)
        closing = end is not None and (fresh or frame["time"] >= end)
        minute = frame["time"] // 60
        crossed_minute = not fresh and old["time"] // 60 < minute
        due = (crossed_minute and (frame["incidentSeq"] or frame.get("watching") or resumed)
               or any(e["time"] // 60 < minute for e in batch))
        self._stock_coverage(run, frame, prior, inventory)
        if fresh or resumed or renamed or delta or closing or batch or due or survey or moved or replanned or manned or collecting:
            with self.db:
                if closing:
                    self._publish(now)
                    end = None
                for kind, key, before, after in delta:
                    # Detailed bridges report even equal-count swaps. Keep counts for the chart only.
                    public = kind == "diplomacy" or (kind == "territory" and not detailed)
                    if public and end is None:
                        end = (frame["time"] // self.window + 1) * self.window
                    self.db.execute("""INSERT INTO events(run, recorded, game_time, kind, subject,
                                      before_value, after_value, pending) VALUES(?,?,?,?,?,?,?,?)""",
                                    (run, now, frame["time"], kind, key, json.dumps(before), json.dumps(after), public))
                if transfers:
                    end = min(end or math.inf, (frame["time"] // 60 + 1) * 60)
                if collecting:
                    targets = {s for (_, s), (phase, _, _) in (planned or {}).items()
                               if phase == invasions.ATTACKING}
                    self.collector.consume(self.db, run, frame, prior, samples, targets)
                self.db.execute("INSERT OR REPLACE INTO checkpoint VALUES(1,?,?,?)",
                                (run, json.dumps(frame), end))
                if fresh:
                    self.db.execute("DELETE FROM collection_parents")
                    self.db.execute("DELETE FROM engagements")
                    self.db.execute("DELETE FROM recent_fights")
                    self.db.execute("DELETE FROM inherited")
                    self.db.execute("DELETE FROM fight_frames")
                    self.db.execute("DELETE FROM fight_restore")
                    self.db.execute("DELETE FROM stock_latest")
                    self.db.execute("DELETE FROM supply_topics")
                    self.db.execute("DELETE FROM sector_owners")
                    for table in ("war_log", "war_origin", "war_plans", "relation_scores", "defence_plans"):
                        self.db.execute(f"DELETE FROM {table}")
                    saved = self.db.execute("SELECT frame FROM checkpoint").fetchone()
                    self._store(run, briefing(json.loads(saved[0])), now)
                for sector, owner in survey.items():
                    self._note_owner(run, dict(kind="survey", sector=sector, sectorOwner=owner, time=frame["time"]))
                for event in batch:
                    self._note_owner(run, event)
                    if event["kind"] == "control":
                        self.db.execute("""INSERT INTO events(run,recorded,game_time,kind,subject,
                                           before_value,after_value,pending) VALUES(?,?,?,'control',?,?,?,1)""",
                                        (run, now, event["time"], event["code"], json.dumps(event["previous"]),
                                         json.dumps(event)))
                    else:
                        incidents.record(self.db, run, event, now)
                names = report_names(frame)
                holders = (dict(self.db.execute("SELECT sector, owner FROM sector_owners WHERE run=?", (run,)))
                           if fresh or batch or survey else self.owners)
                if manned:
                    baseline = fresh or self.defended is None and not self.db.execute(
                        "SELECT 1 FROM defence_plans WHERE run=? LIMIT 1", (run,)).fetchone()
                    intel.defences(self.db, run, defended, frame["time"], baseline)
                if replanned:
                    # The same reading also starts the clock on each phase.
                    invasions.record(self.db, run, planned, frame["time"],
                                     not fresh and frame["time"] - old["time"] <= invasions.STEP)
                    baseline = fresh or not (self.briefed or self.plans)
                    for article_id, story in intel.plans(self.db, run, planned, frame["time"], holders, names, baseline,
                                                          invasions.resumed(self.db, run, planned, frame["time"])):
                        story = invasions.debrief(self.db, run, story, frame["time"], names)
                        self._store(run, story, now, article_id)
                    self.briefed = True
                if moved:
                    relations = {r["id"]: r["relations"] for r in frame["factions"]}
                    for article_id, story in intel.drift(self.db, run, scores, relations, frame["time"], names):
                        self._store(run, story, now, article_id)
                if due:
                    for article_id, story in incidents.reports(self.db, run, frame["time"], self.loss_credits, names):
                        if self.model and story["tag"] == "Construction":
                            lines = self.collector.production(run, story["facts"], frame["time"])
                            if lines:
                                story["facts"]["production"] = lines
                        self._store(run, story, now, article_id)
                    # Stock events are drained by completed minute. Never display a live
                    # comparison based on an earlier, partially processed inventory.
                    self._stock_latest = self.db.execute(
                        "SELECT max(seen) FROM stock_latest WHERE run=?", (run,)).fetchone()[0]
                    for article_id, story in raids.reports(self.db, run, frame["time"], names):
                        self._store(run, story, now, article_id)
                    if inventory and not fresh:
                        for article_id, story in invasions.warnings(self.db, run, frame["time"], holders, inventory, names):
                            self._store(run, story, now, article_id)
                    if minute % 5 == 0:
                        stamp = int(minute * 60)
                        ready = self._stock_ready_at is not None and self._stock_ready_at <= stamp
                        known = {r["id"] for r in frame["factions"]}.union(holders.values()).difference(war.NOBODY)
                        economy.record_operators(self.db, run, stamp, ready, known)
                        self._cap_economy()
                        collection.prune(self.db, run)
                if due or closing or replanned or manned:
                    self._refresh_contests(run, frame["time"], now, names)
                if due:
                    self.db.execute("""DELETE FROM events WHERE run=? AND kind='shortage' AND game_time<?
                                       AND pending=0""", (run, frame["time"] - economy.RAW))
                    self.db.execute("DELETE FROM events WHERE run=? AND game_time<? AND pending=0",
                                    (run, frame["time"] - 7 * DAY))
            self.run, self.end = run, end
            if due and collecting and self._outlook.waiting:
                self.news_revision += 1  # The latest survey can turn a quiet attack order into news or change its numbers.
            if fresh:
                self.planned, self.plans, self.scores, self.assets, self.briefed = None, [], {}, {}, planned is not None
                self.defended = None
                self.inventory_ready = False
            if manned:
                self.defended = defended
            if replanned:
                self.planned, self.plans = planned, intel.published(self.db, run)
            self.owners = holders
            if (self.db.execute("SELECT count(*) FROM events").fetchone()[0] > EVENT_LIMIT
                    and self.db.execute("SELECT count(*) FROM events WHERE kind!='shortage'").fetchone()[0] > EVENT_LIMIT or
                    self.db.execute("SELECT count(*) FROM articles").fetchone()[0] > ARTICLE_LIMIT):
                self.prune(now, frame["time"])
        self.scores = scores or self.scores
        if inventory is not None:
            if self._outlook.moved(inventory):
                self.news_revision += 1
            self.assets = inventory
            self.inventory_ready = True
        self.frame = frame
        return True

    def war(self, hours):
        return war.footing(self.db, self.run, self.frame["time"] - hours * 3600, self.frame["time"])

    @staticmethod
    def _threads(news):
        """Rank evidence of the same engagement ahead of incidental mentions of its sector."""
        seen = {}
        for item in reversed(news):
            if item["tag"] not in THREADED:
                continue
            sectors = frontpage.places(item) - {combat.UNKNOWN, "GalNet", "Galaxy Network"}
            facts = item.get("facts", {})
            topic = facts.get("topic")
            pair = frontpage.conflict(item)
            parties = set(item.get("channels", ()))
            keys = sectors | {pair} if pair else sectors
            earlier = {e["id"]: e for s in keys for e in seen.get(s, ()) if not topic or e["topic"] != topic}
            start = facts.get("start", facts.get("first"))
            if start is None:
                start = item["time"]
            losses = set(facts.get("headlineLossIds") or ())
            linked = {link["sector"] for link in facts.get("linked") or ()}

            def relevance(e):
                local = bool(sectors & e["sectors"])
                opponents = bool(pair and pair == e["pair"])
                overlap = e["end"] >= start
                connected = (overlap and (bool(losses & e["losses"]) or local and opponents)
                             or e["location"] in linked and opponents and start - e["end"] <= 3600)
                shared = len(parties & e["parties"])
                return connected, local and opponents, local and bool(shared), opponents, shared, e["time"], e["id"]

            chosen, tags = [], set()
            for e in sorted(earlier.values(), key=relevance, reverse=True):
                if e["tag"] in tags and not relevance(e)[0]:
                    continue
                chosen.append({k: e[k] for k in ("id", "tag", "time", "title", "location", "open") if k in e})
                tags.add(e["tag"])
                if len(chosen) == 3:
                    break
            if chosen:
                item["thread"] = chosen
            entry = dict(id=item["id"], tag=item["tag"], time=item["time"], title=item["title"],
                         location=item.get("location"), topic=topic, sectors=sectors, pair=pair, losses=losses,
                         parties=parties, end=facts.get("lastContact") or item["time"])
            if item["tag"] != "Contest" and facts.get("public"):
                entry["open"] = facts["public"]["title"]  # For readers who hide intelligence.
            for key in keys:
                seen.setdefault(key, []).append(entry)
        return news

    def restore_charts(self, archive):
        """Recover verified counts from a read-only backup, without importing events or replacing articles."""
        restored = []
        with self.db:
            for key, run, recorded, original in self.db.execute("""SELECT id, run, recorded, original FROM articles
                    WHERE json_extract(original,'$.tag') IN ('Losses','Battle')
                      AND json_extract(original,'$.facts.underFireByOwner') IS NULL
                      AND id NOT IN (SELECT article_id FROM restored_charts)""").fetchall():
                if not archive.execute("SELECT 1 FROM articles WHERE id=? AND run=? AND original=?",
                                       (key, run, original)).fetchone():
                    continue
                item = json.loads(original)
                combat.recover_chart(archive, [(run, item["time"])], item)
                facts = item.get("facts", {})
                if "underFireByOwner" in facts:
                    counts = {k: facts[k] for k in ("lossesByOwner", "underFireByOwner")}
                    self.db.execute("INSERT INTO restored_charts VALUES(?,?,?)", (key, recorded, json.dumps(counts)))
                    restored.append(key)
        if restored:
            self.news_revision += 1
        return restored

    def _forget_copy(self):
        """Another save or another name changes what a report should say."""
        self._archive_copy.clear()
        self._sagas.clear()
        self._outlook = outlook.Outlook()

    def _survey(self, news, clock):
        """Use the fleet surveys: drop attack orders that lead nowhere, and tell large battles as stories."""
        def names(item):
            # As in edition(): the organisation's name at the time always wins.
            facts = item.get("facts") or {}
            return report_names(facts if "playerOrganization" in facts else self.frame)

        large = [i for i in news if saga.large(i) and not i.get("original")]
        wanted = self._outlook.wanted(news, clock)
        for item in large:
            if (item["id"], item["recorded"]) not in self._sagas:
                start, end = wanted.get(item["location"], (item["time"], item["time"]))
                wanted[item["location"]] = min(start, item["facts"]["start"] - saga.BEFORE), max(end, item["time"])
        self._field.load(self.db, self.run, wanted, clock)
        told = {}
        for item in large:
            key = item["id"], item["recorded"]
            told[key] = self._sagas[key] if key in self._sagas else saga.tell(self.db, self.run, item, self._field, names(item))
        self._sagas = told
        news = [dict(i, **told[key]) if told.get(key := (i["id"], i["recorded"])) else i for i in news]
        news = self._outlook.read(self.db, self.run, clock, news, self._field, self.assets, self.owners, names)
        for item in news:
            del item["recorded"]
            if not item.get("original") and item["status"] != "source":
                item["title"] = _headline(item["title"], item.get("facts", {}), item.get("location"))
        return news

    def edition(self, hours=DEFAULT_HOURS, limit=DESK_LIMIT):
        if not self.frame:
            return None
        if hours not in HOURS:
            raise ValueError("Unsupported news range")
        clock = self.frame["time"]
        news = []
        sources = None
        for row in self.db.execute("""
                SELECT a.*, c.counts AS chart FROM edition_articles a LEFT JOIN restored_charts c
                  ON a.id=c.article_id AND a.recorded=c.recorded WHERE a.run=?
                  AND json_extract(original, '$.time') BETWEEN ? AND ?
                ORDER BY json_extract(original, '$.time') DESC, id DESC LIMIT ?""",
                (self.run, clock - hours * 3600, clock, limit)):
            item = json.loads(row["original"])
            if item["tag"] == "Defence" and row["status"] == "source" and item["body"].startswith(
                    "X4 reported a defensive operation by "):
                continue
            if item["tag"] == "Shortage" and row["status"] != "source" and economy.minor_gap(item.get("facts", {})):
                continue
            if not row["rewrite"] and row["status"] != "source" and item.get("copyVersion") != archive_copy.VERSION:
                key = row["id"], row["recorded"]
                if key not in self._archive_copy:
                    if len(self._archive_copy) >= ARTICLE_LIMIT:
                        self._archive_copy.clear()
                    f = item.get("facts") or {}
                    # Records from before organisation telemetry may use the current
                    # save's organisation. A recorded name (even blank) always wins.
                    names = report_names(f if "playerOrganization" in f else self.frame)
                    if (item["tag"] == "Territory" and f.get("current") and f.get("previous")
                            and {"first", "last", "previousName", "currentName", "changes", "contested",
                                 "sector", "topic"}.issubset(f)):
                        event = dict(f, time=f["last"], code=f["topic"].split("/")[-1])
                        shown = transfer(dict(event, time=f["first"]), event, f["changes"], names)
                        sector_counts(shown, f.get("sectors", {}))
                        self._archive_copy[key] = dict(title=shown["title"], body=shown["body"], facts=f)
                    else:
                        self._archive_copy[key] = archive_copy.refresh(self.db, self.run, item, names, self.loss_credits)
                patch = self._archive_copy[key]
                if patch:
                    item.update(patch, facts=dict(patch["facts"]))
            item.pop("copyVersion", None)
            if row["status"] != "source":
                report_voice(item)
            # Include fighting in a faction's territory even if only visitors took fire.
            # Use ownership at reporting time, including for previously saved stories.
            if item["tag"] in ("Battle", "Losses"):
                if row["chart"]:
                    item["facts"].update(json.loads(row["chart"]))
                if "underFireByOwner" not in item.get("facts", {}):
                    if sources is None:
                        sources = list(war.sources(self.db, self.run))
                    combat.recover_chart(self.db, sources, item)
                owner = item.get("facts", {}).get("sectorOwner")
                if owner in FACTIONS and owner not in item["channels"]:
                    item["channels"].append(owner)
            item["importance"] = frontpage.importance(item["tag"], item.get("facts", {}))
            if item.get("location") == "Unknown Sector" and (item["tag"] in ("Battle", "Shortage") or
                    item.get("facts", {}).get("topic") == "loss/Unknown Sector"):
                item["importance"] = "Routine"
            item.update(id=row["id"], status=row["status"], recorded=row["recorded"])
            if row["rewrite"]:
                edit = json.loads(row["rewrite"])
                # The surveys can age out before the article does. Keep both the
                # surveyed original and its public, losses-only alternative.
                surveyed = edit.pop("_survey", None)
                if surveyed:
                    facts = item["facts"]
                    facts["public"] = saga.public_copy(item)
                    facts["timeline"] = surveyed["timeline"]
                    item["notes"] = surveyed["notes"]
                    item["original"] = dict(title=surveyed["title"], body=surveyed["body"])
                else:
                    item["original"] = dict(title=_headline(item["title"], item.get("facts", {}), item.get("location")),
                                            body=item["body"])
                item.update(edit)
                report_voice(item)
            if item["tag"] == "Losses" and item.get("facts", {}).get("outcome", {}).get("kind") == "rout":
                # Retain the original record, but retire unsupported fleet claims in saved copy.
                facts = item["facts"]
                facts["outcome"]["kind"] = "one-sided"
                for copy in (item, item.get("original")):
                    if copy and re.search(r"\bwipes? out\b", copy["title"], re.I):
                        copy["title"] = f"{facts['ships']} ships lost in {item['location']}"
            if item["tag"] in ("Losses", "Battle"):
                # Reports saved before 1.13 carry a label that never expired.
                item["title"] = combat.LABELS.sub("", item["title"])
            news.append(figures.present(item))
        news = invasions.join_campaigns(war.join_reports(self.db, self.run, contest.join(self._survey(news, clock))))
        return dict(self.frame, run=self.run, news=self._threads(news), window=self.window, nextEdition=self.end,
                    hours=hours, limit=limit, ai=bool(self.model))
