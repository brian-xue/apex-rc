"""Compatibility probes on synthetic local browser data. Never open the source database for writing."""

import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path as P

from backend.race.event import at_pace
from backend.race.recording import unpack
from backend.race.verify import redrive
from backend.records import backup
from backend.records.export import export
from backend.records.store import SCHEMA, Store


def tmp():
    folder = P(tempfile.mkdtemp(dir=P.cwd(), prefix="compat-"))
    os.environ["CAR_GAME_HOME"] = str(folder)
    return folder


def test(folder):
    target = tmp()
    shutil.copytree(folder, target, dirs_exist_ok=True)
    s = Store()
    history = s.history(100)
    items = []
    for row in history:
        if not row["replay"]:
            continue
        p = target / "replays" / (row["replay"] + ".json.gz")
        payload = p.read_bytes()
        t, m = unpack(payload)
        chk = redrive(t, m)
        assert chk["same"]
        if m.get("course"):
            assert (target / "courses" / (m["course"] + ".json.gz")).exists()
        if m.get("ghost"):
            _, opponent = unpack((target / "ghosts" / (m["ghost"] + ".json.gz")).read_bytes())
            assert opponent["id"] == m["ghost"]
        label, archive = export(payload)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            assert len(z.namelist()) == 3
            h = [hashlib.sha256(z.read(f)).hexdigest() for f in sorted(z.namelist())]
        if row["best"]:
            assert s.best(row["record_class"])["replay"] == row["replay"]
        items.append([row["mode"], row["valid"], row["best"], len(payload), len(archive), chk, h])
    b = io.BytesIO()
    backup.write(b)
    with tarfile.open(fileobj=io.BytesIO(b.getvalue()), mode="r:*") as z:
        files = z.getnames()
        assert sum("replays/" in name for name in files) == len(items)
    s.close()
    assert items
    print(
        json.dumps(
            dict(
                source=folder.parent.name.split("-")[1],
                history=len(history),
                recordings=items,
                backup_count=len(files),
            )
        )
    )


def migration():
    # The old table had one class shared by different Auto Speed paces.
    d = tmp()
    con = sqlite3.connect(d / "records.sqlite")
    con.executescript(SCHEMA[0] + ";" + SCHEMA[1] + ";PRAGMA user_version = 2;")
    for i, (pace, t) in enumerate([(0.6, 45.0), (0.8, 41.0), (0.6, 44.0), (0.6, 44.0)], 1):
        con.execute(
            "INSERT INTO laps (attempt,driven_at,mode,track,direction,grip,handling,record_class,outcome,valid,lap_time,replay,meta,assist) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(i),
                "2026-01-01",
                "race",
                "Austin",
                "forward",
                1.0,
                "simcade",
                "old",
                "finished",
                1,
                t,
                str(i),
                json.dumps(dict(assist=dict(pace=pace))),
                "speed",
            ),
        )
    con.execute("INSERT INTO bests VALUES('old',2)")
    con.commit()
    con.close()
    for _ in range(2):
        st = Store()
        assert st.db.execute("PRAGMA user_version").fetchone()[0] == 3
        result = dict(st.db.execute("SELECT record_class,lap FROM bests"))
        assert result == {at_pace("old", 0.6): 3, at_pace("old", 0.8): 2}
        st.close()
    print(json.dumps(dict(schema="2 to 3 and reopened", best_lap_by_class=result), sort_keys=True))


for arg in sys.argv[1:]:
    d = P(arg).resolve()
    assert d.is_relative_to(P.cwd()) and d.parent.name.startswith(("browser-", "drive-")) and d.name == "data"
    test(d)
migration()
