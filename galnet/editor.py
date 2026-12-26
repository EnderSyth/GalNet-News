"""Opt-in editing of stories on the default front page."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time

if __package__:
    from . import editor_evidence, editor_research
    from .editor_cli import Unavailable
else:
    import editor_evidence, editor_research
    from editor_cli import Unavailable

WORKERS = 2
REFRESH_SECONDS = 5 * 60
CACHE_VERSION = 4
LOG = logging.getLogger("frontpage")


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def has_intel(item):
    """Match the reports removed or replaced by the browser's withoutIntel()."""
    return item["tag"] in ("Intel", "Contest") or item["facts"].get("public") is not None


# Assign different leads before launching parallel calls. Neither writer has to wait
# for the other, even if one article is private and its headline cannot be shared.
FOCUS = {
    "Contest": "Lead with control of the sector and the outcome of the assaults. Leave civilian losses to trade coverage.",
    "Trade": "Lead with the impact on civilian shipping, cargo and traders. Leave military control to campaign coverage.",
    "Shipping": "Lead with civilian shipping risk and the most affected routes.",
    "War": "Cover the wider war between these factions across sectors. Leave local blow-by-blow details to battle coverage.",
    "Battle": "Explain what happened in this engagement and how it compares with earlier fighting here.",
    "Losses": "Find a local turning point or significant ship loss. Leave wider war totals to war coverage.",
    "Shortage": "Explain what changed for this ware and which stations or industries are affected.",
    "Construction": "Cover the new capacity or launches and their significance for the owner.",
}


def milestone(item):
    """Use cumulative differences from the last request, so many small changes eventually qualify."""
    f = item["facts"]
    sides = f.get("shipLosses") or f.get("sides") or {}
    ships = f.get("ships", sum(side["ships"] for side in sides.values()))
    price = f.get("destroyedCredits", f.get("credits", 0))
    decisive = {k: f.get(k) for k in ("capitals", "ongoing", "sectorOwner", "phase", "changes", "trend",
                                     "recovered", "launched", "openings", "current_status", "waves", "events")}
    if item["tag"] != "Shortage":
        decisive.update(stations=f.get("stations"), current=f.get("current"))
    if sides:
        decisive["targets"] = {k: (s.get("capitals"), s.get("stations")) for k, s in sides.items()
                               if s.get("capitals") or s.get("stations")}
    if f.get("outcome"):
        decisive["outcome"] = [f["outcome"].get(k) for k in ("kind", "winner", "loser")]
    # A running ownership span gets a new endpoint for each loss.
    if f.get("tenure"):
        decisive["tenure"] = [v[:2] for v in f["tenure"]]
    if f.get("assaults"):
        decisive["assaults"] = [(a["attacker"], a["start"], a["outcome"]) for a in f["assaults"]]
    return fingerprint(decisive), ships, price


def significant(before, after):
    return (before[0] != after[0] or abs(after[1] - before[1]) >= max(3, min(10, before[1] * .2))
            or abs(after[2] - before[2]) >= max(1_000_000, before[2] * .2))


@dataclass
class Attempt:
    revision: str
    point: tuple
    game_time: float
    deferred: str | None = None

    def due(self, now):
        return now < self.game_time or now - self.game_time >= REFRESH_SECONDS


@dataclass
class Job:
    item: dict
    revision: str
    started: float
    cancelled: threading.Event = field(default_factory=threading.Event)
    research: list = field(default_factory=list)


@dataclass
class Diagnostic:
    request: dict
    draft: object
    failure: dict

    @classmethod
    def capture(cls, request, draft, stage, exc):
        # Retain the failing check, never the traceback, locals or a machine path.
        trace = exc.__traceback__
        while trace.tb_next:
            trace = trace.tb_next
        check = trace.tb_frame.f_globals.get("__name__", "unknown") + "." + trace.tb_frame.f_code.co_name
        failure = dict(stage=stage, check=check, line=trace.tb_lineno, error=type(exc).__name__,
                       reason=str(exc), details=getattr(exc, "details", {}))
        return cls(request, draft, failure)


