"""Compare unrounded float64 trajectories, research reference commands, and non-default modes."""

import dataclasses
import hashlib
import io
import json
import os
import pathlib
import sys
import zipfile

import numpy as np
from pilot import policy

from backend.adapters.pilot import drivers, lines
from backend.paths import data_dir
from backend.race import course, ghosts, recording
from backend.race.event import Event, ghost_key
from backend.records.export import export
from backend.simulation.catalog import catalog
from backend.simulation.vehicle import Vehicle, wrap
from tools.measure_backends import lap, levels

P = pathlib.Path


def digest(x):
    return hashlib.sha256(np.asarray(x).tobytes()).hexdigest()


def modules():
    return set(k.split(".")[0] for k, v in sys.modules.items() if v is not None)


def record(key, value):
    print(json.dumps([key, value], sort_keys=True), flush=True)


def simulation():
    # Check against the saved research integration, independently of racing's use of the game vehicle.
    for grip, recovery in [(1.0, False), (1.0, True), (0.6, True)]:
        f = P("harness") / f"vehicle-{grip}.npz"
        if not f.exists():
            from backend.adapters.pilot import reference

            ref = reference.session("Austin", grip, seconds=20)
            np.savez(f, states=ref.states, commands=ref.commands, rates=ref.rates)
        z = np.load(f)
        car = Vehicle(grip, recovery)
        car.reset(z["states"][0])
        diffs = []
        for (s, a), expected, rate in zip(z["commands"], z["states"][1:], z["rates"], strict=True):
            x = car.step(s, a)
            diffs.append(
                [
                    max(abs(x[:2] - expected[:2])),
                    abs(wrap(x[4] - expected[4])),
                    abs(car.on_their_way[-1] - rate),
                ]
            )
        err = np.max(diffs, axis=0)
        assert np.all(err <= [1e-5, 1e-5, 1e-9]), err
        record(["research", grip, recovery], [len(diffs), err.tolist()])
    rng = np.random.default_rng(291)
    for grip in (1.0, 0.8, 0.6):
        histories = []
        for _trial in range(6):
            car = Vehicle(grip)
            car.reset([0, 0, 0, rng.uniform(4, 10), 0, 0, 0])
            for k in range(1250):
                if k % 20 == 0:
                    s, a = rng.uniform(-0.5, 0.5), rng.uniform(-11, 11)
                histories.append(
                    car.step(
                        s if k < 350 else 0.3,
                        a if k < 350 else (-8 if k < 620 or 810 < k < 1010 else 3),
                        reverse=620 <= k < 1010,
                    ).copy()
                )
        assert np.isfinite(histories).all()
        record(["handling", grip], [len(histories), digest(histories)])


def extra():
    seen = modules()
    c = catalog()
    assert all(t["installed"] for t in c["tracks"]) and len(c["tracks"]) == 22
    assert c["policies"] == {"0": True, "1": True, "2": True}
    record("catalog", {k: v for k, v in c.items() if k not in ("versions", "controllers")})
    record("imports", sorted(seen))
    jobs = [
        next(j for j in levels() if j[:4] == pattern)
        for pattern in [("Austin", "forward", 1.0, "expert"), ("Spielberg", "reverse", 0.6, "normal")]
    ]
    for backend in ["fast", "equality", "reference"]:
        os.environ["CAR_GAME_MPC"] = backend
        drivers.warm_up()
        for j in jobs:
            a, _, d = lap(j)
            record(
                [backend, *j[:4]],
                [
                    a.outcome,
                    a.valid,
                    a.lap_time,
                    digest(a.recording.table),
                    int(((a.recording.table[:, 11].astype(int) & 8) > 0).sum()),
                ],
            )
            record(["new", backend, j[0]], sorted(modules() - seen))
            seen = modules()
    os.environ["CAR_GAME_MPC"] = "fast"
    # Explicitly exercise every learned seed, altered weights, non-tabulated grip, and L1.
    for seed in [0, 1, 2]:
        e = Event("Austin", "reverse", 0.73)
        spec = drivers.DriverSpec(
            controller="slip-rl", seed=seed, line="L1", weights={**drivers.MPC_WEIGHTS, "q_y": 2.3}
        )
        k, t, m = ghosts.obtain(e, spec)
        k2, t2, m2 = ghosts.obtain(e, spec)
        assert k == k2 and np.array_equal(t, t2) and m == m2
        record(["custom", seed], [m["outcome"], m["valid"], m["lap_time"], digest(t), m["solver_fallbacks"]])
    path = data_dir() / "controllers/pursuit.py"
    path.parent.mkdir(exist_ok=True)
    code = P("harness/pursuit.txt").read_text()
    path.write_text(code)
    spec, e = drivers.DriverSpec("own:pursuit"), Event("Austin")
    k, t, m = ghosts.obtain(e, spec)
    assert m["valid"] and m["outcome"] == "finished"
    path.write_text(code + "\n# cache invalidation\n")
    assert ghost_key(e, spec) != k
    _, payload = export(recording.pack(t, m))
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        assert len(z.namelist()) == 3
        raw = z.read(next(n for n in z.namelist() if n.endswith("-10ms.csv")))
        assert len(raw.splitlines()) == len(t) + 1
    record("dynamic", [m["outcome"], m["valid"], m["lap_time"], digest(t), hashlib.sha256(raw).hexdigest()])
    with np.load("harness/recorded.npz", allow_pickle=False) as rec:
        for seed in range(3):
            model = policy.load(drivers._policy(seed))
            values = [model.predict(x)[0] for x in rec[f"observations_{seed}"]]
            err = float(np.max(np.abs(np.array(values) - rec[f"actions_{seed}"])))
            assert err <= policy.TOLERANCE
            record(["policy", seed], [len(values), err, digest(values)])


def geometry():
    for name in lines.tracks():
        for direction in lines.DIRECTIONS:
            c = course.load(name, direction)
            record(
                [name, direction, "course"],
                [c.digest, c.picture, hashlib.sha256(c.surface).hexdigest(), digest(c.geometry.wall_xy_kept)],
            )
            for grip in [1.0, 0.8, 0.6, 0.73]:
                e = Event(name, direction, grip)
                record(
                    [name, direction, grip],
                    [
                        e.key,
                        e.record_class("simulation"),
                        e.record_class("simcade"),
                        dataclasses.asdict(lines.start_state(name, direction, grip)),
                    ],
                )
            for line in lines.racing_lines(name):
                t = lines.track_of(name, direction, line)
                record(
                    [name, direction, line],
                    [
                        digest([t.ref.x, t.ref.y, t.ref.psi, t.ref.kappa, t.ref.s]),
                        digest(t.wall_side_clearance()),
                        digest(lines.speed_plan(t, lines.START_PLAN)),
                        hashlib.sha256(json.dumps(t.cfg, sort_keys=True).encode()).hexdigest(),
                    ],
                )


if __name__ == "__main__":
    {"geometry": geometry, "simulation": simulation, "extra": extra}[sys.argv[1]]()
