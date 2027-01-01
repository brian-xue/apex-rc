"""What makes two laps comparable. Plain, canonical values and a short hash of them."""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import importlib.metadata
import json
import os
import subprocess
from dataclasses import dataclass

from ..adapters.pilot import lines, runtime
from ..adapters.pilot.drivers import DriverSpec, backends_of, code_digest
from ..backends import backends
from ..paths import RACING
from ..simulation import controls, surfaces, vehicle
from . import course

RULES_VERSION = "1"
HANDLING = ("simulation", "simcade")
GRIPS = {"dry": 1.0, "damp": 0.8, "wet": 0.6}


def key(d: dict) -> str:
    return hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Event:
    """Same for every car in a race."""

    track: str = "Austin"
    direction: str = "forward"
    grip: float = 1.0  # true friction / nominal friction, everywhere

    def __post_init__(self):
        object.__setattr__(self, "grip", round(float(self.grip), 3))
        if not 0.4 <= self.grip <= 1.2:
            raise ValueError(f"grip must be between 0.4 and 1.2, got {self.grip:g}")
        if self.track not in lines.tracks():
            raise ValueError(f"unknown track {self.track!r}")
        if self.direction not in lines.DIRECTIONS:
            raise ValueError(f"direction must be forward or reverse, got {self.direction!r}")

    def identity(self) -> dict:
        c = course.load(self.track, self.direction)
        s = lines.start_state(self.track, self.direction, self.grip)
        return dict(track=self.track, direction=self.direction, grip=self.grip, course=c.digest, start=[round(v, 6) for v in (*s.state, s.accel)],
                    physics=vehicle.VERSION, surfaces=surfaces.VERSION, rules=RULES_VERSION, dt=vehicle.DT)

    @property
    def key(self) -> str:
        return key(self.identity())

    def record_class(self, handling: str, assist: dict | None = None) -> str:
        """Laps with the same one may be ranked against each other. The opponent does not matter. ``assist``: which driving help, if any (``Help.identity``)."""
        own = dict(event=self.key, handling=handling, controls=controls.VERSION)
        if not assist:
            return key(own)
        kind = {k: v for k, v in assist.items() if k != "pace"}
        same_help = key(dict(own, assist=kind))
        return at_pace(same_help, assist["pace"]) if "pace" in assist else same_help


def at_pace(record_class: str, pace: float) -> str:
    """The part of a record class that was driven at this pace. Made from the class alone, so that old laps can be sorted, whatever version they were driven with."""
    return key({"class": record_class, "pace": round(float(pace), 2)})


@functools.lru_cache(maxsize=1)
def software() -> dict:
    """What can change a controller's lap in the last digits."""
    if runtime is not None:
        return dict(runtime.software)
    v = {p: importlib.metadata.version(p) for p in ("numpy", "scipy", "osqp", "numba", "gymkhana", *(["torch"] if backends()["policy"] == "sb3" else []))}
    racing = os.environ.get("CAR_GAME_RACING_VERSION")  # an image has no git: whoever builds it says which version is in it
    if not racing:
        racing = subprocess.run(["git", "-C", str(RACING), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return dict(v, racing=racing or "unknown")


def ghost_key(event: Event, spec: DriverSpec) -> str:
    return key(dict(event=event.identity(), driver=dataclasses.asdict(spec), software=software(),
                    policy=code_digest(spec), backends=backends_of(spec)))
