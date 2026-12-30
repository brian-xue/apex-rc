"""The process that turns laps into text. ``json``, ``csv`` and NumPy keep the interpreter to themselves while they do it: on the server for 50 to 180 ms per lap, in
which the service could not pass on a single state of a race."""

from __future__ import annotations

import os

from ..jobs import work
from ..paths import asset
from .export import export
from .store import write_recording


def exported(replay: str) -> tuple[str, bytes]:
    return export(asset("replays", replay).read_bytes())


def main(pipe):
    os.nice(5)  # after every race
    work(pipe, dict(pack=write_recording, export=exported))
