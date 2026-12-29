"""The research controllers, driving the game's car.

A driver sees what the study allowed it to see: its own line and speed plan, and the measured state of the car. It is never told the friction.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import os
import re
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
# Who computes a controller, by the names of pilot.control; the first one unless the environment says otherwise. They drive the same laps, up to the last digits
BACKENDS = {"mpc": ("fast", "equality", "reference"), "policy": ("numpy", "sb3")}
ENV = {"mpc": "CAR_GAME_MPC", "policy": "CAR_GAME_POLICY"}


def backends() -> dict[str, str]:
    """{"mpc": ..., "policy": ...}: the same for every AI of this process. ``car-game play --mpc equality`` sets it. See docs/backends.md."""
    out = {part: os.environ.get(ENV[part]) or known[0] for part, known in BACKENDS.items()}
    for part, name in out.items():
        if name not in BACKENDS[part]:
            raise ValueError(f"{ENV[part]}={name}: choose from {', '.join(BACKENDS[part])}")
    return out


def warm_up():
    """What the first AI lap would otherwise wait for: loads the solver and, for ``equality``, compiles it. Once per installation that takes a second."""
    from pilot import fastmpc  # noqa: F401

    if backends()["mpc"] == "equality":
        from pilot import riccati

        riccati.ready()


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
        known = {**CONTROLLERS, **own_controllers()}
        if self.controller not in known:
            raise ValueError(f"unknown controller {self.controller!r}; choose from {', '.join(known)}")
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
        return {**CONTROLLERS, **own_controllers()}[self.controller] + (f", seed {self.seed}" if self.seed is not None else "")


OWN = "own:"


def own_controllers() -> dict[str, str]:
    """{"own:NAME": NAME} for every NAME.py the player has put into the data folder. See docs/controllers.md."""
    return {OWN + f.stem: f.stem for f in sorted((data_dir() / "controllers").glob("*.py")) if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,40}", f.stem)}


def _own_file(controller: str):
    return data_dir() / "controllers" / f"{own_controllers()[controller]}.py"


def _own_controller(controller: str, cfg: dict):
    f = _own_file(controller)
    module = importlib.util.module_from_spec(spec := importlib.util.spec_from_file_location(f"own_{f.stem}", f))
    spec.loader.exec_module(module)
    return module.make(cfg)


def backends_of(spec: DriverSpec) -> dict[str, str]:
    """The backends that this driver uses."""
    b = backends()
    return b if spec.controller == SLIP_RL else {"mpc": b["mpc"]}


def code_digest(spec: DriverSpec) -> str | None:
    """Changes when the policy, as a file of its backend, or the player's own code does: then the ghost is another one."""
    if spec.controller.startswith(OWN):
        return hashlib.sha256(_own_file(spec.controller).read_bytes()).hexdigest()
    return None if spec.seed is None else policy_digest(spec.seed)


class Driver(Protocol):
    every: int  # physics ticks from one decision to the next

    def reset(self, state, accel: float) -> None: ...

    def act(self, t: float, state) -> Command: ...


def policy_dir():
    """The archives of Stable-Baselines3. The NumPy files are in vendor/racing."""
    return data_dir() / "policies"


def _find(seed: int):
    return checkpoints.find(seed, backend="numpy") if backends()["policy"] == "numpy" else checkpoints.find(seed, policy_dir())


def _policy(seed: int):
    try:
        return _find(seed)
    except checkpoints.CheckpointError as e:
        get = "git submodule update --init --depth 1" if backends()["policy"] == "numpy" else "uv run car-game setup --reference"
        raise ValueError(f"Learned policy {seed} is missing or damaged. Run \"{get}\", or choose another opponent. No other AI took its place.") from e


def policies() -> dict[int, bool]:
    """{seed: is it here and intact?}"""
    out = {}
    for e in checkpoints.manifest(backends()["policy"])["checkpoints"]:
        try:
            _find(e["seed"])
            out[e["seed"]] = True
        except checkpoints.CheckpointError:
            out[e["seed"]] = False
    return out


def policy_digest(seed: int) -> str:
    return checkpoints.entry(seed, backends()["policy"])["sha256"]


class PilotDriver:
    """A research controller on its own racing line."""

    every = EVERY

    def __init__(self, spec: DriverSpec, track: str, direction: str):
        self.track = lines.track_of(track, direction, spec.line)
        self.spec, self.backends = spec, backends_of(spec)
        cfg = {**copy.deepcopy(self.track.cfg), "mpc": {**CONFIG["mpc"], **spec.weights}, "backends": {"mpc": self.backends["mpc"]}}
        if spec.controller.startswith(OWN):
            self.controller = _own_controller(spec.controller, cfg)
        else:
            self.controller = make_controller(spec.controller, cfg, None if spec.seed is None else _policy(spec.seed), policy_backend=self.backends.get("policy"))
        ref = self.ref = self.track.ref
        v, a = lines.speed_plan(self.track, spec.plan)
        s = np.r_[ref.s, ref.length]
        self.v_plan = lambda q, v=np.r_[v, v[0]]: np.interp(np.mod(q, ref.length), s, v)
        self.a_plan = lambda q, a=np.r_[a, a[0]]: np.interp(np.mod(q, ref.length), s, a)
        self.lap_time = float(np.sum(ref.ds / v))  # planned
        self.known = ReferenceData(ref, self.v_plan, self.a_plan, self.track.wall_side_clearance)
        if spec.controller == SLIP_RL:
            self.controller.prepare(self.known)  # the distances to the walls, before anything drives

    def reset(self, state, accel: float):
        self.i = None
        self.controller.reset(self.known, state[2], accel)

    def act(self, t: float, state) -> Command:
        x, y, delta, v, yaw, r, beta = state
        s, e_y, self.i = self.ref.project(x, y, self.i)
        e_psi = (yaw - self.ref.psi[self.i] + np.pi) % (2 * np.pi) - np.pi
        o = Observation(t, s, e_y, e_psi, float(self.v_plan(s)), x, y, delta, v, yaw, r, beta)
        try:
            c = self.controller.act(o)
            steer, accel = float(c.steer), float(c.accel)
        except Exception as e:
            if not self.spec.controller.startswith(OWN):
                raise
            raise RuntimeError(f"Your controller {self.spec.controller.removeprefix(OWN)} failed {t:.2f} s into the lap: {type(e).__name__}: {e}") from e
        return Command(float(np.clip(steer, -STEER_MAX, STEER_MAX)), accel, bool(getattr(c, "ok", True)))
