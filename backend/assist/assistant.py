"""Who holds the wheel and who the pedals, tick by tick.

    Auto Speed      the AI has the pedals, the player steers
    Auto Steering   the AI steers, the player has the pedals
    Driving Coach   the player has both, the AI only talks

Whatever the AI commands goes the same way as the player's commands: through the limits of motor and brakes, the steering servo and its delay.
Off is not here. Without help there is no assistant, and the player's controls go straight to the car.

The AI gives back what it cannot use: after a spin, in front of a wall, and when the car looks the wrong way, it brakes to a standstill, and then
the pedals are the player's until the car can go on along the road. In reverse gear they are the player's at once. While the car hardly moves or
looks the wrong way, the player's steering counts before the AI's. If the AI fails, the player has everything.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from ..simulation.controls import COAST, Controls, Intent
from ..simulation.vehicle import DT, STEER_MAX
from . import advisor
from .advisor import BRAKE, EVERY, GO, PACE, Advisor, Plan

OFF, SPEED, STEERING, COACH = MODES = ("off", "speed", "steering", "coach")
GUIDES = ("line", "speed", "steering", "cues", "sound")  # what the client may show
YOU, AI = "you", "ai"
JERK = 45.0  # [m/s^3] how fast the AI moves the pedals
FINE = 20  # ticks in which the car has to stay drivable, in forward gear, before the AI takes the pedals back


@dataclass(frozen=True)
class Help:
    """The player's choice."""

    mode: str = OFF
    pace: float = 0.6
    guides: tuple[str, ...] = GUIDES

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError(f"unknown help {self.mode!r}; choose from {', '.join(MODES)}")
        object.__setattr__(self, "pace", round(float(self.pace), 2))
        if not PACE[0] <= self.pace <= PACE[1]:
            raise ValueError(f"pace must be between {PACE[0]:g} and {PACE[1]:g}, got {self.pace:g}")
        object.__setattr__(self, "guides", tuple(g for g in GUIDES if g in self.guides))

    def identity(self) -> dict:
        """What separates the records: the kind of help, and with Auto Speed the pace, because there the AI drives it. Other settings do not count."""
        kind = dict(mode=self.mode, version=advisor.VERSION)
        return dict(kind, pace=self.pace) if self.mode == SPEED else kind

    def described(self) -> dict:
        """What a recording keeps. ``None`` stands for no help at all."""
        return dict(mode=self.mode, pace=self.pace, guides=list(self.guides), line=advisor.LINE, version=advisor.VERSION)


