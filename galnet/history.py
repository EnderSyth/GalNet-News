"""Recognise the save behind a session and notice new ones. Read only public X4 bulletins from them."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import gzip
import hashlib
import logging
import math
from pathlib import Path
import re
import time
from xml.etree import ElementTree as ET
import zlib

if __package__:
    from . import industry, threats
    from .newsroom import FACTIONS, DESK_LIMIT
else:
    import industry, threats
    from newsroom import FACTIONS, DESK_LIMIT

LOAD = re.compile(rb"\[Init\s*\]\s+([\d.]+) Loading saved game '([A-Za-z0-9_-]+)', second pass")
READ_ERRORS = OSError, EOFError, ET.ParseError, ValueError, zlib.error
SECTION = 16 << 20  # A logbook above this is skipped. The save itself still counts.
OFFLINE = 0x400000  # Windows would first have to download this file from the cloud.
TRIES = 3
NAMES = {key: name for key, (_, name) in FACTIONS.items()}
ALIASES = {"argon": "Argon", "boron": "Boron", "split": "Zyarth", "terran": "Terran",
           "paranid": "Paranid", "teladi": "Teladi"}


def clean(value):
    value = value.replace(r"[\012]", "\n")
    return re.sub(r"\[\\033\](?:#[\dA-Fa-f]{8}#|X)", "", value).strip()


def public_report(section, entry):
    """The log also holds private and routine events. Accept only named public sources."""
    if section == "log":
        if entry.get("category") != "news":
            return None
        source = "X4 news"
    elif section == "messages" and entry.get("source") == "Galaxy Network":
        source = "Galaxy Network"
    else:
        return None
    try:
        stamp = float(entry.get("time", ""))
    except ValueError:
        return None
    if not math.isfinite(stamp) or stamp < 0:
        return None
    body = clean(entry.get("text", ""))[:8000]
    title = clean(entry.get("title", "")).removeprefix("GalNet - ")[:180]
    if not body:
        return None
    channels = [key for key, name in NAMES.items() if name in title + " " + body or
                (key in ALIASES and re.search(r"\b" + ALIASES[key] + r"\b", title + " " + body))]
    location, tag = source, "Dispatch"
    if section == "log" and title.rstrip(": ") in ("", "News update"):
        title = body.splitlines()[0][:160]
        if re.fullmatch(r".+? mounting defence in .+", body):
            return None  # Only a notification, with no action or outcome to report.
        body = body[len(title):].strip() or "Reported by the X4 news service."
    if not title:
        return None
    return dict(time=stamp, source=source, sourceKey=f"{section}/{stamp}/{title}", tag=tag,
                channels=channels, location=location, title=title, body=body)


@dataclass(frozen=True)
class SavedNews:
    campaign: str
    stamp: float
    fingerprint: str
    stories: list
    standings: dict | None = None  # The player's relation with each faction.
    factories: dict | None = None


def _open(path):
    return (gzip.open if path.suffix == ".gz" else open)(path, "rb")


def _header(buf):
    """The campaign and the game time of a save, from its first lines."""
    game = re.search(rb'<game\s[^>]+/>', buf)
    if not game:
        return None
    header = ET.fromstring(game[0])
    guid, stamp = header.get("guid"), float(header.get("time", "-1"))
    return (guid, stamp) if guid and math.isfinite(stamp) and stamp >= 0 else None


def read_save(path, saved_at=None, campaign=None, time_range=None):
    # Stream over the universe data in chunks. Never construct a DOM of the entire save.
    before = path.stat()
    with _open(path) as stream:
        buf = stream.read(65536)
        header = _header(buf)
        if not header:
            return None
        guid, game_time = header
        if ((saved_at is not None and abs(game_time - saved_at) > .011)
                or (campaign is not None and guid != campaign)
                or (time_range and not time_range[0] <= game_time <= time_range[1])):
            return None
        reports = {}
        # Bootstrap the loaded game only. Once playing, the live survey
        # supersedes it. Autosaves do not need another factory scan.
        factories = industry.Factories() if time_range is None else None
        if factories:
            factories.feed(buf)
        while True:
            # Either section can be omitted when empty.
            marker = re.search(rb"<(log|messages)>", buf)
            if not marker:
                chunk = stream.read(256 * 1024)
                if not chunk:
                    break
                if factories:
                    factories.feed(chunk)
                buf = buf[-12:] + chunk
                continue
            section = marker[1].decode("ascii")
            end = f"</{section}>".encode()
            buf, oversized = buf[marker.start():], False
            while end not in buf:
                chunk = stream.read(256 * 1024)
                if not chunk:
                    raise ValueError("Incomplete X4 bulletin section")
                if len(buf) > SECTION:
                    buf, oversized = buf[-len(end):], True
                buf += chunk
            last = buf.index(end) + len(end)
            # The news is a bonus. A section that cannot be used must not cost the player this save's history.
            try:
                entries = [] if oversized else ET.fromstring(buf[:last]).iterfind("entry")
            except ET.ParseError as error:
                logging.debug("Skipped the %s of %s: %s", section, path.name, error)
                entries = []
            for entry in entries:
                report = public_report(section, entry)
                if report and report["time"] <= game_time:
                    reports[report["sourceKey"]] = report
            buf = buf[last:]
            if section == "messages":
                break
    try:
        standings = threats.read_standings(path)
    except (ET.ParseError, ValueError):
        standings = None
    # A slot name and campaign GUID can both be reused on diverging playthroughs.
    with path.open("rb") as raw:
        fingerprint = hashlib.file_digest(raw, "sha256").hexdigest()
    after = path.stat()
    if (before.st_mtime_ns, before.st_size, before.st_ino) != (after.st_mtime_ns, after.st_size, after.st_ino):
        return None
    return SavedNews(guid, game_time, fingerprint,
                     sorted(reports.values(), key=lambda story: story["time"])[-DESK_LIMIT:], standings,
                     factories and factories.owners or None)


def profile_path():
    """The X4 profile that GalNet News used last, including redirected Windows Documents folders."""
    import ctypes
    folder = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, folder):
        return None
    return latest_profile(Path(folder.value) / "Egosoft/X4")


def latest_profile(root):
    def used(folder):
        log = folder / "galnet_bridge.log"
        return (log if log.exists() else folder).stat().st_mtime
    folders = list(root.glob("*/x4native/galnet_bridge"))
    # X4 can store a profile directly under X4, without an account subdirectory.
    direct = root / "x4native/galnet_bridge"
    if direct.is_dir():
        folders.append(direct)
    return max(folders, key=used).parents[1] if folders else None


def log_timestamp(line):
    # X4Native formats std::chrono::system_clock in UTC without a zone suffix.
    stamp = datetime.fromisoformat(line[1:line.index("]")])
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def ui_reload(profile, old, frame):
    """Confirm an X4Native UI restart without treating a real save load as continuous."""
    try:
        pid, tick = map(int, old["session"].split("-"))
        new_pid, new_tick = map(int, frame["session"].split("-"))
        if (pid != new_pid or tick >= new_tick or not 0 <= frame["time"] - old["time"] <= 120
                or not 0 < frame["published"] - old["published"] <= 30000):
            return False
        profile = profile or profile_path()
        if not profile:
            return False
        def tail(path):
            with path.open("rb") as log:
                log.seek(max(0, log.seek(0, 2) - 16384))
                return log.read().decode("utf-8", errors="replace").splitlines()
        root = profile / "x4native"
        bridge = tail(root / "galnet_bridge/galnet_bridge.log")
        launch = next(line for line in reversed(bridge) if "publisher started for session" in line)
        if not launch.endswith("publisher started for session " + frame["session"]):
            return False
        native = tail(root / "x4native.log")
        ready = next(line for line in reversed(native) if "Save data ready (" in line)
        return (ready.endswith("Save data ready (/reloadui)") and
                abs((log_timestamp(ready) - log_timestamp(launch)).total_seconds()) < 5)
    except (OSError, ValueError, StopIteration):
        return False


class DebugLog:
    """Find the last save load in X4's debug log. It can grow for hours, so read each part once."""

    def __init__(self):
        self.key = None

    def last_load(self, path, session):
        # X4 starts a new log each time it runs, and with it a new session.
        if self.key != (path, session):
            self.key, self.read, self.match = (path, session), 0, None
        with path.open("rb") as stream:
            if stream.seek(0, 2) < self.read:
                self.read, self.match = 0, None
            stream.seek(self.read)
            for line in stream:
                if line.endswith(b"\n"):  # X4 may still be writing the last line.
                    self.read += len(line)
                if b"Loading saved game" in line:
                    self.match = LOAD.search(line)
        return self.match


