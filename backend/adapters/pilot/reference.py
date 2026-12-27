"""Runs of the unchanged research simulator, as the measure for the game's car. Only the tests and the diagnosis tool use this."""

from __future__ import annotations

import functools
from dataclasses import dataclass

import numpy as np
from pilot.session import Session, Setup


@dataclass(frozen=True)
class Reference:
    states: np.ndarray  # one per tick, one more than there are commands
    commands: np.ndarray  # wheel angle [rad] and acceleration [m/s^2] in every tick
    rates: np.ndarray  # steering rate the servo asked for
    outcome: str
    time: float


@functools.lru_cache(maxsize=8)
def session(track: str, grip: float, seconds: float | None = None, controller: str = "slip-mpc", seed: int | None = None) -> Reference:
    run = Session(Setup(track=track, direction="forward", line="L0", plan="v8.4_a4_b4", mu_scale=grip, controller=controller, seed=seed,
                        duration=seconds))
    states, commands, rates = [], [], []
    for f in run.advance():
        fine = f["fine"]
        now = np.c_[[fine[k] for k in ("x", "y", "delta", "v", "yaw", "yaw_rate", "slip")]].T
        n = len(now) - 1  # the last sample of an interval is the first of the next
        states.extend(now[:n])
        commands.extend([(f["delta_cmd"], f["accel_cmd"])] * n)
        rates.extend(fine["steer_rate_cmd"][:n])
        last = now[n]
    return Reference(np.array([*states, last]), np.array(commands), np.array(rates), run.outcome, run.t)
