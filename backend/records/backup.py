"""All laps in one file. To restore it, stop the game and unpack it into an empty data folder (``var/`` or CAR_GAME_HOME)."""

from __future__ import annotations

import contextlib
import os
import pathlib
import shutil
import sqlite3
import tarfile
import tempfile
import time
from typing import BinaryIO

from ..paths import data_dir

FOLDERS = ("ghosts", "courses", "controllers")  # they can be made again, but laps refer to them
TRIES, PAUSE_S = 10, 0.05


class Inconsistent(RuntimeError):
    """There is a lap in the database whose recording is missing. Nothing has been written."""


def write(out: BinaryIO):
    """Everything as it is at one moment, also while laps are saved and removed. Nothing goes to ``out`` before every recording is in hand."""
    home = data_dir()
    for old in home.glob(".backup-*"):  # one that was cut off by a crash
        with contextlib.suppress(FileNotFoundError):
            if time.time() - old.stat().st_mtime > 86_400:
                shutil.rmtree(old, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=home, prefix=".backup-") as tmp:  # beside the recordings, so that they can be held without copying them
        held = pathlib.Path(tmp)
        replays = hold(home, held)
        with tarfile.open(fileobj=out, mode="w|gz") as tar:
            tar.add(held / "records.sqlite", "records.sqlite")
            for name in replays:
                tar.add(held / name, f"replays/{name}", recursive=False)
            for folder in FOLDERS:
                for f in sorted((home / folder).glob("[!.]*")):
                    with contextlib.suppress(FileNotFoundError):
                        tar.add(f, f"{folder}/{f.name}", recursive=False)


def hold(home: pathlib.Path, held: pathlib.Path) -> list[str]:
    """Copies the database to ``held`` and keeps the recording of every lap in it, whatever the game removes from now on. -> their file names

    A lap is saved recording first and removed recording last. So with the recordings held before the database is copied, one can only be missing if its lap was
    saved and removed again in the meantime. A newer copy no longer has that lap."""
    for k in range(TRIES):
        time.sleep(PAUSE_S if k else 0)
        for f in (home / "replays").glob("[!.]*.json.gz"):
            keep(f, held / f.name)
        with contextlib.closing(sqlite3.connect(f"file:{home / 'records.sqlite'}?mode=ro", uri=True)) as here, contextlib.closing(sqlite3.connect(held / "records.sqlite")) as copy:
            here.backup(copy)
            names = list(dict.fromkeys(f"{r}.json.gz" for (r,) in copy.execute("SELECT replay FROM laps WHERE replay IS NOT NULL ORDER BY id")))
        missing = [n for n in names if not keep(home / "replays" / n, held / n)]
        if not missing:
            return names
    raise Inconsistent(f"No backup was written: the recordings of {len(missing)} laps are missing, for example replays/{missing[0]}. If that stays so, delete these laps in the records, or bring the files back.")


def keep(f: pathlib.Path, to: pathlib.Path) -> bool:
    """Recordings never change, so a second name for the same file is enough. Where the disk cannot do that, a copy."""
    if to.exists():
        return True
    try:
        os.link(f, to)
    except FileNotFoundError:
        return False
    except OSError:
        try:
            shutil.copyfile(f, to)
        except FileNotFoundError:
            return False
    return True
