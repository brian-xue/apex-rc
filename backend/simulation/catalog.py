"""What can be chosen, as the menu needs it."""

from __future__ import annotations

from ..adapters.pilot import lines
from ..adapters.pilot.drivers import CONTROLLERS, MPC_WEIGHTS, DriverSpec, backends, own_controllers, policies
from ..assist import advisor, assistant
from ..race import levels
from ..race.event import GRIPS, HANDLING, software
from . import surfaces, vehicle


def catalog() -> dict:
    tracks = []
    for t in lines.tracks():
        by = {f"{d}-{g:g}": levels.levels(t, d, g) for d in lines.DIRECTIONS for g in GRIPS.values()}
        tracks.append(dict(name=t, installed=lines.installed(t), lines=lines.racing_lines(t), levels=by))
    return dict(v=1, tracks=tracks, directions=list(lines.DIRECTIONS), grips=GRIPS, handling=list(HANDLING),
                assist=dict(modes=list(assistant.MODES), guides=list(assistant.GUIDES), pace=list(advisor.PACE)), controllers={**CONTROLLERS, **own_controllers()},
                policies={str(k): v for k, v in policies().items()}, driver_defaults=dict(DriverSpec().__dict__), mpc_weights=MPC_WEIGHTS,
                materials=[m.name for m in surfaces.MATERIALS], car=dict(length=0.58, width=0.31),
                versions=dict(software(), **backends(), physics=vehicle.VERSION, surfaces=surfaces.VERSION, assist=advisor.VERSION))
