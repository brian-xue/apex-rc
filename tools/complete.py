"""Is a measurement complete, and are the laps right? What tools/measure_sessions.py asks before it compares anything with a limit: numbers of a race in which somebody was
missing, or of which a part was not written down, look better than they are.

Every function gives the problems it has found, in words. None: it is all there."""

from __future__ import annotations

import contextlib
import math
import pathlib
import sqlite3
import time
from collections.abc import Iterable

import numpy as np

from backend.race.recording import unpack
from backend.records.store import KEEP_FAILED

MINUTES, GHOSTS_PERCENT = 10, 50  # what an acceptance asks for, at least
STATES_PER_S, DRIVING_PERCENT, SILENCE_S = 95, 80, 2.0  # 100 come from a race that nothing disturbs. Between two laps there are three seconds of countdown


# ---------------------------------------------------------------- who took part, and what was written down
def took_part(who: str, z: dict, since: float, until: float, log: dict | None) -> list[str]:
    """``z``: what a person has felt, ``log``: the ticks that their simulation has written down. Both must be there all the time."""
    out, c = [], np.array(z["came"]).reshape(-1, 3)
    if z.get("closed"):
        out.append(f"{who}: the connection was ended: {z['closed']}")
    if z.get("silent"):
        out.append(f"{who}: nothing was heard for ten seconds, and nothing more was waited for")
    out += [f"{who}: a lap was not saved: {p['error']}" for p in z["laps"] if not p["saved"]]
    c = c[(c[:, 0] >= since) & (c[:, 0] <= until)]
    if len(c) < 2:
        return [*out, f"{who}: no states"]
    seconds, t = until - since, np.r_[since, c[:, 0], until]
    if len(c) < STATES_PER_S * seconds:
        out.append(f"{who}: {len(c)} states in {seconds:.0f} s, but {STATES_PER_S} per second are the least")
    if (silence := float(np.diff(t).max())) > SILENCE_S:
        out.append(f"{who}: no state for {silence:.1f} s")
    if (driving := 100 * float((c[:, 2] >= 0).mean())) < DRIVING_PERCENT:
        out.append(f"{who}: drove during {driving:.1f} % of the time, but {DRIVING_PERCENT} % are the least")
    if any((np.diff(c[c[:, 1] == r][:, 2]) <= 0).any() for r in np.unique(c[:, 1])):
        out.append(f"{who}: states came twice, or in the wrong order")
    if log is None:
        return [*out, f"{who}: the simulation has left no times of its ticks"]
    ticks = {name: {(int(x[0]), int(x[1])) for r in log["races"] for x in r[name]} for name in ("late", "work")}
    for name, there in ticks.items():  # how late it is, is written down before a tick, and its work after it. The state has the number of the next tick
        if missing := {(int(n), int(k) - (name == "late")) for _, n, k in c if k > 0} - there:
            out.append(f"{who}: the simulation has not written down {len(missing)} ticks of which states came ({name})")
    first = log["races"][0]["late"][0][0] if log["races"] and log["races"][0]["late"] else None
    if first is None or not {(int(first), k) for k in range(10)} <= ticks["late"]:
        out.append(f"{who}: the first ten ticks after the first GO are not all there")
    return out


def helped(before: dict, after: dict, places: Iterable[int], helpers: Iterable[str] = ("builder", "packer")) -> list[str]:
    """The processes of the game, by their numbers. One that has another number now has ended in between."""
    out = [f"simulation {k + 1} has ended and was started again" for k in places if before["places"][k] != after["places"][k]]
    return out + [f"the {name} has ended and was started again" for name in helpers if before[name] != after[name] or not after[name]]


def lap(about: dict) -> str | None:
    """Why this recording is not a whole lap that counts. None: it is one."""
    time_ = about.get("lap_time")
    if about.get("outcome") != "finished":
        return f"it did not finish: {about.get('outcome')}"
    if about.get("valid") is not True:
        return f"it does not count: {about.get('reason')}"
    if about.get("complete") is not True:
        return "its recording is not complete"
    if isinstance(time_, bool) or not isinstance(time_, int | float) or not math.isfinite(time_) or time_ <= 0:
        return f"it has no lap time: {time_}"
    return None


