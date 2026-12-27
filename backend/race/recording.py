"""What a run leaves behind: every tick of it, and a description. A recording can be watched without any controller or policy."""

from __future__ import annotations

import gzip
import json
import zlib

import numpy as np

from ..simulation.clock import DT

VERSION = 1
COLUMNS = ("x", "y", "yaw", "steer", "speed", "slip", "yaw_rate", "accel", "station", "under", "tires_in", "flags", "cmd_steer", "cmd_accel")
DIGITS = (4, 4, 5, 4, 4, 4, 4, 3, 3, 0, 0, 0, None, None)  # commands are exact: from them the lap can be driven again
VALID, ON_ROUTE, REVERSE, FALLBACK = 1, 2, 4, 8  # bits of ``flags``
MAX_TICKS = 15 * 60 * 100


class Recording:
    """One row per tick, the first at GO. The commands in a row act from there to the next one."""

    def __init__(self):
        self._a = np.zeros((8192, len(COLUMNS)))
        self.n, self.complete = 0, True

    def add(self, row):
        if self.n == len(self._a):
            if self.n >= MAX_TICKS:
                self.complete = False
                return
            self._a = np.r_[self._a, np.zeros_like(self._a)]
        self._a[self.n] = row
        self.n += 1

    @property
    def table(self) -> np.ndarray:
        return self._a[: self.n]


def pack(table: np.ndarray, meta: dict) -> bytes:
    """gzip'd JSON: {"v", "meta", "dt", "columns": {name: [...]}}. Browsers unpack it on their own."""
    t = table.copy()
    t[:, 2] = np.unwrap(t[:, 2])
    cols = {n: (c if d is None else np.round(c, d) if d else c.astype(int)).tolist() for n, d, c in zip(COLUMNS, DIGITS, t.T)}
    return gzip.compress(json.dumps(dict(v=VERSION, dt=DT, meta=meta, columns=cols), separators=(",", ":")).encode(), 5)


def unpack(data: bytes) -> tuple[np.ndarray, dict]:
    try:
        d = json.loads(gzip.decompress(data))
    except (EOFError, OSError, zlib.error, ValueError) as e:
        raise ValueError("the recording is damaged") from e
    if d.get("v") != VERSION or set(d["columns"]) != set(COLUMNS):
        raise ValueError("not a recording of this version")
    t = np.array([d["columns"][n] for n in COLUMNS], float).T
    if not np.isfinite(t).all():
        raise ValueError("the recording is damaged")
    return t, d["meta"]


class ArrivalTimes:
    """When a recorded car first reached each point of the lap."""

    def __init__(self, table: np.ndarray):
        s, ok = table[:, COLUMNS.index("station")], (table[:, COLUMNS.index("flags")].astype(int) & ON_ROUTE) > 0
        top = np.maximum.accumulate(np.where(ok, s, -np.inf))
        first = ok & (np.r_[-np.inf, top[:-1]] < s)
        self.s, self.t = s[first], np.flatnonzero(first) * DT

    def at(self, s: float) -> float | None:
        """None beyond its last verified point, and across a stretch it was never seen on."""
        k = int(np.searchsorted(self.s, s))
        if s < 0.0 or k >= len(self.s):
            return None
        if k == 0:
            return float(self.t[0])
        a, b = self.s[k - 1], self.s[k]
        return None if b - a > 2.0 else float(self.t[k - 1] + (s - a) / (b - a) * (self.t[k] - self.t[k - 1]))
