"""Who should steer for Auto Steering? The research controllers and the assistant's own law, each with a made-up player on the pedals, on Austin.

    python -m tools.compare_steering

First whole laps at several paces, then 160 cars per kind of trouble, put down at random: who is back on the line after four seconds (eight from rest)?
The controllers steer along the same line, get the same state twenty times a second, and have no say in the speed.
"""

from __future__ import annotations

import argparse
import math
import multiprocessing
import time

import numpy as np

from backend.adapters.pilot import lines
from backend.simulation.vehicle import STEER_MAX, wrap

TRACK, LINE = ("Austin", "forward"), "L2"
STEERS = dict(mpc="SlipMPC", learned="SlipMPC + learned steering", own="feedback law of the assistant")
PACES = (0.6, 0.8, 1.0, 1.1, 1.2)
PLAN = dict(v_cap=8.4, a_acc=4.0, a_dec=4.0, a_lat_cap=4.94)
TROUBLE = dict(  # up to: offset [m], heading error [rad], turning [rad/s], sideslip [rad]; and the speed as a share of the plan
    small=(0.5, 0.25, 1.0, 0.08, (0.8, 1.05)), large=(0.9, 0.7, 2.0, 0.3, (0.5, 1.05)), sliding=(0.4, 0.3, 3.0, 0.6, (0.6, 1.0)), standing=(0.8, math.pi, 0.0, 0.0, (0.0, 0.0)))


class Research:
    """An opponent's controller with somebody else on the pedals."""

    def __init__(self, name: str, pace: float):
        from backend.adapters.pilot.drivers import DriverSpec, PilotDriver

        seed = 2 if name == "learned" else None
        self.driver, self.pace = PilotDriver(DriverSpec(controller="slip-rl" if name == "learned" else "slip-mpc", seed=seed, line=LINE), *TRACK), pace
        self.mpc = self.driver.controller.base if name == "learned" else self.driver.controller

    def reset(self, a):
        self.driver.reset(tuple(a.vehicle.state.tolist()), a.vehicle.accel)
        self.mpc.mpc.set_speed_scale(self.pace)

    def __call__(self, a, wheel):
        self.mpc.accel_prev = a.vehicle.accel  # what the car really does, not what the MPC wanted
        c = self.driver.act(a.t, tuple(a.vehicle.state.tolist()))
        return c.steer, c.ok


class Own:
    def __init__(self, name: str, pace: float):
        from backend.assist.advisor import Advisor, Plan

        self.advisor = Advisor(Plan(*TRACK, 1.0, min(pace, 1.0)))

    def reset(self, a):
        self.advisor.reset()

    def __call__(self, a, wheel):
        return max(-STEER_MAX, min(STEER_MAX, self.advisor.update(a.vehicle.state.tolist(), a.under, a.tires_in, (int(a.timer.i), float(a.timer.offset)), wheel).steer)), True


class Pedals:
    """Full throttle, full brake or nothing, 150 ms late, aiming at ``pace`` times one plan for everybody."""

    def __init__(self, pace: float):
        t = lines.track_of(*TRACK, LINE)
        (self.v, _), self.ref, self.pace, self.seen, self.a, self.i = lines.speed_plan(t, PLAN), t.ref, pace, [], -0.8, None

    def __call__(self, state) -> float:
        self.seen.append((state[0], state[1]))
        if len(self.seen) <= 15:
            return -0.8
        s, _, self.i = self.ref.project(*self.seen.pop(0), self.i)
        e = self.pace * self.v[int(self.ref.idx(s + state[3] * 0.2))] - state[3]
        self.a = 5.1 if e > 0.35 else -5.1 if e < -0.45 else -0.8 if (self.a > 0 and e < 0.05) or (self.a < 0 and e > -0.1) else self.a
        return self.a


def drive(a, steer, pedals, until: float, lap=False):
    """``lap``: only as long as the car is on the road. -> (offsets from the line, seconds per decision, failed decisions)"""
    ref, i, wheel = lines.track_of(*TRACK, LINE).ref, None, float(a.vehicle.state[2])
    off, took, bad = [], [], 0
    while a.outcome is None and a.t < until and (a.valid or not lap):
        if a.k % 5 == 0:
            t0 = time.perf_counter()
            wheel, ok = steer(a, wheel)
            took.append(time.perf_counter() - t0)
            bad += not ok
            _, e, i = ref.project(*a.vehicle.state[:2], i)
            off.append(e)
        a.tick(wheel, pedals(a.vehicle.state))
    return off, took, bad


def one(job):
    name, what = job
    from backend.race.attempt import Attempt
    from backend.race.course import load
    from backend.race.event import Event

    a, make = Attempt(load(*TRACK), Event(*TRACK, 1.0)), Own if name == "own" else Research
    if not isinstance(what, str):
        steer = make(name, what)
        steer.reset(a)
        off, took, bad = drive(a, steer, Pedals(what), 200.0, lap=True)
        ms = np.percentile(np.array(took) * 1e3, (50, 99, 100))
        return f"{STEERS[name]:30s} pace {what:.1f}  {a.outcome or ('slow' if a.valid else 'left the road'):13s} {a.lap_time or a.t:6.1f} s   off the line {1e3 * math.sqrt(np.mean(np.square(off))):4.0f} mm rms   {ms[0]:6.2f} ms, p99 {ms[1]:6.2f}, worst {ms[2]:6.1f}"
    offset, turned, turning, slip, speed = TROUBLE[what]
    t, g = lines.track_of(*TRACK, LINE), np.random.default_rng(1)
    v, _ = lines.speed_plan(t, PLAN)
    ref, steers, back, wall, bad, n = t.ref, {p: make(name, p) for p in PACES[:3]}, 0, 0, 0, 160
    for _ in range(n):
        i, pace = int(ref.idx(g.uniform(0, ref.length))), float(g.choice(PACES[:3]))
        e, psi, r, b = (g.uniform(-m, m) if m else 0.0 for m in (offset, turned, turning, slip))
        c, s = math.cos(ref.psi[i]), math.sin(ref.psi[i])
        x, y, yaw = float(ref.x[i] - e * s), float(ref.y[i] + e * c), float(ref.psi[i] + psi) % (2 * math.pi)
        a.reset()
        a.vehicle.reset((x, y, g.uniform(-0.1, 0.1), v[i] * pace * g.uniform(*speed), yaw, r, b))
        a.timer.reset(x, y)
        a.under = a.course.under(x, y, math.cos(yaw), math.sin(yaw))
        a.tires_in = int(a.course.geometry.check(x, y, yaw, 0.0)[2].sum())
        steers[pace].reset(a)
        bad += drive(a, steers[pace], Pedals(pace if what != "standing" else 0.35), 4.0 if what != "standing" else 8.0)[2]
        x, y, _, _, yaw, *_ = a.vehicle.state.tolist()
        _, e, i = ref.project(x, y)
        back += a.outcome != "wall" and abs(e) < 0.2 and abs(wrap(yaw - ref.psi[i])) < 0.35
        wall += a.outcome == "wall"
    return f"{STEERS[name]:30s} {what:9s} back on the line {back / n:4.0%}   wall {wall / n:4.0%}   no solution {bad} times"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workers", type=int, default=6)
    o = p.parse_args()
    with multiprocessing.get_context("spawn").Pool(o.workers) as pool:
        for r in pool.imap(one, [(n, w) for part in (PACES, TROUBLE) for w in part for n in STEERS]):
            print(r, flush=True)


if __name__ == "__main__":
    main()
