"""From what the driver wants to what the car is told. Keyboard, gamepad, mouse and transmitter go the same way; only the speed at which a key takes
effect can be chosen (``keyboard.py``).

Simulation: the wheel angle and the pedals go straight to the car. A full pedal asks for a fixed share of the grip on this road, as if motor
and brakes had been set up for it. Braking takes load off the rear axle: at 8 m/s a yaw error grows with a time constant of 1 s at 5 m/s^2,
but of 0.25 s at 7 m/s^2, which nobody can catch. The player may ask for more. Simcade: the steering ramps up and gives less lock at speed, the pedals leave the grip that cornering needs,
and a slide is caught. Neither changes the car.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .keyboard import BUILD, PEDAL, RETURN, STANDARD, Keyboard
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
    """``steer``: -1 right to 1 left. ``throttle``, ``brake``: 0 to 1. ``keys``: which of them come from keys: s, t, b."""

    steer: float = 0.0
    throttle: float = 0.0
    brake: float = 0.0
    reverse: bool = False
    keys: str = ""

    @classmethod
    def of(cls, m: dict) -> Intent:
        def number(name, lo):
            v = m.get(name, 0.0)
            if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
                raise ValueError(f"{name} must be a number")
            return min(max(float(v), lo), 1.0)

        return cls(number("steer", -1.0), number("throttle", 0.0), number("brake", 0.0), m.get("gear") == "R", "".join(k for k in "stb" if k in str(m.get("keys", ""))))


def strongest(intents: list[Intent], held: Intent | None = None) -> Intent:
    """What counts for this tick, from all that has arrived since the last one. ``held``: how things stood then.

    The newest, but a key that was pressed and released in between still counts for one tick. Only changes count as pressed: the page also repeats
    what is held, and such a repeat, followed by the release, must not make the press a tick longer."""

    def one(name: str) -> Intent:
        last, most = getattr(held or Intent(), name), None
        for i in intents:
            v = getattr(i, name)
            if v != last and (most is None or abs(v) > abs(getattr(most, name))):
                most = i
            last = v
        return most or intents[-1]

    steer, throttle, brake = one("steer"), one("throttle"), one("brake")
    keys = "".join(k for k, i in zip("stb", (steer, throttle, brake)) if k in i.keys)
    return Intent(steer.steer, throttle.throttle, brake.brake, intents[-1].reverse, keys)


class Controls:
    def __init__(self, handling: str, accel_max: float, grip: float, wheelbase: float, power: float = POWER, keyboard: Keyboard = STANDARD):
        self.smooth = handling == "simcade"
        self.grip, self.wheelbase = grip * 1.0489 * G, wheelbase  # [m/s^2] what the tires hold
        self.accel_max = min(accel_max, power * self.grip)
        self.keyboard = keyboard
        self.reset()

    def reset(self, steer: float = 0.0):
        self.steer, self.throttle, self.brake, self.reverse = steer / STEER_MAX, 0.0, 0.0, False
        self.let_go()

    def let_go(self):
        """No key is down, as far as the next tick is concerned: a key that is still held starts anew. The wheels stay where they are."""
        self.side, self.held, self.brake = 0, 0, 0.0  # side: of the key that is down
        self.anew = True  # the throttle, too, if it is a key: a trigger is where it is

    def __call__(self, want: Intent, speed: float, slip: float, yaw_rate: float = 0.0, wheel: float | None = None) -> tuple[float, float, bool]:
        """(wheel angle, acceleration, reverse) for one tick. ``wheel`` [rad]: the assistant steers, the pedals are still the player's."""
        rolling_back = speed > 0.05 and abs(slip) > math.pi / 2
        if want.reverse != self.reverse and (speed < REVERSE_BELOW or (want.reverse and rolling_back)):
            self.reverse = want.reverse
        side = 0 if wheel is not None or "s" not in want.keys else int(want.steer > 0.0) - int(want.steer < 0.0)
        self.side, self.held = side, self.held + 1 if side == self.side else 0
        if self.anew and "t" in want.keys:
            self.throttle = 0.0
        self.anew = False
        self.brake = self.keyboard.braked(want.brake, self.brake) if "b" in want.keys else want.brake
        if self.smooth:
            steer, throttle, brake = self._smooth(want, speed, slip, yaw_rate, wheel)
        else:
            steer, throttle, brake = self._straight(want, wheel), self.throttle, self.brake
        if want.brake > 0.0:
            accel = -brake * self.accel_max
        elif throttle > 0.0:
            accel = throttle * (REVERSE_ACCEL if self.reverse else self.accel_max)
        else:
            accel = -COAST
        return round(steer * STEER_MAX, 6), round(accel, 5), self.reverse and accel > 0.0  # rounded as they are recorded

    def _straight(self, want: Intent, wheel: float | None) -> float:
        """Simulation: as it comes, unless the player has chosen slower keys."""
        self.throttle = min(want.throttle, self.throttle + self.keyboard.throttle_rate(False) * DT) if "t" in want.keys else want.throttle
        if wheel is not None or "s" not in want.keys:
            self.steer = want.steer if wheel is None else wheel / STEER_MAX
        else:
            self.steer = self._keyed(want.steer)
        return self.steer

    def _keyed(self, target: float) -> float:
        """The steering one tick later, with a key."""
        most, d = self.keyboard.steer_rate(self.steer, target, self.held, self.smooth) * DT, target - self.steer
        if target * self.steer < 0.0 and most > abs(self.steer) and self.keyboard.ramps(self.smooth):
            return 0.0  # through the middle: from there on it builds up as from rest, so that every tap is the same
        return target if abs(d) <= most and not self.smooth else self.steer + min(max(d, -most), most)

    def _smooth(self, want: Intent, speed: float, slip: float, yaw_rate: float, wheel: float | None) -> tuple[float, float, float]:
        forward = abs(slip) < 1.2
        if wheel is None:
            steer = self._turn(want, speed, slip, yaw_rate, forward)
        else:
            steer = self.steer = wheel / STEER_MAX
        cornering = min(1.0, speed**2 * abs(math.tan(self.steer * STEER_MAX)) / self.wheelbase / self.grip) if forward else 0.0
        spare = math.sqrt(1.0 - 0.95 * cornering**2)
        if forward and speed > 2.0:
            spare *= max(0.2, 1.0 - max(0.0, abs(slip) - SLIDE) / 0.2)
        self.throttle = min(want.throttle * spare, self.throttle + (self.keyboard.throttle_rate(True) if "t" in want.keys else PEDAL) * DT) if want.throttle > 0.0 else 0.0
        return steer, self.throttle, self.brake * max(spare, 0.25)

    def _turn(self, want: Intent, speed: float, slip: float, yaw_rate: float, forward: bool) -> float:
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
        target = want.steer * lock
        if "s" in want.keys:
            self.steer = self._keyed(target)
        else:
            fast = RETURN if target == 0.0 or target * self.steer < 0.0 else BUILD  # [1/s] back to the middle is quicker
            self.steer += min(max(target - self.steer, -fast * DT), fast * DT)
        return min(max(self.steer + help_, -1.0), 1.0)
