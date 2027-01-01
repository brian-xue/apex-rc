"""The research vehicle: parameters, forward dynamics and steering servo."""

from __future__ import annotations

from pilot import sim as _sim
from pilot.sim import SteeringServo
from pilot.tires import _loads, _long_forces, pacejka, vehicle_dynamics_st_tire

from . import runtime

if runtime is None:
    from pilot.runner import load_config

    CONFIG = load_config()
else:
    CONFIG = runtime.config

DT = float(CONFIG["dt"])
STEER_MAX = float(CONFIG["limits"]["s_max"])
STEER_RATE_MAX = float(CONFIG["limits"]["sv_max"])

forward_dynamics = vehicle_dynamics_st_tire  # d/dt of [x, y, steering angle, speed, yaw, yaw rate, sideslip]
axle_loads, axle_drive_forces, side_force = _loads, _long_forces, pacejka

__all__ = ["CONFIG", "DT", "STEER_MAX", "STEER_RATE_MAX", "axle_drive_forces", "axle_loads", "forward_dynamics", "new_servo",
           "side_force", "vehicle_params"]


def vehicle_params(grip: float = 1.0) -> dict:
    """``grip``: true friction / nominal friction."""
    _sim.set_plant(CONFIG["model"], CONFIG["tire"])
    return _sim.vehicle_params(grip)


def new_servo() -> SteeringServo:
    """Turns a wheel angle into a steering rate. It allows for the two commands that are still on their way."""
    return SteeringServo("steering_speed", DT, STEER_RATE_MAX)
