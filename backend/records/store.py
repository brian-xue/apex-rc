"""Laps on disk: a database for searching, one immutable file per recording.

The file is written first and complete, then history and personal best change together. If anything fails, the old best stays.
"""

from __future__ import annotations

import datetime
import json
import secrets
import sqlite3
import threading

import numpy as np

from ..paths import asset, data_dir, write_atomically
from ..race.recording import pack


def separate_paces(db: sqlite3.Connection):
    """Auto Speed laps of every pace shared one class. Each goes to the class of its own pace, and the fastest of each becomes its best. Nothing else changes."""
    old, new = set(), set()
    for r in db.execute("SELECT id, record_class, meta FROM laps WHERE assist = 'speed'").fetchall():
        pace = (json.loads(r["meta"]).get("assist") or {}).get("pace")
        if pace is None:
            continue
        from ..race.event import at_pace  # only old Auto Speed records need the simulation stack

        old.add(r["record_class"])
        new.add(to := at_pace(r["record_class"], pace))
        db.execute("UPDATE laps SET record_class = ? WHERE id = ?", (to, r["id"]))
    db.executemany("DELETE FROM bests WHERE record_class = ?", [(c,) for c in old])
    for c in sorted(new):
        choose_best(db, c)


def choose_best(db: sqlite3.Connection, record_class: str):
    """The fastest lap that counts; of equals, the first."""
    db.execute("INSERT OR IGNORE INTO bests SELECT record_class, id FROM laps WHERE record_class = ? AND valid = 1 AND mode != 'practice' ORDER BY lap_time, id LIMIT 1", (record_class,))


SCHEMA = (  # one step per version of the database: SQL, or a function
    """CREATE TABLE laps (
         id INTEGER PRIMARY KEY, attempt TEXT NOT NULL UNIQUE, driven_at TEXT NOT NULL, mode TEXT NOT NULL, track TEXT NOT NULL, direction TEXT NOT NULL,
         grip REAL NOT NULL, handling TEXT NOT NULL, record_class TEXT NOT NULL, outcome TEXT NOT NULL, valid INTEGER NOT NULL, reason TEXT,
         lap_time REAL, replay TEXT, meta TEXT NOT NULL);
       CREATE TABLE bests (record_class TEXT PRIMARY KEY, lap INTEGER NOT NULL REFERENCES laps(id));
       CREATE INDEX laps_by_class ON laps(record_class, valid, lap_time)""",
    "ALTER TABLE laps ADD COLUMN assist TEXT NOT NULL DEFAULT 'off'",  # the kind of driving help; every lap before it was driven without
    separate_paces,
)
KEEP_FAILED = 30  # recordings of laps that did not count: only the newest stay, their history entries all do


def described(attempt: str, meta: dict) -> dict:
    """What is kept of a lap that has just ended. Its recording gets the name ``id``."""
    return {**meta, "kind": "human", "id": secrets.token_hex(8), "attempt": attempt, "event_key": meta["event"]["key"], "label": "You"}


