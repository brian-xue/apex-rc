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

from ..paths import asset, data_dir

SCHEMA = (
    """CREATE TABLE laps (
         id INTEGER PRIMARY KEY, attempt TEXT NOT NULL UNIQUE, driven_at TEXT NOT NULL, mode TEXT NOT NULL, track TEXT NOT NULL, direction TEXT NOT NULL,
         grip REAL NOT NULL, handling TEXT NOT NULL, record_class TEXT NOT NULL, outcome TEXT NOT NULL, valid INTEGER NOT NULL, reason TEXT,
         lap_time REAL, replay TEXT, meta TEXT NOT NULL);
       CREATE TABLE bests (record_class TEXT PRIMARY KEY, lap INTEGER NOT NULL REFERENCES laps(id));
       CREATE INDEX laps_by_class ON laps(record_class, valid, lap_time)""",
    "ALTER TABLE laps ADD COLUMN assist TEXT NOT NULL DEFAULT 'off'",  # the kind of driving help; every lap before it was driven without
)
KEEP_FAILED = 30  # recordings of laps that did not count: only the newest stay, their history entries all do


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(data_dir() / "records.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        for k, script in enumerate(SCHEMA[version:], version + 1):
            self.db.executescript(f"BEGIN; {script}; PRAGMA user_version = {k}; COMMIT;")
        for f in data_dir().glob("*/.tmp-*"):
            f.unlink(missing_ok=True)  # a save that was cut off

    def close(self):
        self.db.close()

    # ------------------------------------------------------------------ writing
    def add(self, attempt: str, meta: dict, table: np.ndarray) -> dict:
        """-> {saved, replay, best, previous}. ``best``: this lap is the new personal best of its class."""
        from ..paths import write_atomically
        from ..race.recording import pack

        replay = secrets.token_hex(8)
        time = meta["lap_time"] if meta["valid"] else None
        counts = time is not None and meta["ranked"] and meta["complete"]
        about = {**meta, "kind": "human", "id": replay, "attempt": attempt, "event_key": meta["event"]["key"], "label": "You"}
        write_atomically(asset("replays", replay), pack(table, about))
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
            stale = [r["replay"] for r in self.db.execute(
                "SELECT replay FROM laps WHERE valid = 0 AND replay IS NOT NULL ORDER BY id DESC LIMIT -1 OFFSET ?", (KEEP_FAILED,))]
            self.db.executemany("UPDATE laps SET replay = NULL WHERE replay = ?", [(r,) for r in stale])
        for r in stale:
            asset("replays", r).unlink(missing_ok=True)
        return dict(saved=True, replay=replay, best=best, previous=old and old["lap_time"])

    def remove(self, replay: str) -> bool:
        """Forget a lap. If it was the best of its class, the next best takes its place."""
        with self.lock, self.db:
            r = self.db.execute("SELECT id, record_class FROM laps WHERE replay = ?", (replay,)).fetchone()
            if r is None:
                return False
            self.db.execute("DELETE FROM bests WHERE lap = ?", (r["id"],))
            self.db.execute("DELETE FROM laps WHERE id = ?", (r["id"],))
            n = self.db.execute("SELECT id FROM laps WHERE record_class = ? AND valid = 1 AND mode != 'practice' ORDER BY lap_time LIMIT 1", (r["record_class"],)).fetchone()
            if n:
                self.db.execute("INSERT OR IGNORE INTO bests VALUES (?, ?)", (r["record_class"], n["id"]))
        asset("replays", replay).unlink(missing_ok=True)
        return True

    # ------------------------------------------------------------------ reading
    def _best(self, record_class: str) -> dict | None:
        r = self.db.execute("SELECT laps.* FROM bests JOIN laps ON laps.id = bests.lap WHERE bests.record_class = ?", (record_class,)).fetchone()
        return None if r is None else dict(lap_time=r["lap_time"], replay=r["replay"], splits=json.loads(r["meta"])["splits"], driven_at=r["driven_at"])

    def best(self, record_class: str) -> dict | None:
        with self.lock:
            return self._best(record_class)

    def best_of(self, order: dict) -> dict | None:
        """The newest record class with these settings: an older one was driven with other physics or another course."""
        with self.lock:
            r = self.db.execute("SELECT laps.record_class FROM bests JOIN laps ON laps.id = bests.lap WHERE track = ? AND direction = ? AND grip = ? AND handling = ?"
                                " AND assist = ? ORDER BY laps.id DESC LIMIT 1",
                                (order["track"], order["direction"], order["grip"], order["handling"], (order.get("assist") or {}).get("mode", "off"))).fetchone()
            return self._best(r["record_class"]) if r else None

    def history(self, limit: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT laps.*, bests.lap IS NOT NULL AS best FROM laps LEFT JOIN bests ON bests.lap = laps.id ORDER BY laps.id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            m = json.loads(r["meta"])
            ghost, help_ = m.get("ghost_meta") or {}, m.get("assist")
            out.append(dict({k: r[k] for k in ("attempt", "driven_at", "mode", "track", "direction", "grip", "handling", "record_class", "outcome", "reason", "lap_time", "replay")},
                            valid=bool(r["valid"]), best=bool(r["best"]), laps=len(m["laps"]), splits=m["splits"], course=m.get("course"), ghost=m.get("ghost"), ghost_label=ghost.get("label"),
                            ghost_time=ghost.get("lap_time") if ghost.get("valid") else None,
                            assist=dict(mode=help_["mode"], pace=help_["pace"]) if help_ else None))
        return out
