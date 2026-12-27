"""Drives a recording again from its commands. The same software on the same computer gives the same lap; anything else shows where it first differs.

    python -m backend.race.verify var/replays/ID.json.gz ...
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

from .attempt import Attempt
from .course import load
from .event import Event
from .recording import COLUMNS, FALLBACK, REVERSE, unpack

TOLERANCE = 0.01  # [m]: recorded values are rounded, and small differences grow a little on the way


def redrive(table: np.ndarray, meta: dict) -> dict:
    """-> {same, ticks, apart: largest distance [m], first: tick at which it exceeds the tolerance, or None}"""
    e = meta["event"]
    if meta.get("lap", 1) != 1:
        raise ValueError("this is a later lap of a practice, its start was not a standard start")
    a = Attempt(load(e["track"], e["direction"]), Event(e["track"], e["direction"], e["grip"]))
    c = {n: table[:, k] for k, n in enumerate(COLUMNS)}
    flags = c["flags"].astype(int)
    for k in range(len(table) - 1):
        if a.outcome is not None:
            break
        a.tick(c["cmd_steer"][k], c["cmd_accel"][k], bool(flags[k] & REVERSE), not flags[k] & FALLBACK)
    again = a.recording.table
    n = min(len(again), len(table))
    apart = np.hypot(again[:n, 0] - c["x"][:n], again[:n, 1] - c["y"][:n])
    far = np.flatnonzero(apart > TOLERANCE)
    return dict(same=not len(far) and a.outcome == meta["outcome"], ticks=n, apart=float(apart.max()), first=int(far[0]) if len(far) else None,
                outcome=a.outcome, lap_time=a.lap_time)


if __name__ == "__main__":
    for f in sys.argv[1:]:
        t, m = unpack(Path(f).read_bytes())
        r = redrive(t, m)
        where = f"differs from tick {r['first']} on" if r["first"] is not None else f"within {r['apart'] * 1000:.2f} mm"
        print(f"{Path(f).name}: {'same lap' if r['same'] else 'NOT the same lap'}, {r['ticks']} ticks, {where}, {r['outcome']} {r['lap_time'] or ''} (recorded: {m['outcome']} {m['lap_time'] or ''})")
