"""Where things are. Nothing is ever written into vendor/."""

from __future__ import annotations

import os
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
RACING = REPO / "vendor/racing"
TRACKS = REPO / "tracks"
MAPS = pathlib.Path.home() / ".gymkhana/maps"  # Gym-Khana looks for its maps here and nowhere else


def data_dir() -> pathlib.Path:
    """Policies, recordings and the database. CAR_GAME_HOME moves it, for tests and for a second installation."""
    d = pathlib.Path(os.environ.get("CAR_GAME_HOME") or REPO / "var")
    d.mkdir(parents=True, exist_ok=True)
    return d
