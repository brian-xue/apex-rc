"""Where the car is on its lap, and when it passed each checkpoint.

Position counts along the middle of the road, for every racing line alike. It is a guide only: what a lap needs is a crossing of every
checkpoint, in order and in the driving direction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .course import Course

TOLERANCE = 6.0  # [m] between a gate and where the car should be when it crosses it
BESIDE = 0.15  # [m] beyond the road edge: no tire is left on this part of the road
MISSED = TOLERANCE  # [m] past a gate, back on the road: it can no longer be crossed


@dataclass(frozen=True)
class Crossing:
    gate: int
    time: float  # [s], between two ticks


class LapTimer:
    def __init__(self, course: Course):
        self.course = course

    def reset(self, x: float, y: float):
        """At GO, on the start line."""
        c = self.course
        s, self.offset, self.i = c.center.project(x, y)
        self._s = float(s)
        self.progress = 0.0  # [m] since GO
        self.next = 1  # the gate that has to be crossed next
        self.times: dict[int, float] = {0: 0.0}
        self.missed = False
        self._ticks = 0

    def step(self, x0: float, y0: float, x1: float, y1: float, t0: float, dt: float, on_road: bool) -> Crossing | None:
        """The car moved from (x0, y0) to (x1, y1) in the tick that began at ``t0``. ``on_road``: some tire is on the road."""
        c, L = self.course, self.course.length
        s, self.offset, self.i = c.center.project(x1, y1, self.i)
        self._ticks += 1
        if on_road and abs(self.offset) > c.half_width + BESIDE and self._ticks % 10 == 0:  # on a road, but not on this part of it: a cut
            d, i = c.tree.query((x1, y1))
            if d <= c.half_width and abs((i - self.i + c.center.n / 2) % c.center.n - c.center.n / 2) * c.center.ds > 8.0:
                s, self.offset, self.i = c.center.project(x1, y1, int(i))
        self.progress += (float(s) - self._s + L / 2) % L - L / 2
        self._s = float(s)
        if self.progress < -L / 2:
            self.progress += L
        if self.next == len(c.gates):
            return None  # the lap is over
        crossed = self._cross(x0, y0, x1, y1, t0, dt)
        if crossed is None and on_road and self.progress > c.gates[self.next].s + MISSED:
            self._skip()
        return crossed

    def _cross(self, x0, y0, x1, y1, t0, dt) -> Crossing | None:
        g = self.course.gates[self.next]
        a, b = g.ahead(x0, y0), g.ahead(x1, y1)
        if not a < 0.0 <= b:
            return None
        f = a / (a - b)
        if abs(g.aside(x0 + f * (x1 - x0), y0 + f * (y1 - y0))) > g.half or abs(self.progress - g.s) > TOLERANCE:
            return None
        k, t = self.next, t0 + f * dt
        self.times[k] = t
        self.next += 1
        return Crossing(k, t)

    def _skip(self):
        """A checkpoint was left out. No credit for it; the lap goes on without a chance to count."""
        self.missed = True
        gates = self.course.gates
        while self.next < len(gates) - 1 and gates[self.next].s < self.progress:
            self.next += 1
        if self.progress > gates[-1].s + MISSED:
            self.progress -= self.course.length  # past the finish on the outside: once round again

    def again(self):
        """The next lap begins where this one ended."""
        self.progress -= self.course.length
        self.next, self.times, self.missed = 1, {0: 0.0}, False

    @property
    def on_route(self) -> bool:
        """Is ``progress`` fit for comparison with another car?"""
        g = self.course.gates
        k = min(self.next, len(g) - 1)
        return g[k - 1].s - 1.0 <= self.progress <= g[k].s + 1.0 and abs(self.offset) <= self.course.half_width + 1.0

    @property
    def sector(self) -> int:
        return sum(self.next > k for k in self.course.splits[:-1])

    def wrong_way(self, x: float, y: float, speed: float, course_angle: float) -> bool:
        return speed > 1.0 and math.cos(course_angle - float(self.course.center.psi[self.i])) < -0.3
