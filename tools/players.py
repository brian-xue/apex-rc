"""Made-up players, to try the driving help without a person: late, with nothing but keys, and not always looking at the right spot.

They are no better than their numbers. Without help, ``KINDS`` crash about as early as a person in the first laps, which is what they were set up for.
"""

from __future__ import annotations

import collections
import math

import numpy as np

from backend.simulation.vehicle import STEER_MAX

KINDS = dict(  # late, hold [ticks], dead [rad], look [s], wobble [m]
    quick=dict(late=10, hold=4, dead=0.04, look=0.30, wobble=0.04),
    normal=dict(late=17, hold=6, dead=0.06, look=0.30, wobble=0.10),
    slow=dict(late=24, hold=6, dead=0.06, look=0.36, wobble=0.12),
    clumsy=dict(late=28, hold=9, dead=0.08, look=0.40, wobble=0.18),
)


class Tapping:
    """Left, right, nothing: taps or holds a key until the wheels stand about right on average. No press or pause is shorter than ``hold`` ticks."""

    def __init__(self, hold: int, dead: float):
        self.hold, self.dead, self.key, self.held, self.sum = hold, dead, 0, 0, 0.0

    def __call__(self, want: float, wheel: float, v: float) -> float:
        turn = want - wheel
        self.sum = max(-0.15, min(0.15, self.sum * 0.985 + turn * 0.03))
        d, dead = turn + self.sum, self.dead * min(1.0, (4.5 / max(v, 0.1)) ** 1.5)  # at speed, small angles are seen, too
        key = 1 if d > dead else -1 if d < -dead else 0
        self.held += 1
        if key != self.key and self.held >= self.hold:
            self.key, self.held = key, 0
        return float(self.key)


def stick(want: float, v: float, controls) -> float:
    """Where a stick has to be for this wheel angle: Simcade gives less lock at speed."""
    lock = min(1.0, (math.atan(controls.wheelbase * controls.grip / v**2) + 0.15) / STEER_MAX) if controls.smooth and v > 2 else 1.0
    return max(-1.0, min(1.0, want / STEER_MAX / lock))


class Steerer:
    """Knows the way. Sees the car ``late`` ticks behind and knows roughly where that leads, aims at the line ahead, but up to ``wobble`` metres beside it.
    ``keys``: taps; otherwise a stick."""

    def __init__(self, line, seed=0, late=17, hold=6, dead=0.06, look=0.3, wobble=0.1, keys=True):
        self.line, self.late, self.wobble, self.keys = line, late, wobble, Tapping(hold, dead) if keys else None
        self.look = look if keys else max(look, 0.5)  # a stick is moved more calmly
        self.seen, self.rng, self.off, self.i = collections.deque(), np.random.default_rng(seed), 0.0, None

    def __call__(self, a, help_) -> float:
        x, y, delta, v, yaw, r, slip = a.vehicle.state.tolist()
        self.seen.append((x, y, v, yaw, r, slip))
        if len(self.seen) <= self.late:
            return 0.0
        x, y, v, yaw, r, slip = self.seen.popleft()
        t = self.late * 0.01
        course = yaw + slip + 0.5 * r * t
        x, y, yaw = x + v * t * math.cos(course), y + v * t * math.sin(course), yaw + r * t
        self.off += -self.off * 0.01 + self.wobble * math.sqrt(0.02) * self.rng.normal()
        s, e, self.i = self.line.project(x, y, self.i)
        if abs(e) > 3.0:
            s, e, self.i = self.line.project(x, y)
        ahead = 0.5 + self.look * v
        px, py, way = self.line.pose_at(s + ahead)
        angle = math.remainder(math.atan2(py + self.off * math.cos(way) - y, px - self.off * math.sin(way) - x) - yaw, 2 * math.pi)
        bend = 2 * math.sin(angle) / ahead
        want = math.atan(0.33 * bend) + 0.005 * v * v * bend if abs(angle) < 1.57 else math.copysign(STEER_MAX, angle)  # more when the car runs wide
        want = max(-STEER_MAX, min(STEER_MAX, want))
        return self.keys(want, delta, v) if self.keys else stick(want, v, help_.controls)


