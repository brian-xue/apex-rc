"""The process that makes what a race needs before it can start: the course with its walls and surfaces, and the lap of the ghost.

That takes seconds, on the server up to half a minute, and nobody who drives may feel it. So this process gets only the time that no race needs. Whatever it makes, the
simulation could make itself, as it did before there was a builder: that is the way out when this process fails."""

from __future__ import annotations

import os
import pathlib
import traceback
from collections.abc import Callable

from ..jobs import work


def build(order: dict, shelf: pathlib.Path, say: Callable[[str], None]) -> pathlib.Path:
    """Course and ghost of an order -> the file with the course. The ghost and the picture go to where every process looks for them."""
    from . import course, ghosts, prepared
    from .event import Event

    e = Event(order["track"], order["direction"], order["grip"])
    say("Loading the course")
    f = prepared.put(e, shelf)
    course.draw(course.load(e.track, e.direction))
    if spec := ghosts.driver_of(e, order.get("opponent") or {}):
        say(f"{spec.label} is driving its lap")
        ghosts.obtain(e, spec)
    return f


def record_class(track: str, direction: str, grip: float, handling: str, mode: str, pace: float) -> str | None:
    """Where a lap driven now, under these conditions, would be ranked. It takes a second or two when the track has not been loaded yet."""
    from ..assist.assistant import OFF, Help
    from .event import Event

    try:
        return Event(track, direction, grip).record_class(handling, Help(mode, pace).identity() if mode != OFF else None)
    except Exception:  # noqa: BLE001 - a track that is not installed, for example: nobody can race there either
        traceback.print_exc()
        return None


def stand_back():
    """Only the time that nobody else wants. Threads that start later inherit it."""
    try:
        os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
    except (AttributeError, OSError):  # macOS has no such class
        os.nice(19)


def main(pipe):
    import warnings

    stand_back()  # before anything is loaded: it may be started again while somebody drives
    warnings.filterwarnings("ignore")
    from ..adapters.pilot.drivers import warm_up
    from . import ghosts, prepared  # noqa: F401 - loaded now, not when the first race is waiting

    warm_up()
    work(pipe, dict(build=lambda order, shelf: build(order, shelf, lambda text: pipe.send((None, "status", order["attempt"], text))), record_class=record_class))
