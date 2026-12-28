"""From what the driver wants to what the car is told. The same for keyboard, gamepad, mouse and transmitter.

Simulation: the wheel angle and the pedals go straight to the car. A full pedal asks for a fixed share of the grip on this road, as if motor
and brakes had been set up for it. Braking takes load off the rear axle: at 8 m/s a yaw error grows with a time constant of 1 s at 5 m/s^2,
but of 0.25 s at 7 m/s^2, which nobody can catch. The player may ask for more. Simcade: the steering ramps up and gives less lock at speed, the pedals leave the grip that cornering needs,
and a slide is caught. Neither changes the car.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .vehicle import DT, STEER_MAX, G

VERSION = "1"  # part of every record class: raise it when the same input could give another lap
POWER = 0.50  # share of the grip that a full pedal asks for
COAST = 0.8  # [m/s^2] the motor holds the car back when nobody touches the pedals
REVERSE_ACCEL = 4.0
LOCK_MORE = 0.15  # simcade: [rad] more than a steady corner at the limit needs, to turn in
DAMP = 0.04  # simcade: [rad per rad/s] against turning faster than the front wheels ask for
SLIDE, CATCH = 0.12, 1.2  # simcade: [rad] sideslip that counts as a slide, [rad/rad] how firmly the wheels follow it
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
    def __init__(self, handling: str, accel_max: float, grip: float, wheelbase: float, power: float = POWER):
        self.smooth = handling == "simcade"
        self.grip, self.wheelbase = grip * 1.0489 * G, wheelbase  # [m/s^2] what the tires hold
        self.accel_max = min(accel_max, power * self.grip)
        self.reset()

    def reset(self, steer: float = 0.0):
        self.steer, self.throttle, self.reverse = steer / STEER_MAX, 0.0, False

    def __call__(self, want: Intent, speed: float, slip: float, yaw_rate: float = 0.0, wheel: float | None = None) -> tuple[float, float, bool]:
        """(wheel angle, acceleration, reverse) for one tick. ``wheel`` [rad]: the assistant steers, the pedals are still the player's."""
        rolling_back = speed > 0.05 and abs(slip) > math.pi / 2
        if want.reverse != self.reverse and (speed < REVERSE_BELOW or (want.reverse and rolling_back)):
            self.reverse = want.reverse
        steer, throttle, brake = want.steer if wheel is None else wheel / STEER_MAX, want.throttle, want.brake
        if self.smooth:
            steer, throttle, brake = self._smooth(want, speed, slip, yaw_rate, wheel)
        if want.brake > 0.0:
            accel = -brake * self.accel_max
        elif throttle > 0.0:
            accel = throttle * (REVERSE_ACCEL if self.reverse else self.accel_max)
        else:
            accel = -COAST
        return round(steer * STEER_MAX, 6), round(accel, 5), self.reverse and accel > 0.0  # rounded as they are recorded

    def _smooth(self, want: Intent, speed: float, slip: float, yaw_rate: float, wheel: float | None) -> tuple[float, float, float]:
        forward = abs(slip) < 1.2
        if wheel is None:
            steer = self._turn(want.steer, speed, slip, yaw_rate, forward)
        else:
            steer = self.steer = wheel / STEER_MAX
        cornering = min(1.0, speed**2 * abs(math.tan(self.steer * STEER_MAX)) / self.wheelbase / self.grip) if forward else 0.0
        spare = math.sqrt(1.0 - 0.95 * cornering**2)
        if forward and speed > 2.0:
            spare *= max(0.2, 1.0 - max(0.0, abs(slip) - SLIDE) / 0.2)
        self.throttle = min(want.throttle * spare, self.throttle + 4.0 * DT) if want.throttle > 0.0 else 0.0
        return steer, self.throttle, want.brake * max(spare, 0.25)

    def _turn(self, want: float, speed: float, slip: float, yaw_rate: float, forward: bool) -> float:
        """The steering of Simcade: ramps, less lock at speed, and a hand in a slide."""
        lock, help_ = 1.0, 0.0
        if speed > 2.0 and forward:  # the wheel angle that uses the grip, and a little more
            lock = min(1.0, (math.atan(self.wheelbase * self.grip / speed**2) + LOCK_MORE) / STEER_MAX)
            if abs(slip) > SLIDE:  # the rear comes round: steer where the car goes
                help_ = CATCH * (slip - math.copysign(SLIDE, slip)) / STEER_MAX
            asked = speed * math.tan(self.steer * STEER_MAX) / self.wheelbase
            asked = min(max(asked, -self.grip / speed), self.grip / speed)
            if yaw_rate * (yaw_rate - asked) > 0.0:
                help_ -= DAMP * (yaw_rate - asked) / STEER_MAX
        target = want * lock
        fast = 7.0 if want == 0.0 or target * self.steer < 0.0 else 4.0  # [1/s] back to the middle is quicker
        self.steer += min(max(target - self.steer, -fast * DT), fast * DT)
        return min(max(self.steer + help_, -1.0), 1.0)