def write_recording(table: np.ndarray, about: dict):
    write_atomically(asset("replays", about["id"]), pack(table, about))


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(data_dir() / "records.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        for k, step in enumerate(SCHEMA[version:], version + 1):
            with self.db:  # all of a step or nothing
                self.db.execute("BEGIN IMMEDIATE")
                if self.db.execute("PRAGMA user_version").fetchone()[0] >= k:
                    continue  # another process was faster
                if callable(step):
                    step(self.db)
                else:
                    for sql in step.split(";"):
                        self.db.execute(sql)
                self.db.execute(f"PRAGMA user_version = {k}")
        for f in data_dir().glob("*/.tmp-*"):
            f.unlink(missing_ok=True)  # a save that was cut off

    def close(self):
        self.db.close()

    # ------------------------------------------------------------------ writing
    def add(self, attempt: str, meta: dict, table: np.ndarray) -> dict:
        """Recording and entry, one after the other. The service does the same, but has the recording written by another process."""
        about = described(attempt, meta)
        write_recording(table, about)
        return self.enter(about)

    def enter(self, about: dict) -> dict:
        """The lap whose recording has been written. -> {saved, replay, best, previous, record}. ``best``: it is the new personal best of its class, ``record``."""
        meta, attempt, replay = about, about["attempt"], about["id"]
        time = meta["lap_time"] if meta["valid"] else None
        counts = time is not None and meta["ranked"] and meta["complete"]
        with self.lock, self.db:
            old = self._best(meta["record_class"])
            e = meta["event"]
            row = self.db.execute(
                "INSERT INTO laps (attempt, driven_at, mode, track, direction, grip, handling, record_class, outcome, valid, reason, lap_time, replay, meta, assist)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (attempt, datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"), meta["mode"], e["track"], e["direction"], e["grip"],
                 meta["handling"], meta["record_class"], meta["outcome"], int(counts), meta["reason"], time if counts else meta["lap_time"], replay,
                 json.dumps(about), (meta.get("assist") or {}).get("mode", "off")))
            best = counts and meta["mode"] != "practice" and (old is None or time < old["lap_time"])
            if best:
                self.db.execute("INSERT INTO bests VALUES (?, ?) ON CONFLICT(record_class) DO UPDATE SET lap = excluded.lap", (meta["record_class"], row.lastrowid))
            record = self._best(meta["record_class"]) if best else None
            stale = [r["replay"] for r in self.db.execute(
                "SELECT replay FROM laps WHERE valid = 0 AND replay IS NOT NULL ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP_FAILED,))]
            self.db.executemany("UPDATE laps SET replay = NULL WHERE replay = ?", [(r,) for r in stale])
        for r in stale:
            asset("replays", r).unlink(missing_ok=True)
        return dict(saved=True, replay=replay, best=best, previous=old and old["lap_time"], record=record)

    def remove(self, replay: str) -> bool:
        """Forget a lap. If it was the best of its class, the next best takes its place."""
        with self.lock, self.db:
            r = self.db.execute("SELECT id, record_class FROM laps WHERE replay = ?", (replay,)).fetchone()
            if r is None:
                return False
            self.db.execute("DELETE FROM bests WHERE lap = ?", (r["id"],))
            self.db.execute("DELETE FROM laps WHERE id = ?", (r["id"],))
            choose_best(self.db, r["record_class"])
        asset("replays", replay).unlink(missing_ok=True)
        return True

    # ------------------------------------------------------------------ reading
    def _best(self, record_class: str) -> dict | None:
        r = self.db.execute("SELECT laps.* FROM bests JOIN laps ON laps.id = bests.lap WHERE bests.record_class = ?", (record_class,)).fetchone()
        return None if r is None else dict(lap_time=r["lap_time"], replay=r["replay"], splits=json.loads(r["meta"])["splits"], driven_at=r["driven_at"])

    def best(self, record_class: str) -> dict | None:
        """The authority on personal bests, however many laps have been driven since."""
        with self.lock:
            return self._best(record_class)

    def any_best(self, track: str, direction: str, grip: float, handling: str, mode: str) -> bool:
        """Is there a best with these settings, from any version of the game and at any pace? Only then is it worth working out the record class."""
        with self.lock:
            return self.db.execute("SELECT 1 FROM bests JOIN laps ON laps.id = bests.lap WHERE track = ? AND direction = ? AND grip = ? AND handling = ? AND assist = ? LIMIT 1",
                                   (track, direction, grip, handling, mode)).fetchone() is not None

    def history(self, limit: int) -> list[dict]:
        """The newest laps."""
        return self._laps("LEFT JOIN", limit)

    def bests(self) -> list[dict]:
        """Every personal best, the newest first."""
        return self._laps("JOIN", -1)

    def _laps(self, join: str, limit: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute(f"SELECT laps.*, bests.lap IS NOT NULL AS best FROM laps {join} bests ON bests.lap = laps.id ORDER BY laps.id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            m = json.loads(r["meta"])
            ghost, help_ = m.get("ghost_meta") or {}, m.get("assist")
            out.append(dict({k: r[k] for k in ("attempt", "driven_at", "mode", "track", "direction", "grip", "handling", "record_class", "outcome", "reason", "lap_time", "replay")},
                            valid=bool(r["valid"]), best=bool(r["best"]), laps=len(m["laps"]), splits=m["splits"], course=m.get("course"), ghost=m.get("ghost"), ghost_label=ghost.get("label"),
                            ghost_time=ghost.get("lap_time") if ghost.get("valid") else None,
                            assist=dict(mode=help_["mode"], pace=help_["pace"]) if help_ else None))
        return out