class Follower:
    """Does not know the way: brings the wheels to where the hint on the screen is, seen ``late`` ticks behind. ``keys``: taps; otherwise a stick."""

    def __init__(self, late=15, keys=True):
        self.late, self.keys, self.seen = late, Tapping(5, 0.05) if keys else None, collections.deque()

    def __call__(self, a, help_) -> float:
        self.seen.append(help_.advisor.advice.hint)
        if len(self.seen) <= self.late:
            return 0.0
        want, v = self.seen.popleft(), float(a.vehicle.state[3])
        return self.keys(want, float(a.vehicle.state[2]), v) if self.keys else stick(want, v, help_.controls)


class Feet:
    """Two keys for the pedals, after the advice on the screen, ``late`` ticks behind. ``over``: drives this much faster than advised."""

    def __init__(self, late=20, over=1.0, hold=8):
        self.late, self.over, self.hold, self.seen, self.now, self.held = late, over, hold, collections.deque(), (0.0, 0.0), 0

    def __call__(self, a, help_) -> tuple[float, float]:
        z, v = help_.advisor.advice, float(a.vehicle.state[3])
        self.held += 1
        self.seen.append((z.speed * self.over, z.action))
        if len(self.seen) <= self.late:
            return self.now
        speed, action = self.seen.popleft()
        e = speed - v
        brakes, goes = e < -0.5 or (action == "brake" and e < 0.2 and self.over == 1.0), e > 0.3 and (action in ("go", "hold") or e > 1.0)
        do = (0.0, 1.0) if brakes else (1.0, 0.0) if goes else (0.0, 0.0)
        if do != self.now and self.held >= self.hold:
            self.now, self.held = do, 0
        return self.now


class OwnFeet:
    """The pedals without any help: drives ``pace`` times the plan at 100 %, and misjudges that."""

    def __init__(self, plan, pace: float, seed=0, late=20):
        self.plan, self.pace, self.late, self.rng, self.seen, self.wrong, self.i = plan, pace, late, np.random.default_rng(seed), collections.deque(), 0.0, None

    def __call__(self, a, help_) -> tuple[float, float]:
        x, y, _, v, *_ = a.vehicle.state.tolist()
        self.wrong += -self.wrong * 0.01 + 0.15 * math.sqrt(0.02) * self.rng.normal()
        s, _, self.i = self.plan.ref.project(x, y, self.i)
        self.seen.append(self.plan.envelope[int(self.plan.ref.idx(s + 0.3 * v))] * self.pace * (1 + self.wrong) - v)
        if len(self.seen) <= self.late:
            return 0.0, 0.0
        e = self.seen.popleft()
        return (1.0, 0.0) if e > 0.3 else (0.0, 1.0) if e < -0.5 else (0.0, 0.0)


def ride(event, help_=None, handling="simcade", steer=None, pedals=None, limit_s=300.0, power=0.5, watch=None, attempt=None, keyboard=None):
    """One attempt through the player's controls, in this process and much faster than real time. ``help_``: a ``Help``, or ``None`` for no help.
    -> (attempt, assistant)"""
    from backend.assist.assistant import Assistant
    from backend.race.attempt import Attempt
    from backend.race.course import load
    from backend.simulation.controls import Controls, Intent
    from backend.simulation.keyboard import STANDARD

    a = attempt or Attempt(load(event.track, event.direction), event)
    p = a.vehicle.params(1.0)
    controls = Controls(handling, p["a_max"], event.grip, p["lf"] + p["lr"], power, keyboard or STANDARD)
    controls.reset(float(a.vehicle.state[2]))
    h = Assistant.at(event, help_, controls) if help_ else None
    if h:
        h.reset(a)
    end = a.t + limit_s
    while a.outcome is None and a.t < end:
        throttle, brake = pedals(a, h) if pedals else (0.0, 0.0)
        want = Intent(steer(a, h) if steer else 0.0, throttle, brake, False, "stb" if keyboard or getattr(steer, "keys", None) else "")
        if h:
            a.tick(*h.drive(want, a))
        else:
            a.tick(*controls(want, *(float(a.vehicle.state[i]) for i in (3, 6, 5))))
        if watch:
            watch(a, h)
    return a, h
