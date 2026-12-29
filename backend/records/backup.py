"""All laps in one file. To restore it, stop the game and unpack it into an empty data folder (``var/`` or CAR_GAME_HOME)."""

from __future__ import annotations

import pathlib
import sqlite3
import tarfile
import tempfile
from typing import BinaryIO

from ..paths import data_dir

FOLDERS = ("replays", "ghosts", "courses", "controllers")  # the last three can be made again, but replays refer to them


def write(out: BinaryIO):
    """The database first: a lap that is saved in between is missing in it, and its file is one too many. The other way round, a lap would have no recording."""
    home = data_dir()
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(fileobj=out, mode="w|gz") as tar:
        copy = pathlib.Path(tmp) / "records.sqlite"
        with sqlite3.connect(f"file:{home / 'records.sqlite'}?mode=ro", uri=True) as here, sqlite3.connect(copy) as there:
            here.backup(there)
        there.close()
        here.close()
        tar.add(copy, "records.sqlite")
        for folder in FOLDERS:
            for f in sorted((home / folder).glob("[!.]*")):
                try:
                    tar.add(f, f"{folder}/{f.name}", recursive=False)
                except FileNotFoundError:
                    pass  # an old recording that was removed meanwhile
