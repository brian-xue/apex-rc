"""A course that one process has worked out, for another one that is going to race on it. Loading it takes 20 ms instead of a second or more.

The files belong to one run of the service: they lie in a folder of its own that is empty when it starts. So nobody ever gets a course that another version of the
game, or of a library, has made."""

from __future__ import annotations

import pathlib
import pickle

from ..adapters.pilot import lines
from ..paths import write_atomically
from . import course
from .event import Event

MOST = 4  # courses on the shelf, 30 MB each


def put(event: Event, shelf: pathlib.Path) -> pathlib.Path:
    """The course of an event -> its file. Works it out, if need be."""
    e, f = event, shelf / f"{event.track}-{event.direction}-{event.grip:g}.pickle"
    if f.is_file():
        f.touch()
    else:
        c = course.load(e.track, e.direction)
        c.picture, c.digest  # noqa: B018 - they are remembered with the course
        starts = {g: lines.start_state(e.track, e.direction, g) for g in {1.0, e.grip}}
        write_atomically(f, pickle.dumps((e.track, e.direction, lines.track_of(e.track, e.direction), c, starts), 5))
        for old in sorted(shelf.glob("[!.]*.pickle"), key=lambda p: p.stat().st_mtime)[:-MOST]:
            old.unlink(missing_ok=True)
    return f


def take(f: pathlib.Path):
    """From now on this process knows the course. When the file is gone or damaged, it does not, and works it out itself."""
    try:
        track, direction, road, c, starts = pickle.loads(f.read_bytes())
    except (OSError, EOFError, ValueError, pickle.UnpicklingError):
        return
    if not course.load.knows(track, direction):
        lines.track_of.give(road, track, direction)
        course.load.give(c, track, direction)
    for grip, s in starts.items():
        lines.start_state.give(s, track, direction, grip)
