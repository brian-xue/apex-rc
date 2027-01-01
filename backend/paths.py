"""Where things are. Nothing is ever written into vendor/."""

from __future__ import annotations

import os
import pathlib
import re
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
RACING = REPO / "vendor/racing"
TRACKS = REPO / "tracks"
EXPORTED = (RACING / "runtime.json").is_file()
MAPS = RACING / "maps" if EXPORTED else pathlib.Path.home() / ".gymkhana/maps"


def data_dir() -> pathlib.Path:
    """Policies, recordings and the database. CAR_GAME_HOME moves it, for tests and for a second installation."""
    d = pathlib.Path(os.environ.get("CAR_GAME_HOME") or REPO / "var")
    d.mkdir(parents=True, exist_ok=True)
    return d


def asset(kind: str, name: str) -> pathlib.Path:
    """A course, ghost or replay on disk. ``name`` comes from outside: it must be an id, never a path."""
    if kind not in ("courses", "ghosts", "replays") or not re.fullmatch(r"[0-9a-f]{16}", name):
        raise ValueError("no such asset")
    return data_dir() / kind / f"{name}.json.gz"


def write_atomically(path: pathlib.Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise
