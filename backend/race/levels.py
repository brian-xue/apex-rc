"""Easy to Expert: which driver that is, for a track, direction and friction.

The table (tracks/levels.json) comes from real laps under the rules of the game: ``python -m tools.calibrate``. Without an entry there is one
level, the Phase I controller, and the menu says so.
"""

from __future__ import annotations

import functools
import json

from ..adapters.pilot.drivers import DriverSpec, policies
from ..paths import TRACKS

NAMES = ("easy", "normal", "hard", "expert")
FALLBACK = dict(name="normal", driver={}, time=None)


@functools.lru_cache(maxsize=1)
def table() -> dict:
    f = TRACKS / "levels.json"
    return json.loads(f.read_text()) if f.is_file() else {}


def levels(track: str, direction: str, grip: float) -> list[dict]:
    """[{name, driver, time}], slowest first. A driver whose policy is missing is not replaced: it says what it needs."""
    here = policies()
    out = table().get(f"{track}-{direction}-{grip:g}") or [FALLBACK]
    return [dict(z, missing_policy=z["driver"].get("seed") is not None and not here.get(z["driver"]["seed"], False)) for z in out]


def driver_of(track: str, direction: str, grip: float, level: str) -> DriverSpec:
    for z in levels(track, direction, grip):
        if z["name"] == level:
            return DriverSpec(**z["driver"])
    raise ValueError(f"there is no level {level!r} for {track}, {direction}, grip {grip:g}")
