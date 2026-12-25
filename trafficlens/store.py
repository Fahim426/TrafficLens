"""Results in one local SQLite file: anonymous minute totals, gaps and app uptime.

A survey has one run for each time the counter was started. Every run writes only
its own rows, with absolute totals, so saving twice or restarting cannot double
count. No pictures, track IDs, camera addresses or passwords are stored. For paired
devices it keeps a name, the Tailscale account and a fingerprint of the secret.
"""

import json
import os
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .clock import stamp
from .scene import ROAD_NAMES

KINDS = ("survey", "test", "file")

# Each entry upgrades the file by one version. Never change an old entry, only add new ones.
MIGRATIONS = [
    [
        """CREATE TABLE surveys (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('survey', 'test', 'file')),
            created REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 0)""",  # 1 = should be counting now
        "CREATE UNIQUE INDEX one_active_survey ON surveys (active) WHERE active = 1",
        # Times are UTC seconds. For video files, minutes and gaps are positions in the video.
        """CREATE TABLE runs (
            id INTEGER PRIMARY KEY, survey_id INTEGER NOT NULL REFERENCES surveys (id),
            started REAL NOT NULL, last_frame REAL NOT NULL, last_seen REAL NOT NULL,
            ended TEXT)""",  # stopped, closed or failed. Empty while running or after a crash
        "CREATE INDEX runs_of_survey ON runs (survey_id)",
        """CREATE TABLE lines (
            run_id INTEGER NOT NULL REFERENCES runs (id), kind TEXT NOT NULL, place INTEGER NOT NULL,
            direction INTEGER NOT NULL, line TEXT NOT NULL, name TEXT NOT NULL,
            PRIMARY KEY (run_id, kind, place, direction)) WITHOUT ROWID""",
        """CREATE TABLE minutes (
            run_id INTEGER NOT NULL REFERENCES runs (id), minute INTEGER NOT NULL,
            seconds REAL NOT NULL, frames INTEGER NOT NULL,
            PRIMARY KEY (run_id, minute)) WITHOUT ROWID""",
        """CREATE TABLE counts (
            run_id INTEGER NOT NULL REFERENCES runs (id), minute INTEGER NOT NULL, kind TEXT NOT NULL,
            place INTEGER NOT NULL, direction INTEGER NOT NULL, class TEXT NOT NULL,
            repeat INTEGER NOT NULL, n INTEGER NOT NULL,
            PRIMARY KEY (run_id, minute, kind, place, direction, class, repeat)) WITHOUT ROWID""",
        """CREATE TABLE gaps (
            run_id INTEGER NOT NULL REFERENCES runs (id), start REAL NOT NULL, end REAL NOT NULL,
            PRIMARY KEY (run_id, start)) WITHOUT ROWID""",
        "CREATE TABLE status (id INTEGER PRIMARY KEY CHECK (id = 1), updated REAL NOT NULL, data TEXT NOT NULL)",
    ],
    [  # version 2: devices that may open the dashboard through Tailscale
        """CREATE TABLE devices (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, login TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('viewer', 'operator')),
            preview INTEGER NOT NULL DEFAULT 0,
            token_hash TEXT NOT NULL UNIQUE,
            created REAL NOT NULL, last_seen REAL NOT NULL)""",
    ],
    [  # version 3: restarts and other things that happened while nobody was looking
        """CREATE TABLE events (
            id INTEGER PRIMARY KEY, time REAL NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
            survey_id INTEGER REFERENCES surveys (id))""",
    ],
    [  # version 4: the survey report. Marked days, facts about the site, and hand counts of clips
        "CREATE TABLE days (day TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('special', 'normal')), note TEXT NOT NULL)",
        "CREATE TABLE sites (survey_id INTEGER PRIMARY KEY REFERENCES surveys (id), data TEXT NOT NULL)",
        """CREATE TABLE checks (
            id INTEGER PRIMARY KEY, survey_id INTEGER NOT NULL REFERENCES surveys (id), clip TEXT NOT NULL,
            started REAL NOT NULL, ended REAL NOT NULL, condition TEXT, app TEXT NOT NULL, hand TEXT)""",
    ],
]