class Editor:
    def __init__(self, path, *, selector, generate, label, identity, cache_suffix=".editor.sqlite3",
                 diagnostics=None, dry_run=False):
        self.select_page = selector
        self.generate = generate
        self.label = label
        self.identity = identity
        self.diagnostics = diagnostics
        self.path = Path(path).resolve()
        self.dry_run = dry_run
        if dry_run:
            self.label = "Front-page preview · No model calls"
        self.run = self.organization = None
        self.front, self.keys = [], {}
        self.visible = (None, {})
        self.jobs, self.attempted, self.accepted = {}, {}, {}
        self.stats = Counter()
        self.pause_until = 0
        self.workers = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="GalNet-editor")
        self.cache = None
        if not dry_run:
            LOG.info("Front-page editor validation in observation mode, live read-only MCP research enabled")
            try:
                self.cache = sqlite3.connect(self.path.with_suffix(cache_suffix), timeout=.05)
                self.cache.execute("CREATE TABLE IF NOT EXISTS edits(key TEXT PRIMARY KEY, copy TEXT, saved REAL)")
            except sqlite3.Error:
                if self.cache:
                    self.cache.close()
                self.cache = None
                LOG.warning("Editor cache unavailable. Keeping procedural text and skipping model requests.")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for job in self.jobs.values():
            job.cancelled.set()
        self.workers.shutdown(wait=True, cancel_futures=True)
        if self.cache:
            self.cache.close()
        LOG.info("Front-page editor totals %s", dict(self.stats))

    def _work(self, job, run, organization, other_topics, previous):
        # Release the initial read before launching the editor. MCP opens a fresh read for each lookup.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            if db.execute("SELECT run FROM checkpoint").fetchone()[0] != run:
                return None, None
            facts = editor_evidence.record(db, run, job.item, organization)
        if self.dry_run or job.cancelled.is_set():
            return None, None
        research = editor_research.Research(self.path, run, job.item, job.cancelled)
        job.research = research.trace
        request = dict(record=facts, other_topics=other_topics, research_context=research.context())
        if job.item["tag"] in FOCUS:
            request["focus"] = FOCUS[job.item["tag"]]
        if previous:
            request["previous_coverage"] = {k: previous[k] for k in ("title", "body")}
        try:
            answer = self.generate(request, job.cancelled, research)
        except json.JSONDecodeError as exc:
            return None, Diagnostic.capture(request, exc.doc, "parse", exc)
        if research.changed_run:
            job.cancelled.set()
        if job.cancelled.is_set():
            return None, None
        try:
            edit = editor_evidence.article_text(answer)
        except ValueError as exc:
            return None, Diagnostic.capture(request, answer, "structure", exc)
        if research.sensitive:
            edit["requiresIntel"] = True
        # An editorial warning or a bug in the observer cannot change the copy.
        try:
            editor_evidence.validate(answer, job.item, facts)
        except Exception as exc:
            return edit, Diagnostic.capture(request, answer, "validation", exc)
        return edit, None

    def _remember(self, key, edit):
        with self.cache:
            self.cache.execute("INSERT OR REPLACE INTO edits VALUES(?,?,?)", (key, json.dumps(edit), time.time()))
            self.cache.execute("DELETE FROM edits WHERE key IN (SELECT key FROM edits ORDER BY saved DESC LIMIT -1 OFFSET 512)")

    def _finish(self, keys):
        for future, job in list(self.jobs.items()):
            i = job.item["id"]
            if keys.get(i) != job.revision:
                job.cancelled.set()
                if i not in keys:
                    self.attempted.pop(i, None)
            if not future.done():
                continue
            del self.jobs[future]
            result = "discarded"
            observed = False
            elapsed = time.monotonic() - job.started
            if not job.cancelled.is_set():
                try:
                    edit, diagnostic = future.result()
                    if edit is not None:
                        self._remember(job.revision, edit)
                        self.accepted[i] = (job.revision, edit, has_intel(job.item) or edit.get("requiresIntel", False))
                        result = "accepted"
                        if diagnostic:
                            observed = True
                            self.stats["observed"] += 1
                    elif diagnostic:
                        result = "rejected"
                    elif self.dry_run:
                        result = "preview"
                    if diagnostic and self.diagnostics:
                        try:
                            self.diagnostics(job, diagnostic, elapsed, published=edit is not None)
                        except Exception as exc:
                            # A locked or full disk must not affect the other story or retry a request.
                            self.stats["diagnostic_errors"] += 1
                            LOG.warning("Could not save diagnostic for story=%s (%s)", i, type(exc).__name__)
                except (Unavailable, OSError) as exc:
                    self.pause_until = time.monotonic() + 60
                    self.attempted.pop(i, None)
                    result = "unavailable"
                    LOG.warning("Editor unavailable (%s), pausing for 60 seconds", type(exc).__name__)
                except Exception as exc:
                    # Malformed evidence must not interrupt the game companion.
                    LOG.warning("Editor failed (%s)", type(exc).__name__)
                    result = "failed"
            self.stats[result] += 1
            LOG.info("Editor %s story=%s elapsed=%.2fs%s lookups=%d lookup_errors=%d", result, i, elapsed,
                     " observed=1" if observed else "", len(job.research), sum(q["failed"] for q in job.research))

    def _select(self, frame, pool):
        front, _ = self.select_page(frame, pool)
        eligible = [i for i in front if i.get("status") == "original" and i.get("facts")
                    and not i.get("sourceKey") and i["tag"] not in ("Briefing", "Dispatch")]
        if self.organization == frame.get("playerOrganization") and len(eligible) == len(self.front) and all(
                a is b for a, b in zip(eligible, self.front)):
            return
        self.front = eligible
        self.organization = frame.get("playerOrganization")
        if len(self.attempted) > 512:
            retained = {s["id"] for s in pool}
            self.attempted = {i: a for i, a in self.attempted.items() if i in retained}
            self.accepted = {i: a for i, a in self.accepted.items() if i in retained}
        self.keys = {i["id"]: fingerprint([CACHE_VERSION, frame["run"],
                      *self.identity, i["tag"], i.get("location"), i["time"],
                      i["facts"], i["title"], i["body"], i["channels"], frame.get("playerOrganization")]) for i in self.front}
        LOG.info("Default front page selected=%d eligible=%d procedural=%d", len(front), len(self.front), len(pool)-len(self.front))

    def update(self, frame, pool):
        """Called by the publication loop. No queue beyond the current lead and five runners-up."""
        try:
            self._update(frame, pool)
        except Exception as exc:
            self.visible = (None, {})
            if time.monotonic() >= self.pause_until:
                LOG.warning("Keeping procedural stories (%s)", type(exc).__name__)
                self.pause_until = time.monotonic() + 60

    def _other_topics(self, item):
        private = has_intel(item)
        topics = []
        for other in self.front:
            if other["id"] == item["id"] or (not private and has_intel(other)):
                continue
            key, edit, sensitive = self.accepted.get(other["id"], (None, None, False))
            current = key == self.keys[other["id"]] and (private or not sensitive)
            headline = edit["title"] if current else other["title"]
            topics.append(dict(category=other["tag"], location=other.get("location"),
                               factions=other["channels"], headline=headline[:180],
                               focus=FOCUS.get(other["tag"], other["tag"])))
        return topics

    def _update(self, frame, pool):
        if not self.dry_run and self.cache is None:
            return
        if self.run != frame["run"]:
            for job in self.jobs.values():
                job.cancelled.set()
            self.run = frame["run"]
            self.front, self.keys = [], {}
            self.attempted.clear()
            self.accepted.clear()
        self._select(frame, pool)
        self._finish(self.keys)
        ready = {}
        busy = {job.item["id"] for job in self.jobs.values()}
        for item in self.front:
            i = item["id"]
            key = self.keys[i]
            old_key, previous, previous_intel = self.accepted.get(i, (None, None, False))
            if old_key == key:
                ready[i] = (item, previous)
                continue
            if i in busy or time.monotonic() < self.pause_until:
                continue
            seen = self.attempted.get(i)
            now = frame["time"]
            if seen and (seen.revision == key or (seen.deferred == key and not seen.due(now))):
                continue
            if not self.dry_run:
                found = self.cache.execute("SELECT copy FROM edits WHERE key=?", (key,)).fetchone()
                if found:
                    try:
                        cached = json.loads(found[0])
                        sensitive = isinstance(cached, dict) and cached.pop("requiresIntel", False) is True
                        edit = editor_evidence.article_text(cached)
                        if sensitive:
                            edit["requiresIntel"] = True
                    except (ValueError, TypeError):
                        self.attempted[i] = Attempt(key, milestone(item), now)
                        LOG.warning("Unreadable cached story=%s, keeping procedural text", i)
                        continue
                    self.accepted[i] = (key, edit, has_intel(item) or sensitive)
                    ready[i] = (item, edit)
                    self.attempted[i] = Attempt(key, milestone(item), now)
                    self.stats["cached"] += 1
                    continue
            if frame["stale"] or len(self.jobs) >= WORKERS:
                continue
            point = milestone(item)
            # A rolling war can lose old casualties as new ones arrive, leaving
            # the totals almost unchanged. Revisit even a single pending change
            # after five game minutes, without restarting the timer on each poll.
            if seen and not seen.due(now) and not significant(seen.point, point):
                self.stats["minor"] += 1
                seen.deferred = key
                continue
            self.attempted[i] = Attempt(key, point, now)
            # Another report's intelligence must never bleed into an ordinary article.
            private = has_intel(item)
            if previous_intel and not private:
                previous = None
            topics = self._other_topics(item)
            job = Job(item, key, time.monotonic())
            future = self.workers.submit(self._work, job, self.run, frame.get("playerOrganization"), topics, previous)
            self.jobs[future] = job
            self.stats["scheduled"] += 1
            LOG.info("Editor scheduled story=%s tag=%s active=%d", i, item["tag"], len(self.jobs))
        # Request threads only see a complete, immutable set of results. Never mutate the edition.
        self.visible = (self.run, ready)

    def display(self, run, items):
        active, edits = self.visible
        if active != run:
            return items
        shown = []
        for item in items:
            source, copy = edits.get(item["id"], (None, None))
            if source is item:
                original = dict(title=item["title"], body=item["body"])
                item = dict(item, original=original, editor=self.label, status="rewritten", **copy)
                if item.pop("requiresIntel", False) and not has_intel(item):
                    # Reuse the browser's existing public copy path when research adds intel.
                    item["facts"] = dict(item["facts"], public=dict(original, timeline=item["facts"].get("timeline")))
            shown.append(item)
        return shown