def ghosts(made: list, failed: list, new: list[pathlib.Path], since: float, until: float) -> list[str]:
    """``made``: from when to when each was made. ``new``: their files."""
    out = [f"a ghost could not be made: {why}" for why in failed[:3]]
    seconds, at = 0.0, since
    for s, e in sorted(made):
        s, e = max(s, at), min(e, until)
        seconds, at = seconds + max(0.0, e - s), max(at, e)
    if (percent := 100 * seconds / (until - since)) < GHOSTS_PERCENT:
        out.append(f"ghosts were made during {percent:.1f} % of the time, but {GHOSTS_PERCENT} % are the least")
    if len(new) != len(made):
        out.append(f"{len(made)} ghosts were made, but {len(new)} are on the disk")
    for f in new:
        try:
            if why := lap(unpack(f.read_bytes())[1]):
                out.append(f"ghost {f.name}: {why}")
        except ValueError as e:
            out.append(f"ghost {f.name}: {e}")
    return out


def measured(samples: list[list[int]], processes: int, seconds: float, every_s: float) -> list[str]:
    """The memory. [MB] of every process, again and again."""
    if len(samples) < 0.8 * (seconds // every_s) or not samples:
        return [f"the memory was looked at only {len(samples)} times"]
    return [] if min(len([x for x in s if x > 0]) for s in samples) >= processes else [f"the memory of all {processes} processes was not measured each time. It can be only on Linux"]


# ---------------------------------------------------------------- the laps
def rows(database: pathlib.Path) -> list[sqlite3.Row]:
    with contextlib.closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        if (z := db.execute("PRAGMA integrity_check").fetchone()[0]) != "ok" or db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError(f"the database is damaged: {z}")
        return db.execute("SELECT id, attempt, valid, outcome, lap_time, replay FROM laps ORDER BY id").fetchall()


def kept(where: str, laps: list[sqlite3.Row], files: Iterable[str], told: Iterable[tuple[str, bool | None]] = ()) -> list[str]:
    """What is there of every lap, in the game or in one backup. All stay in the history. A lap that counts keeps its recording for good. Of those that do not, only the newest
    30 keep theirs, and the older ones have really gone. ``told``: (attempt, does it count) of the laps that the players were told are saved. None: nobody has said whether."""
    out, files = [], set(files)
    attempts, replays = [z["attempt"] for z in laps], [z["replay"] for z in laps if z["replay"]]
    for what, all_ in (("attempt", attempts), ("recording", replays)):
        if len(set(all_)) != len(all_):
            out.append(f"{where}: an {what} is there twice" if what == "attempt" else f"{where}: two laps have the same recording")
    there = {z["attempt"]: bool(z["valid"]) for z in laps}
    if missing := [a for a, _ in told if a not in there]:
        out.append(f"{where}: {len(missing)} laps that were saved are not in the history, for example {missing[0]}")
    if other := [a for a, valid in told if valid is not None and there.get(a, valid) != valid]:
        out.append(f"{where}: {len(other)} laps count that should not, or the other way round, for example {other[0]}")
    good, failed = [z for z in laps if z["valid"]], [z for z in laps if not z["valid"]]
    if lost := [z["attempt"] for z in good if not z["replay"]]:
        out.append(f"{where}: {len(lost)} laps that count have no recording, for example {lost[0]}")
    newest, older = failed[-KEEP_FAILED:], failed[:-KEEP_FAILED]
    if lost := [z["attempt"] for z in newest if not z["replay"]]:
        out.append(f"{where}: {len(lost)} of the newest {KEEP_FAILED} laps that do not count have no recording, for example {lost[0]}")
    if still := [z["attempt"] for z in older if z["replay"]]:
        out.append(f"{where}: {len(still)} older laps that do not count still have one, for example {still[0]}")
    if gone := set(replays) - files:
        out.append(f"{where}: {len(gone)} recordings are missing, for example {sorted(gone)[0]}")
    if extra := files - set(replays):
        out.append(f"{where}: {len(extra)} recordings belong to no lap, for example {sorted(extra)[0]}")
    return out


def intact(owners: dict[str, tuple[str, str]], contents: dict[str, bytes]) -> list[str]:
    """Every recording can be read, and is the one of its lap. ``owners``: recording -> (attempt, outcome)"""
    out = []
    for replay, (attempt, outcome) in owners.items():
        if replay not in contents:
            continue  # kept() has said so
        try:
            table, about = unpack(contents[replay])
        except (ValueError, KeyError) as e:
            out.append(f"recording {replay} of lap {attempt}: {e}")
            continue
        if (about.get("attempt"), about.get("id"), about.get("outcome")) != (attempt, replay, outcome) or not len(table):
            out.append(f"recording {replay} is not the one of lap {attempt}")
    return out


class Laps:
    """The laps of a measurement, in the game and in every backup of it. ``tell`` it of each lap when a player hears that it is saved."""

    def __init__(self, home: pathlib.Path):
        self.home, self.told, self.contents, self.owners, self.problems, self.backups = home, [], {}, {}, [], []  # backups: (when it was asked for, its laps, its recordings)

    def tell(self, attempt: str, valid: bool | None, at: float):
        self.told.append((at, attempt, valid))

    def look(self, name: str, laps: list[sqlite3.Row], files: dict[str, bytes]):
        for replay, data in files.items():
            if self.contents.setdefault(replay, data) != data:
                self.problems.append(f"{name}: recording {replay} has changed")
        for z in laps:
            if z["replay"] and self.owners.setdefault(z["replay"], (z["attempt"], z["outcome"])) != (z["attempt"], z["outcome"]):
                self.problems.append(f"{name}: recording {z['replay']} belongs to another lap than before")

    def backup(self, database: pathlib.Path, files: dict[str, bytes], asked_at: float):
        """Every lap that a player had been told of by then must be in it. That is looked at in the end, when all have said what they were told."""
        laps = rows(database)
        self.look(f"backup {len(self.backups) + 1}", laps, files)
        self.backups.append((asked_at, laps, set(files)))

    def now(self) -> tuple[list[sqlite3.Row], dict[str, bytes]]:
        """The game itself, as soon as nothing changes any more: the last lap may just be being saved."""
        there, end = None, time.monotonic() + 20
        while time.monotonic() < end:
            before, there = there, (rows(self.home / "records.sqlite"), {f.name.removesuffix(".json.gz"): f.stat().st_size for f in (self.home / "replays").glob("*")})  # with those that were never finished
            if before and before[1] == there[1] and list(map(tuple, before[0])) == list(map(tuple, there[0])):
                return there[0], {r: (self.home / "replays" / (r + ".json.gz") if "." not in r else self.home / "replays" / r).read_bytes() for r in there[1]}
            time.sleep(0.5)
        raise ValueError("the laps still change, 20 s after the last race")

    def finish(self, exact: bool = True) -> dict:
        """And now the game itself. -> what there is, in numbers. ``exact``: there may be no lap that no player was told of."""
        laps, files = self.now()
        self.look("the game", laps, files)
        self.problems += kept("the game", laps, files, [(a, v) for _, a, v in self.told])
        attempts, before, sizes = [z["attempt"] for z in laps], [], [len(z) for _, z, _ in self.backups]
        if exact and len(attempts) != len(self.told):
            self.problems.append(f"the game: {len(attempts)} laps, but the players were told of {len(self.told)}")
        for k, (asked_at, there, recordings) in enumerate(self.backups, 1):
            self.problems += kept(f"backup {k}", there, recordings, [(a, v) for t, a, v in self.told if t < asked_at])
            b = [z["attempt"] for z in there]
            if b != attempts[:len(b)] or b[:len(before)] != before:
                self.problems.append(f"backup {k} is not the history as it was at one moment")
            before = b
        self.problems += intact(self.owners, self.contents)
        failed = [z for z in laps if not z["valid"]]
        return dict(laps=len(laps), that_count=len(laps) - len(failed), that_do_not=len(failed), of_these_with_recording=sum(bool(z["replay"]) for z in failed), recordings_checked=len(self.contents), backups=len(self.backups),
                    backup_grew=[min(sizes, default=0), max(sizes, default=0)])