class NoSurvey(KeyError):
    """There is no survey with this number."""


class Store:
    """Opens the file for each task, so any thread or program can use it safely."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._migrate()
        except sqlite3.DatabaseError as error:
            raise ValueError(f"The results file {self.path} cannot be opened ({error}). "
                             "Nothing was changed. Restore a copy from the backups folder if it is damaged.")

    @contextmanager
    def open(self, write=False):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA synchronous = NORMAL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.execute("COMMIT")
        finally:
            db.close()  # an unfinished change is undone

    def _migrate(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA journal_mode = WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
        finally:
            db.close()
        if version > len(MIGRATIONS):
            raise ValueError(f"{self.path} was made by a newer TrafficLens. Update the app first.")
        if 0 < version < len(MIGRATIONS):
            self.backup(self.path.parent.parent / "backups")
        while version < len(MIGRATIONS):
            with self.open(write=True) as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]  # another program may be first
                if version < len(MIGRATIONS):
                    for statement in MIGRATIONS[version]:
                        db.execute(statement)
                    version += 1
                    db.execute(f"PRAGMA user_version = {version}")

    def backup(self, folder: Path) -> Path:
        """Make a complete, checked copy. Safe while counting."""
        folder.mkdir(parents=True, exist_ok=True)
        name = stamp(time.time(), "trafficlens_%Y-%m-%d_%H%M%S")
        path, number = folder / f"{name}.db", 1
        while path.exists():
            number += 1
            path = folder / f"{name}_{number}.db"
        part = path.with_suffix(".part")
        source, copy = sqlite3.connect(self.path, timeout=10), sqlite3.connect(part)
        try:
            source.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")  # keep the copy in a single file
            good = copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            copy.close()
            source.close()
        if not good:
            part.unlink()
            raise ValueError("The backup did not pass its check, so it was not kept.")
        return part.replace(path)

    # Surveys

    def add_survey(self, name: str, kind: str, active=False) -> int:
        with self.open(write=True) as db:
            if active and db.execute("SELECT 1 FROM surveys WHERE active = 1").fetchone():
                raise ValueError("Another survey is running. Stop it first.")
            return db.execute("INSERT INTO surveys (name, kind, created, active) VALUES (?, ?, ?, ?)",
                              (name, kind, time.time(), int(active))).lastrowid

    def set_active(self, survey_id: int, active: bool):
        with self.open(write=True) as db:
            if active and db.execute("SELECT 1 FROM surveys WHERE active = 1 AND id <> ?", (survey_id,)).fetchone():
                raise ValueError("Another survey is running. Stop it first.")
            db.execute("UPDATE surveys SET active = ? WHERE id = ?", (int(active), survey_id))

    def survey(self, survey_id: int) -> dict:
        """Raises NoSurvey."""
        with self.open() as db:
            row = db.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
        if row is None:
            raise NoSurvey(survey_id)
        return dict(row)

    def active_survey(self) -> dict | None:
        with self.open() as db:
            row = db.execute("SELECT * FROM surveys WHERE active = 1").fetchone()
        return dict(row) if row else None

    def surveys(self) -> list[dict]:
        with self.open() as db:
            return [dict(r) for r in db.execute("SELECT * FROM surveys ORDER BY active DESC, created DESC, id DESC")]

    # Reading results

    def runs(self, survey_id: int) -> list[dict]:
        with self.open() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM runs WHERE survey_id = ? ORDER BY started, id", (survey_id,))]

    def gaps(self, survey_id: int) -> list[dict]:
        with self.open() as db:
            return [dict(r) for r in db.execute(
                "SELECT g.* FROM gaps g JOIN runs r ON r.id = g.run_id WHERE r.survey_id = ? ORDER BY g.start",
                (survey_id,))]

    def lines(self, survey_id: int) -> list[tuple[str, str, list[str]]]:
        """(kind, line name, direction names) for every line used in this survey."""
        with self.open() as db:
            rows = db.execute(
                "SELECT DISTINCT l.kind, l.place, l.line, l.direction, l.name FROM lines l "
                "JOIN runs r ON r.id = l.run_id WHERE r.survey_id = ? "
                "ORDER BY l.kind DESC, l.place, l.run_id, l.direction", (survey_id,)).fetchall()
        found = {}
        for r in rows:
            names = found.setdefault((r["kind"], r["line"]), [])
            if r["name"] not in names:
                names.append(r["name"])
        return [(kind, line, names) for (kind, line), names in found.items()]

    def grouped(self, survey_id: int, size=1, offset=0, first=-1e12, last=1e12):
        """Counts and coverage added up in groups of `size` minutes, for first <= minute < last.

        Returns ({(group, kind, line, direction, class, repeat): n}, {group: (seconds, frames)}, slow minutes).
        """
        which = (survey_id, first, last)
        with self.open() as db:
            counts = {tuple(r)[:6]: r["n"] for r in db.execute(
                f"SELECT (c.minute + {int(offset)}) / {int(size)} AS g, c.kind, l.line, l.name, c.class, "
                "c.repeat, SUM(c.n) AS n FROM counts c JOIN runs r ON r.id = c.run_id "
                "JOIN lines l ON l.run_id = c.run_id AND l.kind = c.kind AND l.place = c.place "
                "AND l.direction = c.direction "
                "WHERE r.survey_id = ? AND c.minute >= ? AND c.minute < ? GROUP BY 1, 2, 3, 4, 5, 6", which)}
            covered = {r["g"]: (r["seconds"], r["frames"]) for r in db.execute(
                f"SELECT (m.minute + {int(offset)}) / {int(size)} AS g, SUM(m.seconds) AS seconds, "
                "SUM(m.frames) AS frames FROM minutes m JOIN runs r ON r.id = m.run_id "
                "WHERE r.survey_id = ? AND m.minute >= ? AND m.minute < ? GROUP BY 1", which)}
            slow = db.execute(
                "SELECT COUNT(*) FROM minutes m JOIN runs r ON r.id = m.run_id WHERE r.survey_id = ? "
                "AND m.minute >= ? AND m.minute < ? AND m.seconds >= 5 AND m.frames < 15 * m.seconds", which).fetchone()[0]
        return counts, covered, slow

    # Paired devices

    def add_device(self, name: str, login: str, role: str, preview: bool, token_hash: str) -> int:
        with self.open(write=True) as db:
            return db.execute("INSERT INTO devices (name, login, role, preview, token_hash, created, last_seen) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (name, login, role, int(preview), token_hash, time.time(), time.time())).lastrowid

    def device(self, token_hash: str) -> dict | None:
        with self.open() as db:
            row = db.execute("SELECT * FROM devices WHERE token_hash = ?", (token_hash,)).fetchone()
        return dict(row) if row else None

    def devices(self) -> list[dict]:
        with self.open() as db:
            return [dict(r) for r in db.execute(
                "SELECT id, name, login, role, preview, created, last_seen FROM devices ORDER BY id")]

    def see_device(self, device_id: int):
        with self.open(write=True) as db:
            db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (time.time(), device_id))

    def set_preview(self, device_id: int, allowed: bool):
        with self.open(write=True) as db:
            db.execute("UPDATE devices SET preview = ? WHERE id = ?", (int(allowed), device_id))

    def remove_device(self, device_id: int):
        with self.open(write=True) as db:
            db.execute("DELETE FROM devices WHERE id = ?", (device_id,))

    # What happened. Gaps in the counting are worked out from the runs, never from these

    def add_event(self, kind: str, text: str, survey_id: int | None = None):
        with self.open(write=True) as db:
            db.execute("INSERT INTO events (time, kind, text, survey_id) VALUES (?, ?, ?, ?)",
                       (time.time(), kind, text, survey_id))

    def events(self, most=50) -> list[dict]:
        """The newest first."""
        with self.open() as db:
            return [dict(r) for r in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (most,))]

    # The survey report

    def day_marks(self) -> dict[str, tuple[str, str]]:
        with self.open() as db:
            return {r["day"]: (r["kind"], r["note"]) for r in db.execute("SELECT * FROM days")}

    def mark_day(self, day: str, kind: str | None, note=""):
        """special, normal, or None to follow the official list again."""
        with self.open(write=True) as db:
            db.execute("DELETE FROM days WHERE day = ?", (day,))
            if kind:
                db.execute("INSERT INTO days VALUES (?, ?, ?)", (day, kind, note))

    def site(self, survey_id: int) -> dict:
        with self.open() as db:
            row = db.execute("SELECT data FROM sites WHERE survey_id = ?", (survey_id,)).fetchone()
        return json.loads(row["data"]) if row else {}

    def set_site(self, survey_id: int, data: dict):
        with self.open(write=True) as db:
            db.execute("INSERT INTO sites VALUES (?, ?) ON CONFLICT (survey_id) DO UPDATE SET data = excluded.data",
                       (survey_id, json.dumps(data)))

    def add_check(self, survey_id: int, clip: str, started: float, ended: float, app: dict) -> int:
        """A finished check clip, with what the app counted in exactly that time."""
        with self.open(write=True) as db:
            return db.execute("INSERT INTO checks (survey_id, clip, started, ended, app) VALUES (?, ?, ?, ?, ?)",
                              (survey_id, clip, started, ended, json.dumps(app))).lastrowid

    def checks(self, survey_id: int) -> list[dict]:
        with self.open() as db:
            rows = db.execute("SELECT * FROM checks WHERE survey_id = ? ORDER BY started", (survey_id,)).fetchall()
        return [_check(r) for r in rows]

    def check(self, check_id: int) -> dict:
        with self.open() as db:
            row = db.execute("SELECT * FROM checks WHERE id = ?", (check_id,)).fetchone()
        if row is None:
            raise ValueError("There is no such check clip.")
        return _check(row)

    def save_hand_count(self, check_id: int, condition: str, hand: dict | None):
        with self.open(write=True) as db:
            db.execute("UPDATE checks SET condition = ?, hand = ? WHERE id = ?",
                       (condition, hand and json.dumps(hand), check_id))

    # What the counter is doing now

    def set_status(self, data: dict):
        with self.open(write=True) as db:
            _write_status(db, data)

    def status(self) -> tuple[dict, float]:
        """The latest report from the counter, and how many seconds old it is."""
        with self.open() as db:
            row = db.execute("SELECT updated, data FROM status").fetchone()
        return (json.loads(row["data"]), time.time() - row["updated"]) if row else ({}, float("inf"))


def _check(row) -> dict:
    return {**dict(row), "app": json.loads(row["app"]), "hand": row["hand"] and json.loads(row["hand"])}


def restore(backup: Path, path: Path, folder: Path) -> Path | None:
    """Put a backup in place of the current results. Returns the copy made of the current ones, if any.

    Phones must be paired again, so that one removed after the backup does not get back in.
    """
    if not backup.is_file():
        raise ValueError(f"Backup not found: {backup}")
    try:
        source = sqlite3.connect(f"{backup.resolve().as_uri()}?mode=ro", uri=True)
        try:
            version = source.execute("PRAGMA user_version").fetchone()[0]
            good = source.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and version > 0
        finally:
            source.close()
    except sqlite3.DatabaseError:
        good = False
    if not good:
        raise ValueError(f"{backup.name} is not a good TrafficLens backup. Nothing was changed.")
    if version > len(MIGRATIONS):
        raise ValueError(f"{backup.name} was made by a newer TrafficLens. Update the app first. Nothing was changed.")
    kept = None
    if path.exists():
        try:
            kept = Store(path).backup(folder)
        except (ValueError, sqlite3.Error):  # damaged, so keep the file itself
            kept = path.with_name(stamp(time.time(), "damaged_%Y-%m-%d_%H%M%S.db"))
            shutil.copy2(path, kept)
            wal = path.with_name(path.name + "-wal")
            if wal.exists():
                shutil.copy2(wal, kept.with_name(kept.name + "-wal"))
    part = path.with_suffix(".restoring")
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup, part)
    for old in (path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
        old.unlink(missing_ok=True)  # they belong to the results being replaced, which are copied above
    part.replace(path)
    with Store(path).open(write=True) as db:
        db.execute("DELETE FROM devices")
        db.execute("UPDATE surveys SET active = 0")  # nothing starts counting by itself
    return kept


def _write_status(db, data):
    db.execute("INSERT INTO status VALUES (1, ?, ?) ON CONFLICT (id) DO UPDATE SET updated = excluded.updated, "
               "data = excluded.data", (time.time(), json.dumps(data)))


class RunWriter:
    """Saves one run. Give it a survey, or a name and kind to make one at the first save."""

    def __init__(self, store: Store, scene, started: float, survey_id: int | None = None, name="", kind="test"):
        self.store, self.scene, self.started = store, scene, started
        self.survey_id, self.name, self.kind = survey_id, name, kind
        self.run_id = None
        self.warned = False
        if survey_id is not None:
            self._begin()

    def _begin(self):
        if self.survey_id is None:
            self.survey_id = self.store.add_survey(self.name, self.kind)
        with self.store.open(write=True) as db:
            run = db.execute("INSERT INTO runs (survey_id, started, last_frame, last_seen) VALUES (?, ?, ?, ?)",
                             (self.survey_id, self.started, self.started, self.started)).lastrowid
            lines = [("vehicle", i, ROAD_NAMES[i], r) for i, r in enumerate(self.scene.road_lines)]
            lines += [("pedestrian", i, w.name, w.line) for i, w in enumerate(self.scene.walk_lines)]
            db.executemany("INSERT INTO lines VALUES (?, ?, ?, ?, ?, ?)", [
                (run, kind, place, direction, name, way)
                for kind, place, name, line in lines for direction, way in enumerate(line.directions)])
        self.run_id = run

    def save(self, changes, last_frame: float, now: float, status: dict | None = None, ended: str | None = None) -> bool:
        """Write what changed. Returns False if it must be tried again."""
        counts, minutes, gaps = changes
        try:
            if self.run_id is None:
                self._begin()
            with self.store.open(write=True) as db:
                db.executemany(
                    "INSERT INTO counts VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET n = excluded.n",
                    [(self.run_id, *key, n) for key, n in counts.items()])
                db.executemany(
                    "INSERT INTO minutes VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET seconds = excluded.seconds, "
                    "frames = excluded.frames", [(self.run_id, m, *v) for m, v in minutes.items()])
                db.executemany("INSERT INTO gaps VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET end = excluded.end",
                               [(self.run_id, *gap) for gap in gaps])
                if ended == "stopped":
                    db.execute("UPDATE surveys SET active = 0 WHERE id = ?", (self.survey_id,))
                elif ended == "closed" and not db.execute(
                        "SELECT active FROM surveys WHERE id = ?", (self.survey_id,)).fetchone()[0]:
                    ended = "stopped"  # stopped from the dashboard
                db.execute("UPDATE runs SET last_frame = ?, last_seen = ?, ended = ? WHERE id = ?",
                           (last_frame, now, ended, self.run_id))
                if status is not None:
                    _write_status(db, status)
            return True
        except sqlite3.Error as error:
            if not self.warned:
                self.warned = True
                print(f"WARNING: results could not be saved to {self.store.path} ({error}). Trying again.")
            return False


class CountingLock:
    """Lets only one program do a job at a time, such as counting the camera, so nothing is counted twice.

    Windows releases it by itself if the program crashes.
    """

    def __init__(self, path: Path, message="TrafficLens is already counting the camera. Stop that first."):
        import msvcrt

        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = os.open(path, os.O_RDWR | os.O_CREAT)
        try:
            msvcrt.locking(self.file, msvcrt.LK_NBLCK, 1)
        except OSError:
            os.close(self.file)
            raise ValueError(message) from None

    def release(self):
        os.close(self.file)
