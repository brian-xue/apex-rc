"""What a page may ask for. Everything else is refused before it reaches the simulation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DriverOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    controller: str = "slip-mpc"
    seed: int | None = None
    line: str = "L0"
    v_cap: float = 8.4
    a_acc: float = 4.0
    a_dec: float = 4.0
    a_lat: float = 4.93906
    weights: dict[str, float] | None = None


class Opponent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: str | None = None
    driver: DriverOrder | None = None
    replay: str | None = Field(None, pattern="^[0-9a-f]{16}$")


class Assist(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["off", "speed", "steering", "coach"] = "off"
    pace: float = Field(0.6, ge=0.5, le=1.0)
    guides: list[Literal["line", "speed", "steering", "cues", "sound"]] = Field(default_factory=lambda: ["line", "speed", "steering", "cues", "sound"], max_length=10)


class Keyboard(BaseModel):
    """What the keys do, see simulation/keyboard.py. 1 is the standard."""

    model_config = ConfigDict(extra="forbid")
    preset: Literal["beginner", "smooth", "standard", "aggressive", "custom"] = "standard"
    steering: float = Field(1.0, ge=0.2, le=2.0)
    release: float = Field(1.0, ge=0.5, le=2.0)
    throttle: float = Field(1.0, ge=0.2, le=2.0)
    brake: Literal["immediate", "progressive"] = "immediate"
    progressive: bool = False


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["race", "practice", "personal", "watch"] = "race"
    track: str = "Austin"
    direction: Literal["forward", "reverse"] = "forward"
    grip: float = Field(1.0, ge=0.4, le=1.2)
    handling: Literal["simulation", "simcade"] = "simulation"
    power: float = Field(0.5, ge=0.3, le=0.9)  # share of the grip that a full pedal asks for
    keyboard: Keyboard = Field(default_factory=Keyboard)
    device: str = Field("", max_length=120)  # what the player steers with, for the history
    assist: Assist = Field(default_factory=Assist)
    opponent: Opponent | None = None
