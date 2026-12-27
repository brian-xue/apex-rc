"""One run of one car, by the rules of the game. People and controllers go through the same code.

    a = Attempt(course, event)
    while a.outcome is None:
        a.tick(steer, accel)

``outcome``: finished, wall, fault (the simulation broke), gave_up (an AI that no longer gets anywhere). ``valid``: may the lap count?
"""

from __future__ import annotations

import math

from ..adapters.pilot import lines
from ..simulation.surfaces import mix
from ..simulation.vehicle import DT, Vehicle, slip_angles
from .course import Course
from .event import Event
from .recording import FALLBACK, ON_ROUTE, REVERSE, VALID, Recording
from .timing import LapTimer

OFF_TRACK, MISSED_GATE, SUSPENDED = "off_track", "missed_checkpoint", "suspended"


class Attempt:
    def __init__(self, course: Course, event: Event, endless: bool = False):
        """``endless``: practice. The finish line starts the next lap and the next recording; of the laps before, the fastest valid one is kept."""
        self.course, self.event, self.endless = course, event, endless
        self.vehicle = Vehicle(event.grip)
        self.start = lines.start_state(event.track, event.direction, event.grip)
        self.timer = LapTimer(course)
        self.reset()

    def reset(self):
        self.vehicle.reset(self.start.state)
        x, y, _, _, yaw, _, _ = self.start.state
        self.timer.reset(x, y)
        self.k = 0  # ticks since GO
        self.lap, self.lap_start = 1, 0.0  # start of this lap [s]
        self.outcome: str | None = None
        self.valid, self.invalid_reason, self.invalid_at = True, None, None
        self.lap_time: float | None = None
        self.laps: list[dict] = []
        self.splits: list[float] = []  # [s] since the start of the lap, at the end of each sector
        self.events: list[dict] = []  # since the last call of take_events
        self.recording, self.best_lap = Recording(), None  # (lap, recording, time from its first row to the line [s])
        self.offset = 0.0
        self.under = self.course.under(x, y, math.cos(yaw), math.sin(yaw))
        self.tires_in = 4
        self.wrong_way = False

    @property
    def t(self) -> float:
        return self.k * DT

    # ------------------------------------------------------------------ driving
    def tick(self, steer: float, accel: float, reverse: bool = False, ok: bool = True):
        """10 ms. A wall comes before an invalid lap, and that before a finish."""
        car, x = self.vehicle, self.vehicle.state
        self._record(steer, accel, reverse, ok)
        grip, resistance = mix(self.under, x[3])
        y = car.step(steer, accel, reverse, grip, resistance)
        t0, self.k = self.t, self.k + 1
        if not all(map(math.isfinite, y)):
            car.state = x
            return self._end("fault")
        px, py, delta, speed, yaw, _, slip = y.tolist()
        off, wall, tires = self.course.geometry.check(px, py, yaw, delta)
        self.tires_in = int(tires.sum())
        self.under = self.course.under(px, py, math.cos(yaw), math.sin(yaw))
        if wall:
            return self._end("wall")
        if off:
            self.invalidate(OFF_TRACK)
        passed = self.timer.step(float(x[0]), float(x[1]), px, py, t0, DT, not off)
        if self.timer.missed:
            self.invalidate(MISSED_GATE)
        self.wrong_way = self.timer.wrong_way(px, py, speed, yaw + slip)
        if passed is not None and passed.gate in self.course.splits:
            self._sector(passed)

    def invalidate(self, reason: str):
        if self.valid:
            self.valid, self.invalid_reason, self.invalid_at = False, reason, self.k
            self._event("invalid", reason=reason)

    def _sector(self, passed):
        t = passed.time - self.lap_start
        self.splits.append(t)
        self._event("split", sector=len(self.splits), time=t)
        if passed.gate < len(self.course.gates) - 1:
            return
        self.lap_time = t
        self.laps.append(dict(lap=self.lap, time=t, valid=self.valid, reason=self.invalid_reason, splits=self.splits))
        if not self.endless:
            return self._end("finished")
        self._event("lap", **self.laps[-1])
        self._record(0.0, 0.0, False, True)
        if self.valid and self.recording.complete and (self.best_lap is None or t < self.best_lap[0]["time"]):
            self.best_lap = self.laps[-1], self.recording, self.offset
        self.recording, self.offset = Recording(), passed.time - self.t
        self.lap, self.lap_start, self.splits = self.lap + 1, passed.time, []
        self.valid, self.invalid_reason, self.invalid_at = True, None, None
        self.timer.again()

    def give_up(self):
        self._end("gave_up")

    def _end(self, outcome: str):
        self._record(0.0, 0.0, False, True)
        self.outcome = outcome
        self._event("end", outcome=outcome, valid=self.valid, reason=self.invalid_reason, time=self.lap_time, splits=self.splits)

    # ------------------------------------------------------------------ what others see
    def _event(self, name: str, **k):
        self.events.append(dict(event=name, tick=self.k, **k))

    def take_events(self) -> list[dict]:
        out, self.events = self.events, []
        return out

    def _record(self, steer, accel, reverse, ok):
        x, y, delta, v, yaw, r, slip = self.vehicle.state.tolist()
        u = self.under
        flags = VALID * self.valid + ON_ROUTE * self.timer.on_route + REVERSE * reverse + FALLBACK * (not ok)
        self.recording.add((x, y, yaw, delta, v, slip, r, self.vehicle.accel, self.timer.progress, u[0] | u[1] << 2 | u[2] << 4 | u[3] << 6,
                            self.tires_in, flags, steer, accel))

    def view(self) -> dict:
        """The car and its lap now, for the picture and the sound."""
        x, y, delta, v, yaw, r, slip = self.vehicle.state.tolist()
        front, rear = slip_angles(v * math.cos(slip), v * math.sin(slip), r, delta, self.vehicle.params(1.0))
        return dict(x=round(x, 4), y=round(y, 4), yaw=round(yaw, 5), delta=round(delta, 4), v_mps=round(v, 3), slip=round(slip, 4), yaw_rate=round(r, 3),
                    accel=round(self.vehicle.accel, 2), slip_front=round(front, 3), slip_rear=round(rear, 3), under=self.under, tires_in=self.tires_in,
                    station_m=round(self.timer.progress, 2), sector=self.timer.sector + 1, valid=self.valid, wrong_way=self.wrong_way, lap=self.lap,
                    lap_start=self.lap_start)

    def kept(self) -> tuple[dict, Recording]:
        """What to save: the run, or the fastest lap of a practice."""
        if self.best_lap is None:
            return dict(self.summary(), offset=self.offset), self.recording
        lap, recording, offset = self.best_lap
        return dict(outcome="finished", valid=True, reason=None, lap_time=lap["time"], splits=lap["splits"], ticks=recording.n - 1, complete=True, offset=offset, lap=lap["lap"],
                    ended=self.outcome), recording

    def summary(self) -> dict:
        return dict(outcome=self.outcome, valid=self.valid, reason=self.invalid_reason, lap_time=self.lap_time, splits=self.splits, ticks=self.k,
                    complete=self.recording.complete)