class Assistant:
    """``controls``: the player's own. They stay in use for everything the player still does."""

    @classmethod
    def at(cls, event, help_: Help, controls: Controls) -> Assistant:
        return cls(help_, Plan(event.track, event.direction, event.grip, help_.pace, None if help_.mode == SPEED else controls.accel_max), controls)

    def __init__(self, help_: Help, plan: Plan, controls: Controls):
        self.help, self.controls, self.advisor = help_, controls, Advisor(plan, pedals=help_.mode == SPEED)
        self.reset()

    def reset(self, a=None):
        """``a``: the attempt at its start. With it there is advice before the car moves."""
        self.advisor.reset()
        self.failed: str | None = None
        self.steering = AI if self.help.mode == STEERING else YOU
        self.pedals = AI if self.help.mode == SPEED else YOU
        self.wheel: float | None = None  # last steering command of the AI [rad]
        self.accel = 0.0  # last pedal command of the AI [m/s^2]
        self.fine = 0  # ticks since the car is in a state the AI can drive, in forward gear
        self.shown: dict = {}
        if a is not None:
            self.look(a)

    # ------------------------------------------------------------------
    def drive(self, want: Intent, a) -> tuple[float, float, bool]:
        """(wheel angle, acceleration, reverse) for one tick of the attempt ``a``."""
        x = a.vehicle.state
        v, yaw_rate, slip = float(x[3]), float(x[5]), float(x[6])
        if a.k % EVERY == 0:
            self.look(a)
        if self.failed or self.help.mode == COACH:
            return self.controls(want, v, slip, yaw_rate)
        return (self._auto_speed if self.help.mode == SPEED else self._auto_steering)(want, v, slip, yaw_rate)

    def look(self, a):
        """New advice. Whatever goes wrong here, the car must stay in somebody's hands."""
        if self.failed:
            return
        try:
            steers = self.help.mode == STEERING and self.steering == AI
            z = self.advisor.update(a.vehicle.state.tolist(), a.under, a.tires_in, (int(a.timer.i), float(a.timer.offset)), self.wheel if steers else None)
            if not (math.isfinite(z.steer) and math.isfinite(z.accel) and math.isfinite(z.speed) and math.isfinite(z.hint)):
                raise ValueError("no finite advice")
            self.shown = self._shown(z)
        except Exception as e:  # noqa: BLE001
            self.failed, self.steering, self.pedals, self.shown = f"{type(e).__name__}: {e}", YOU, YOU, {}

    # ------------------------------------------------------------------ the AI has the pedals
    def _auto_speed(self, want, v, slip, yaw_rate):
        z = self.advisor.advice
        drivable = z.state in ("driving", "off")
        back = want.reverse or self.controls.reverse or v * math.cos(slip) < -0.05  # asked for, in, or still rolling
        self.fine = self.fine + 1 if drivable and not back else 0
        if want.reverse or (not drivable and v < 0.15):
            self.pedals = YOU
        elif self.pedals == YOU and self.fine >= FINE:
            self.pedals, self.accel = AI, 0.0
        if self.pedals == YOU:
            return self.controls(want, v, slip, yaw_rate)
        steer, own, _ = self.controls(replace(want, throttle=0.0, reverse=False), v, slip, yaw_rate)
        self.accel += min(max(z.accel - self.accel, -JERK * DT), JERK * DT)
        accel = min(own, self.accel) if want.brake > 0.0 else self.accel  # a foot on the brake always counts, and the AI never drives against it
        return steer, round(accel, 5), False

    # ------------------------------------------------------------------ the AI has the wheel
    def _auto_steering(self, want, v, slip, yaw_rate):
        z = self.advisor.advice
        manoeuvring = v < 1.0 or z.state in ("lost", "blocked", "backwards")
        if manoeuvring and want.steer != 0.0:  # standing badly, the player may turn the wheel
            self.steering, self.wheel = YOU, None
            return self.controls(want, v, slip, yaw_rate)
        self.steering = AI
        self.wheel = min(max(z.steer, -STEER_MAX), STEER_MAX)
        return self.controls(want, v, slip, yaw_rate, wheel=self.wheel)

    # ------------------------------------------------------------------ what the client shows
    def _part(self, accel: float) -> float:
        """An acceleration as a pedal: -1 full brake, 1 full throttle. A car that only rolls needs none."""
        return 0.0 if -1.25 * COAST < accel < 0.0 else round(min(max(accel / self.controls.accel_max, -1.0), 1.0), 2)

    def _shown(self, z) -> dict:
        c, pedal = z.corner, self._part(z.accel)
        if z.action in (GO, BRAKE):  # a key and a stick are told the same: at least a little of it
            pedal = max(pedal, 0.1) if z.action == GO else min(pedal, -0.1)
        return dict(state=z.state, s=round(z.s, 2), speed=round(z.speed, 2), steer=round(z.hint, 3), pedal=pedal, action=z.action,
                    brake_in=None if z.brake_in is None else round(z.brake_in, 1), zones=[[round(p, 1), round(q, 1), k] for p, q, k in z.zones],
                    corner=None if c is None else dict(distance=round(z.corner_in, 1), side="left" if c.left else "right", kind=c.kind, speed=round(c.speed, 1)))

    def view(self) -> dict:
        """Who has what, the gear that is in, the advice, and with ``ai_pedal`` what the AI does with the pedals."""
        out = dict(self.shown, steering=self.steering, pedals=self.pedals, gear="R" if self.controls.reverse else "F")
        if self.pedals == AI:
            out["ai_pedal"] = self._part(self.accel)
        return dict(out, state="failed") if self.failed else out
