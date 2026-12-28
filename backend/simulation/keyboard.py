"""How keys become steering and pedals. A key is only on or off, so time has to say how much of it is meant.

Used for keys alone: sticks, mouse, transmitters and the AI never come here. There is one ramp, the one ``Controls`` always had; these settings
change its speed. Everything counts in ticks of the simulation, so neither the screen nor the connection has a say.

The unit is full lock (or a full pedal) per second. ``web/src/keyboard.ts`` is the same in the browser, for the preview in the settings;
``web/src/keyboard.fixture.json`` holds both to the same numbers.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from .clock import DT

BUILD, RETURN = 4.0, 7.0  # simcade: while a key is held, and back to the middle
SERVO = 7.64  # simulation: as fast as the steering servo turns the wheels, so 100 % is the same as no ramp at all
PEDAL = 4.0
FIRST, LAST, GROW = 0.35, 1.65, 0.25  # progressive: share of the ramp's speed at the first moment and after ``GROW`` seconds. At ``GROW`` the wheel is where the even ramp has it
BRAKE_FIRST, BRAKE_FULL = 0.5, 0.15  # progressive brake: at once, and [s] until all of it
LIMITS = dict(steering=(0.2, 2.0), release=(0.5, 2.0), throttle=(0.2, 2.0))
BRAKES = ("immediate", "progressive")


@dataclass(frozen=True)
class Keyboard:
    """1.0 is the game as it was before there was a choice."""

    preset: str = "standard"  # only a name, for the history
    steering: float = 1.0  # how fast the steering builds up. Full lock is always reached
    release: float = 1.0  # how fast it goes back
    throttle: float = 1.0
    brake: str = "immediate"
    progressive: bool = False  # begins gently and gets faster while the key is held

    def __post_init__(self):
        for k, (lo, hi) in LIMITS.items():
            if not lo <= getattr(self, k) <= hi:
                raise ValueError(f"{k} must be between {lo:g} and {hi:g}, got {getattr(self, k):g}")
        if self.brake not in BRAKES:
            raise ValueError(f"unknown brake response {self.brake!r}")

    def described(self) -> dict:
        return asdict(self)

    def steer_rate(self, steer: float, target: float, held: int, smooth: bool) -> float:
        """How fast the steering may move now. ``held``: ticks since this key went down. ``smooth``: simcade. Infinite: at once."""
        if target == 0.0:
            return RETURN * self.release if smooth else _servo(self.release)
        if target * steer < 0.0:  # the other way: never slower than it was, whatever is chosen
            return RETURN * max(1.0, self.release, self.steering) if smooth else math.inf
        if abs(target) < abs(steer):  # simcade gives less lock as the car gets faster: that limit does not wait for slow keys
            return BUILD * max(1.0, self.steering) if smooth else math.inf
        if not self.progressive:
            return BUILD * self.steering if smooth else _servo(self.steering)
        return (BUILD if smooth else SERVO) * self.steering * (FIRST + (LAST - FIRST) * min(1.0, held * DT / GROW))

    def ramps(self, smooth: bool) -> bool:
        """Is there a ramp from the middle that every tap has to begin anew? The quick way back ends there, so that it never adds to a tap to the other
        side. Only the standard goes on through the middle, as it always did."""
        return self.progressive or (self.steering != 1.0 or self.release != 1.0 if smooth else self.steering < 1.0)

    def throttle_rate(self, smooth: bool) -> float:
        if smooth:
            return PEDAL * self.throttle
        return math.inf if self.throttle >= 1.0 else PEDAL * self.throttle / (1.0 - self.throttle)  # adds as much time as in simcade

    def braked(self, want: float, brake: float) -> float:
        """The brake after one more tick. ``brake``: it was."""
        if self.brake == "immediate" or want == 0.0:
            return want
        return min(want, max(brake + (1.0 - BRAKE_FIRST) / BRAKE_FULL * DT, BRAKE_FIRST))


def _servo(share: float) -> float:
    return math.inf if share >= 1.0 else SERVO * share


STANDARD = Keyboard()
PRESETS = {k: Keyboard(k, *v) for k, v in dict(
    beginner=(0.4, 1.2, 0.6, "immediate", True),
    smooth=(0.65, 1.0, 0.8, "immediate", True),
    standard=(1.0, 1.0, 1.0, "immediate", False),
    aggressive=(1.5, 1.4, 1.5, "immediate", True),  # with an even ramp a tap at speed is too much for anyone but the quickest
).items()}
