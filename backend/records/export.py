"""A lap for other tools: the 50 ms table and description of the research project (docs/telemetry.md there), and all 10 ms rows.

Columns that only a controller or the research simulator could fill are left out and named in the description, never guessed.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import math
import zipfile

from ..race.recording import COLUMNS, FALLBACK, REVERSE, VALID, unpack
from ..simulation.clock import DT

EVERY = 5
UNITS = {"t": "s", "s": "m", "progress": "m", "x": "m", "y": "m", "yaw": "rad", "v": "m/s", "v_long": "m/s", "v_lat": "m/s", "slip": "rad", "yaw_rate": "rad/s", "delta": "rad",
         "steer_cmd": "rad", "accel_cmd": "m/s^2", "accel_applied": "m/s^2", "tires_in": ""}
MISSING = ("e_y", "e_psi", "x_ref", "y_ref", "kappa", "v_plan", "fy_front", "fy_rear", "tire_use_front", "tire_use_rear")


def _csv(names, rows) -> bytes:
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(names)
    w.writerows(rows)
    return f.getvalue().encode()


def export(data: bytes) -> tuple[str, bytes]:
    """A recording -> (name, zip file)."""
    table, meta = unpack(data)
    rows = []
    for k in range(0, len(table) - 1, EVERY):
        r = dict(zip(COLUMNS, table[k].tolist()))
        rows.append((round(k * DT, 2), r["station"], r["station"], r["x"], r["y"], r["yaw"], r["speed"], r["speed"] * math.cos(r["slip"]), r["speed"] * math.sin(r["slip"]),
                     r["slip"], r["yaw_rate"], r["steer"], r["cmd_steer"], r["cmd_accel"], r["accel"], int(r["tires_in"])))
    last, e = dict(zip(COLUMNS, table[-1].tolist())), meta["event"]
    about = dict(
        format="pilot-telemetry", version=1, controller=meta.get("driver", {}).get("controller", "human"), checkpoint=None, interval_s=EVERY * DT,
        scenario=dict(track=e["track"], direction=e["direction"], mu_scale=e["grip"]),
        metrics=dict(lap_time=meta["lap_time"], outcome=meta["outcome"], valid=meta["valid"], reason=meta["reason"], splits=meta["splits"]),
        end=dict(t=round((len(table) - 1) * DT, 2), reason=meta["outcome"], **{k: last[k] for k in ("x", "y", "yaw", "speed", "steer", "slip", "yaw_rate")}),
        columns={k: dict(unit=u) for k, u in UNITS.items()},
        unavailable=dict(columns=MISSING, note="a person follows no reference line, and tire forces depend on the surface below each tire: see the 10 ms file"),
        note="s and progress are measured along the middle of the road. The 10 ms file is the lap; do not judge track limits from 50 ms rows",
        ten_ms=dict(materials=("asphalt", "curb", "grass", "gravel"), under="material below front left, front right, rear left, rear right: two bits each, lowest first",
                    flags=dict(valid=VALID, reverse=REVERSE, solver_failed=FALLBACK)),
        game=meta)
    t = meta.get("lap_time") if meta["valid"] else None
    name = f"{e['track']}-{e['direction']}-{f'{t:.3f}s' if t else meta['outcome']}-{meta['id'][:6]}"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{name}.csv.gz", gzip.compress(_csv(tuple(UNITS), rows), mtime=0))
        z.writestr(f"{name}.json", json.dumps(about, indent=1))
        z.writestr(f"{name}-10ms.csv", _csv(("t", *COLUMNS), [(round(k * DT, 2), *r) for k, r in enumerate(table.tolist())]))
    return name, out.getvalue()