def session_start(profile, session):
    """When the bridge began this session, or None if its log is about another one."""
    bridge = profile / "x4native/galnet_bridge/galnet_bridge.log"
    if not bridge.exists():
        return None
    launches = [line for line in bridge.read_text(encoding="utf-8", errors="replace").splitlines()
                if "publisher started for session" in line]
    if not launches or not launches[-1].endswith("publisher started for session " + session):
        return None
    # Later debug summaries and setting changes also update the log's modification time.
    launch = launches[-1]
    return log_timestamp(launch).timestamp() if launch.startswith("[") else bridge.stat().st_mtime


def loading_end(profile, started):
    """When the session's loading screen ended, and whether it was a new game. Without X4Native's note, assume a save."""
    path = profile / "x4native/x4native.log"
    try:
        for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
            if "Save data ready (" in line:
                ready = log_timestamp(line).timestamp()
                if ready >= started - 5:
                    return max(ready, started), line.endswith("(new game)")
                break
    except (OSError, ValueError):
        pass
    return started, False


def loaded_save(profile, session, log=None):
    """The save that X4's debug log names. It takes a launch option to have that log."""
    started = session_start(profile, session)
    debug = profile / "debuglog.txt"
    if started is None or not debug.exists() or debug.stat().st_mtime < started - 5:
        return None
    match = (log or DebugLog()).last_load(debug, session)
    if not match:
        return None
    stamp = float(match[1])
    for ext in (".xml.gz", ".xml"):
        path = profile / "save" / (match[2].decode("ascii") + ext)
        if path.is_file():
            return path, stamp, started
    return None


