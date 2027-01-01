"""Tracks, walls, racing lines, speed plans and start states of the research project."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
from pilot.reference import Reference
from pilot.trim import nearest_trim_state

from ...paths import MAPS, RACING
from ...remember import remembered
from . import runtime

if runtime is None:
    from pilot.closedloop import Track
    from pilot.session import setup as _setup

    DIRECTIONS = _setup.DIRECTIONS
else:
    from pilot.track import Track

    DIRECTIONS = runtime.directions

START_PLAN = dict(v_cap=8.4, a_acc=4.0, a_dec=4.0, a_lat_cap=4.93906)  # Phase I: the start is the same for every opponent


def tracks() -> list[str]:
    return sorted(_setup.tracks() if runtime is None else runtime.tracks)


def installed(track: str) -> bool:
    return (MAPS / track / f"{track}_centerline.csv").is_file()


def racing_lines(track: str) -> dict[str, str]:
    if runtime is not None:
        return runtime.tracks[track]["lines"].copy()
    return {k: _setup.LINES[k] for k in _setup.lines_of(track)}


def _config(track: str, direction: str, line: str, plan: dict) -> dict:
    if runtime is None:
        cfg = _setup.config_of(_setup.Setup(track=track, direction=direction, line=line, plan="v8.4_a4_b4",
                                           mu_scale=1.0, controller="slip-mpc"))
    else:
        cfg = runtime.config_of(track, direction, line)
    return {**cfg, "speed_plan": {**cfg["speed_plan"], **plan}, "start": dict(beyond_grip="nearest")}


@remembered(12)
def track_of(track: str, direction: str, line: str = "L0") -> Track:
    """Line, legal region and walls. About 0.6 s the first time."""
    if not installed(track):
        raise ValueError(f"The map of {track} is not installed. Run: uv run car-game setup --track {track}")
    return Track(_config(track, direction, line, START_PLAN))


def center_line(track: str, direction: str) -> Reference:
    """The middle of the road, resampled every 0.1 m: the game's own coordinate, the same for every racing line."""
    raw = np.loadtxt(MAPS / track / f"{track}_centerline.csv", delimiter=",", comments="#")
    x, y = raw[:, 0], raw[:, 1]
    if np.hypot(x[0] - x[-1], y[0] - y[-1]) < 1e-6:
        x, y = x[:-1], y[:-1]
    if direction == "reverse":
        x, y = (np.r_[z[0], z[:0:-1]] for z in (x, y))
    return Reference(x, y, ds=0.1, smooth_sigma_m=0.3, kappa_sigma_m=0.6)


@dataclass(frozen=True)
class Start:
    """A steady rolling state. The front wheels, the yaw rate and the sideslip fit the curvature, so nothing jumps at GO."""

    state: tuple[float, ...]  # x, y, steering angle, speed, yaw, yaw rate, sideslip
    accel: float


@remembered(64)
def start_state(track: str, direction: str, grip: float) -> Start:
    t = track_of(track, direction, "L0")
    if runtime is None:
        setup = _setup.Setup(track=track, direction=direction, line="L0", plan="v8.4_a4_b4", controller="slip-mpc")
        s = _setup.starts_of(setup, t)[0]
    else:
        s = runtime.tracks[track]["starts"][direction]
    v, a = speed_plan(t, START_PLAN)
    i = int(t.ref.idx(s))
    x, y, psi = t.ref.pose_at(s)
    z = nearest_trim_state(float(v[i]), float(a[i]), float(t.ref.kappa_at(s)), grip)
    yaw = (psi - z["beta"]) % (2 * np.pi)
    return Start(tuple(map(float, (x, y, z["delta"], v[i], yaw, z["r"], z["beta"]))), float(z["a"]))


def run_up(track: str, direction: str, seconds: float, dt: float, speed: float) -> np.ndarray:
    """Where a car would come from that reaches the start line at ``speed``: poses (x, y, yaw), one per ``dt``, the last one at the start."""
    t = track_of(track, direction, "L0")
    s0 = float(t.ref.project(*start_state(track, direction, 1.0).state[:2])[0])
    r, s = t.ref, (s0 - speed * dt * np.arange(round(seconds / dt), -1, -1)) % t.ref.length
    line = (np.r_[r.x, r.x[0]], np.r_[r.y, r.y[0]], np.unwrap(np.r_[r.psi, r.psi[0]]))  # pose_at knows only its points, 0.1 m apart: the car would jump from one to the next
    x, y, yaw = (np.interp(s, np.r_[r.s, r.length], z) for z in line)
    return np.stack([x, y, yaw % (2 * np.pi)], axis=1)


def speed_plan(t: Track, plan: dict, kappa: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Planned speed and acceleration at every point of the line. ``kappa``: plan for these curvatures instead of the line's own."""
    from pilot.reference import speed_plan as make

    ref = t.ref if kappa is None else SimpleNamespace(kappa=kappa, ds=t.ref.ds, n=t.ref.n)
    v = make(ref, plan["a_lat_cap"], plan["v_cap"], plan["a_acc"], plan["a_dec"], friction_ellipse=True)
    return v, v * np.gradient(v, t.ref.ds)


def benchmark_corner_ends(track: str) -> list[tuple[float, float]]:
    """Map positions where the study's sectors S2, S3, ... begin: the ends of corners. Forward only, 10 of the 22 tracks."""
    with open(RACING / "benchmarks/phase2_v2/gates.csv") as f:
        return [(float(r["x"]), float(r["y"])) for r in csv.DictReader(f) if r["track"] == track and r["sector"][0] == "S"][1:]
