"""Who computes the AI: the names, the choice of this start, and whether it can work. See docs/backends.md.

Loads nothing of the research code, so the service can ask before it starts the simulation.
"""

from __future__ import annotations

import importlib.util
import os

from .paths import RACING

# By the names of pilot.control; the first one unless the environment says otherwise. They drive the same laps, up to the last digits
BACKENDS = {"mpc": ("fast", "equality", "reference"), "policy": ("numpy", "sb3")}
ENV = {"mpc": "CAR_GAME_MPC", "policy": "CAR_GAME_POLICY"}


def backends() -> dict[str, str]:
    """{"mpc": ..., "policy": ...}: the same for every AI of this process. ``car-game play --mpc equality`` sets it."""
    out = {part: os.environ.get(ENV[part]) or known[0] for part, known in BACKENDS.items()}
    for part, name in out.items():
        if name not in BACKENDS[part]:
            raise ValueError(f"{ENV[part]}={name}: choose from {', '.join(BACKENDS[part])}")
    return out


def need_racing():
    """The research code has to be there, in a version that has these backends."""
    if not (RACING / "pilot/optin.py").is_file():
        raise ValueError(f"vendor/racing is {'too old for this version of the game' if (RACING / 'pilot').is_dir() else 'empty'}. Run: git submodule update --init --depth 1")


def check() -> dict[str, str]:
    """``backends()``, or a ValueError that says what to do. To be called before anything is started with them."""
    need_racing()
    b = backends()
    if b["policy"] == "sb3" and any(importlib.util.find_spec(p) is None for p in ("torch", "stable_baselines3")):
        raise ValueError(f"{ENV['policy']}=sb3 (--policy sb3) needs PyTorch. Run: uv run --group reference car-game setup --reference, "
                         "and then: uv run --group reference car-game play --policy sb3")
    return b