def saves(profile):
    """Every save with its modification time, oldest first."""
    found = []
    for path in (profile / "save").glob("*.xml*"):
        if path.name.endswith((".xml.gz", ".xml")):
            try:
                info = path.stat()
                if not getattr(info, "st_file_attributes", 0) & OFFLINE:
                    found.append((info.st_mtime, path))
            except OSError:
                pass  # X4 just replaced it.
    return sorted(found)


def find_save(profile, session, clock, first=None, log=None):
    """The save this session started from. Without X4's debug log, look for the one saved just before the first frame.
    first holds the game time and the real time of that frame."""
    started = session_start(profile, session)
    if started is None:
        return None
    ready, new = loading_end(profile, started)
    if new:
        return None  # A debug log can still name the previous game.
    latest = first[0] if first else clock
    waited = max(first[1] - ready, 0) if first else 0
    named = loaded_save(profile, session, log)
    # Debug logging may have been disabled since the file was last written.
    # Allow for the simulation running during startup, even under time acceleration.
    if named and named[1] <= latest + .011 and (not first or named[1] >= latest - 6 * waited - 10):
        path, stamp, _ = named
        info = path.stat()
        if info.st_mtime <= started and not getattr(info, "st_file_attributes", 0) & OFFLINE:
            if saved := read_save(path, saved_at=stamp):
                return saved
        earliest = latest = stamp  # That slot has been overwritten. A copy will do.
    elif first:
        if waited > 120:
            return None  # GalNet joined too late to tell which save this was.
        earliest = latest - waited - 10
    else:
        return None
    found = []
    for modified, path in saves(profile):
        try:
            if modified > started:
                continue
            with _open(path) as stream:
                header = _header(stream.read(65536))
        except READ_ERRORS:
            continue
        if header and earliest - .011 <= header[1] <= latest + .011:
            found.append((header[1], modified, path, header[0]))
    if not found:
        return None
    # A manual save can follow an autosave by seconds. Prefer the game time closest
    # to the first frame. A paused quicksave plus a slot save is also common, but
    # matching game times alone cannot distinguish different campaigns or old branches.
    stamp, modified, path, campaign = max(found)
    close = [row for row in found if stamp - row[0] <= 2]
    if any(row[3] != campaign or abs(row[1] - modified) > 600 for row in close):
        return None
    stamp, _, path, campaign = max(close, key=lambda row: (row[1], row[0]))
    return read_save(path, saved_at=stamp, campaign=campaign)


