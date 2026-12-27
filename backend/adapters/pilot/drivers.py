"""The research controllers, driving the game's car.

A driver sees what the study allowed it to see: its own line and speed plan, and the measured state of the car. It is never told the friction.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from pilot import checkpoints
from pilot.control import SLIP_MPC, SLIP_RL, Observation, ReferenceData, make_controller

from ...paths import data_dir
from . import lines
from .plant import CONFIG, STEER_MAX

CONTROLLERS = {SLIP_MPC: "SlipMPC", SLIP_RL: "SlipMPC with learned steering"}
MPC_WEIGHTS = {k: float(CONFIG["mpc"][k]) for k in ("q_y", "q_psi", "r_du", "q_terminal")}
EVERY = round(CONFIG["mpc"]["Ts"] / CONFIG["dt"])  # physics ticks per decision


@dataclass(frozen=True)
class Command:
    steer: float  # wheel angle [rad]
    accel: float  # [m/s^2], negative: brake
    ok: bool = True  # False: the solver failed and this is a fallback


@dataclass(frozen=True)
class DriverSpec:
    """Everything that decides how an AI drives. Plain data: JSON in, JSON out."""

    controller: str = SLIP_MPC
    seed: int | None = None
    line: str = "L0"
    v_cap: float = 8.4  # top speed [m/s]
    a_acc: float = 4.0  # planned acceleration, braking and cornering [m/s^2]
    a_dec: float = 4.0
    a_lat: float = 4.93906
    weights: dict = field(default_factory=lambda: dict(MPC_WEIGHTS))

    def __post_init__(self):
        if self.controller not in CONTROLLERS:
            raise ValueError(f"unknown controller {self.controller!r}; choose from {', '.join(CONTROLLERS)}")
        if (self.controller == SLIP_RL) != (self.seed is not None):
            raise ValueError("a policy seed belongs to the learned controller, and only to that one")
        for name, lo, hi in (("v_cap", 3, 18), ("a_acc", 1, 9), ("a_dec", 1, 9), ("a_lat", 2, 9.5)):
            if not lo <= getattr(self, name) <= hi:
                raise ValueError(f"{name} must be between {lo} and {hi}, got {getattr(self, name):g}")
        if set(self.weights) != set(MPC_WEIGHTS) or not all(0.0 <= float(w) <= 1000 for w in self.weights.values()):
            raise ValueError(f"weights must be numbers from 0 to 1000 for {', '.join(MPC_WEIGHTS)}")

    @property
    def plan(self) -> dict:
        return dict(v_cap=self.v_cap, a_acc=self.a_acc, a_dec=self.a_dec, a_lat_cap=self.a_lat)

    @property
    def label(self) -> str:
        return CONTROLLERS[self.controller] + (f", seed {self.seed}" if self.seed is not None else "")


class Driver(Protocol):
    every: int  # physics ticks from one decision to the next

    def reset(self, state, accel: float) -> None: ...

    def act(self, t: float, state) -> Command: ...


def policy_dir():
    return data_dir() / "policies"


def policies() -> dict[int, bool]:
    """{seed: is it here and intact?}"""
    out = {}
    for e in checkpoints.manifest()["checkpoints"]:
        try:
            checkpoints.find(e["seed"], policy_dir())
            out[e["seed"]] = True
        except checkpoints.CheckpointError:
            out[e["seed"]] = False
    return out


def policy_digest(seed: int) -> str:
    return checkpoints.entry(seed)["sha256"]


class PilotDriver:
    """A research controller on its own racing line."""

    every = EVERY

    def __init__(self, spec: DriverSpec, track: str, direction: str):
        self.track = lines.track_of(track, direction, spec.line)
        cfg = {**copy.deepcopy(self.track.cfg), "mpc": {**CONFIG["mpc"], **spec.weights}}
        self.controller = make_controller(spec.controller, cfg, None if spec.seed is None else checkpoints.find(spec.seed, policy_dir()))
        ref = self.ref = self.track.ref
        v, a = lines.speed_plan(self.track, spec.plan)
        s = np.r_[ref.s, ref.length]
        self.v_plan = lambda q, v=np.r_[v, v[0]]: np.interp(np.mod(q, ref.length), s, v)
        self.a_plan = lambda q, a=np.r_[a, a[0]]: np.interp(np.mod(q, ref.length), s, a)
        self.lap_time = float(np.sum(ref.ds / v))  # planned

    def reset(self, state, accel: float):
        self.i = None
        self.controller.reset(ReferenceData(self.ref, self.v_plan, self.a_plan, self.track.wall_side_clearance), state[2], accel)

    def act(self, t: float, state) -> Command:
        x, y, delta, v, yaw, r, beta = state
        s, e_y, self.i = self.ref.project(x, y, self.i)
        e_psi = (yaw - self.ref.psi[self.i] + np.pi) % (2 * np.pi) - np.pi
        c = self.controller.act(Observation(t, s, e_y, e_psi, float(self.v_plan(s)), x, y, delta, v, yaw, r, beta))
        return Command(float(np.clip(c.steer, -STEER_MAX, STEER_MAX)), float(c.accel), bool(c.ok))
