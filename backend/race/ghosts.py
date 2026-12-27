"""AI laps, driven before the race and kept. A ghost is a recording: it has no body, no solver and no physics during the race."""

from __future__ import annotations

import dataclasses
import os
import pathlib
import tempfile

import numpy as np

from ..adapters.pilot.drivers import Driver, DriverSpec, PilotDriver
from ..paths import data_dir
from . import course
from .attempt import Attempt
from .event import Event, ghost_key, software
from .recording import pack, unpack

STUCK_S = 8.0  # without a new checkpoint, at any speed worth the name


def drive(event: Event, driver: Driver, limit_s: float) -> Attempt:
    """One lap of an AI under the rules of the game, as fast as the computer can."""
    a = Attempt(course.load(event.track, event.direction), event)
    driver.reset(a.vehicle.state, a.start.accel)
    seen, since = 0, 0.0
    while a.outcome is None:
        if a.k % driver.every == 0:
            c = driver.act(a.t, tuple(a.vehicle.state.tolist()))
            if not np.isfinite([c.steer, c.accel]).all():
                raise ValueError(f"the controller returned {c}")
        a.tick(c.steer, c.accel, ok=c.ok)
        if a.timer.next != seen:
            seen, since = a.timer.next, a.t
        if a.outcome is None and (a.t - since > STUCK_S or a.t > limit_s):
            a.give_up()
    return a


def write_atomically(path: pathlib.Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def path_of(ghost: str) -> pathlib.Path:
    if not (len(ghost) == 16 and set(ghost) <= set("0123456789abcdef")):
        raise ValueError("not a ghost id")
    return data_dir() / "ghosts" / f"{ghost}.json.gz"


def obtain(event: Event, spec: DriverSpec) -> tuple[str, np.ndarray, dict]:
    """(id, recording, description), from the cache or driven now. The opponent is never replaced by another one."""
    k = ghost_key(event, spec)
    p = path_of(k)
    if p.is_file():
        try:
            return k, *unpack(p.read_bytes())
        except (ValueError, OSError, KeyError):
            p.unlink()  # damaged: drive it again
    d = PilotDriver(spec, event.track, event.direction)
    a = drive(event, d, limit_s=3 * d.lap_time)
    fallbacks = int(((a.recording.table[:, 11].astype(int) & 8) > 0).sum() // d.every)
    meta = dict(kind="ai", id=k, label=spec.label, driver=dataclasses.asdict(spec), event=event.identity(), software=software(), solver_fallbacks=fallbacks,
                **a.summary())
    write_atomically(p, pack(a.recording.table, meta))
    return k, *unpack(p.read_bytes())