class SaveHistory:
    """Check for a matching load or a newly written save, off the HTTP and game threads."""

    def __init__(self, profile):
        self.profile = profile
        self.log = DebugLog()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self._begin(None)

    def _begin(self, run):
        self.run = run
        self.job = self.campaign = self.since = self.first = None
        self.next_check = self.tries = 0
        self.unread = {}

    def _read(self, session, campaign, since, clock, first=None, ended=None):
        """The loaded save first, then each new one. since is None until the session's start is settled."""
        if not since:
            profile = self.profile or profile_path()
            started = session_start(profile, session) if profile else None
            if started is None:
                return None, None
            self.tries += 1
            try:
                saved = find_save(profile, session, clock, first, self.log)
            except READ_ERRORS as error:
                logging.warning("Could not read the loaded save: %s", error)
                saved = None
            if saved:
                return (profile, started, saved.stamp), saved
            # A new game has no save behind it. Its own saves count all the same.
            return ((profile, started, first[0] if first else clock) if self.tries >= TRIES else None), None
        profile, modified, origin = since
        for updated, path in saves(profile):
            if updated <= modified or self.unread.get((path, updated), 0) >= TRIES:
                continue
            if ended is None and time.time() - updated < 3:
                break
            times = origin - .011, clock + .011
            if ended is not None:
                # A file finished after the last frame must be from about that moment, not from play GalNet never saw.
                times = origin - .011 if updated <= ended + 2 else max(origin - .011, clock - 60), clock + 60
            try:
                saved = read_save(path, campaign=campaign, time_range=times)
            except READ_ERRORS as error:
                tries = self.unread[path, updated] = self.unread.get((path, updated), 0) + 1
                if ended is None and tries < TRIES:
                    break  # X4 may still be writing it.
                logging.warning("Skipped the save %s, which cannot be read: %s", path.name, error)
                self.unread[path, updated] = TRIES
                continue
            if saved:
                return (profile, updated, origin), saved
        return since, None

    def _take(self, desk, result):
        opening = self.since is None
        self.since, saved = result
        if not saved:
            return False
        if opening:
            desk.restore_save(self.run, saved.fingerprint, saved.stamp)
        else:
            desk.remember_save(self.run, saved.fingerprint, saved.stamp)
        threats.remember(desk.db, self.run, saved.stamp, saved.standings)
        if opening:
            desk.factories = (dict(run=self.run, time=saved.stamp, owners=saved.factories, source="save")
                              if saved.factories else None)
        self.campaign = saved.campaign
        if saved.stories:
            desk.import_news(self.run, saved.stories)
        return True

    def poll(self, desk):
        if self.job:
            if not self.job.done():
                return
            task, self.job = self.job, None
            if self.run == desk.run:
                try:
                    self._take(desk, task.result())
                except READ_ERRORS as error:
                    logging.warning("Save history unavailable: %s", error)
        if self.run != desk.run:
            self._begin(desk.run)
            self.first = desk.first_frame()
        if time.monotonic() >= self.next_check:
            self.next_check = time.monotonic() + 5
            self.job = self.pool.submit(self._read, desk.frame["session"], self.campaign,
                                        self.since, desk.frame["time"], self.first)

    def finish(self, desk):
        """X4 closed or another save is loading, so every file is complete. Take in a save from the last seconds,
        while the state it needs is still there."""
        if not self.run or self.run != desk.run:
            return
        try:
            if self.job:
                task, self.job = self.job, None
                self._take(desk, task.result(timeout=10))
            while self.since and self._take(desk, self._read(
                    desk.frame["session"], self.campaign, self.since, desk.frame["time"],
                    ended=desk.frame["published"] / 1000)):
                pass
        except (*READ_ERRORS, TimeoutError) as error:
            logging.warning("Save history unavailable: %s", error)

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
