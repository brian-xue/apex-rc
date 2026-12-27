"""What the road is made of. Friction and resistance follow from this table, colours and sounds from the names."""

from __future__ import annotations

from dataclasses import dataclass

VERSION = "1"


@dataclass(frozen=True)
class Material:
    name: str
    grip: float  # times the friction of the event
    resistance: float  # [m/s^2] against the motion, all four tires on it
    drag: float  # [1/s] grows with speed


MATERIALS = (
    Material("asphalt", 1.00, 0.0, 0.0),
    Material("curb", 0.92, 0.0, 0.0),
    Material("grass", 0.55, 1.2, 0.18),
    Material("gravel", 0.50, 3.0, 0.45),
)
ASPHALT, CURB, GRASS, GRAVEL = range(4)


def mix(under: list[int], speed: float) -> tuple[float, float]:
    """(grip, resistance) of a car whose four tires stand on ``under``. A single-track car has no left and right: the average counts."""
    m = [MATERIALS[i] for i in under]
    return sum(x.grip for x in m) / 4, sum(x.resistance + x.drag * speed for x in m) / 4
