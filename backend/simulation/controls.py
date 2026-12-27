"""From what the driver wants to what the car is told. The same for keyboard, gamepad, mouse and transmitter.

Simulation: the wheel angle and the pedals go straight to the car. Simcade: the steering ramps up, gives less lock at speed, and the pedals
stop short of the grip that cornering needs. Neither changes the car.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .vehicle import DT, STEER_MAX, G

COAST = 0.8  # [m/s^2] the motor holds the car back when nobody touches the pedals
REVERSE_ACCEL = 4.0
REVERSE_BELOW = 0.6  # [m/s] reverse goes in only when the car is almost at rest


@dataclass
class Intent:
    """``steer``: -1 right to 1 left. ``throttle``, ``brake``: 0 to 1."""

    steer: float = 0.0
    throttle: float = 0.0
    brake: float = 0.0
    reverse: bool = False

    @classmethod
    def of(cls, m: dict) -> Intent:
        def number(name, lo):
            v = m.get(name, 0.0)
            if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
                raise ValueError(f"{name} must be a number")
            return min(max(float(v), lo), 1.0)

        return cls(number("steer", -1.0), number("throttle", 0.0), number("brake", 0.0), m.get("gear") == "R")


def strongest(intents: list[Intent]) -> Intent:
    """A key that was pressed and released between two ticks still counts for one."""
    return Intent(max((i.steer for i in intents), key=abs), max(i.throttle for i in intents), max(i.brake for i in intents), intents[-1].reverse)


class Controls:
    def __init__(self, handling: str, accel_max: float, grip: float, wheelbase: float):
        self.smooth = handling == "simcade"
        self.accel_max, self.grip, self.wheelbase = accel_max, grip * 1.0489 * G, wheelbase
        self.reset()

    def reset(self, steer: float = 0.0):
        self.steer, self.throttle, self.reverse = steer / STEER_MAX, 0.0, False

    def __call__(self, want: Intent, speed: float, slip: float) -> tuple[float, float, bool]:
        """(wheel angle, acceleration, reverse) for one tick."""
        rolling_back = speed > 0.05 and abs(slip) > math.pi / 2
        if want.reverse != self.reverse and (speed < REVERSE_BELOW or (want.reverse and rolling_back)):
            self.reverse = want.reverse
        steer, throttle = want.steer, want.throttle
        if self.smooth:
            steer, throttle = self._smooth(want, speed, slip)
        if want.brake > 0.0:
            accel = -want.brake * self.accel_max
            if self.smooth:
                accel *= 0.75
        elif throttle > 0.0:
            accel = throttle * (REVERSE_ACCEL if self.reverse else self.accel_max)
        else:
            accel = -COAST
        return steer * STEER_MAX, accel, self.reverse and accel > 0.0

    def _smooth(self, want: Intent, speed: float, slip: float) -> tuple[float, float]:
        lock = 1.0
        if speed > 2.0 and abs(slip) < 1.0:  # the wheel angle that uses the grip, and some more to catch a slide
            lock = min(1.0, (math.atan(self.wheelbase * self.grip / speed**2) + 0.10 + abs(slip)) / STEER_MAX)
        target = want.steer * lock
        fast = 7.0 if want.steer == 0.0 or target * self.steer < 0.0 else 4.0  # [1/s] back to the middle is quicker
        self.steer += min(max(target - self.steer, -fast * DT), fast * DT)
        cornering = min(1.0, speed**2 * abs(math.tan(self.steer * STEER_MAX)) / self.wheelbase / self.grip)
        limit = max(0.25, math.sqrt(1.0 - 0.9 * cornering**2)) if speed > 1.5 else 0.6
        limit = min(limit, 0.85 * self.grip / self.accel_max)
        up = 3.0 * DT
        self.throttle = min(want.throttle * limit, self.throttle + up) if want.throttle > 0.0 else 0.0
        return self.steer, self.throttle
