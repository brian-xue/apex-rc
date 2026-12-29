"""Easy to Expert, from real laps: drives candidate plans on every track, direction and road, and picks levels that differ enough.

    python -m tools.calibrate                        # everything that is not in var/calibration.jsonl yet, then writes tracks/levels.json
    python -m tools.calibrate --tracks Austin Spa    # only these
    python -m tools.calibrate --tracks Spa --again   # drive them once more, after a change of the course
    python -m tools.calibrate --publish              # only choose again from the laps driven so far
    CAR_GAME_MPC=equality python -m tools.calibrate  # with another backend (docs/backends.md): it never takes the laps of the others

Only valid, finished laps count, driven under the rules of the game and without a single failure of the solver. Levels are at least 3 % apart;
where the candidates do not allow four of them there are fewer.
"""

from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import multiprocessing
import os
import sys
import time

from backend.adapters.pilot import lines
from backend.adapters.pilot.drivers import SLIP_MPC, SLIP_RL, DriverSpec, backends_of, policies
from backend.backends import check
from backend.paths import REPO, TRACKS, data_dir
from backend.race.event import GRIPS, Event, software
from backend.simulation import surfaces, vehicle

APART = 1.03
SEED = 2  # the policy with the best results of the study
# (top speed [m/s], acceleration, braking, cornering [m/s^2], line) on a dry road, slowest first
PLANS = (
    (6.5, 2.5, 2.5, 3.0, "L0"), (7.4, 3.0, 3.0, 3.8, "L0"), (8.4, 4.0, 4.0, 4.93906, "L0"), (10.0, 4.0, 4.0, 4.93906, "L2"),
    (12.0, 4.5, 4.5, 5.6, "L2"), (12.0, 5.0, 5.0, 6.5, "L2"), (13.0, 5.5, 5.5, 7.0, "L2"), (14.0, 6.0, 6.0, 7.5, "L2"),
)
NAMES = {1: ("normal",), 2: ("normal", "hard"), 3: ("easy", "normal", "hard"), 4: ("easy", "normal", "hard", "expert")}


def candidates(grip: float) -> list[DriverSpec]:
    """The limits of a plan shrink with the friction. The AI is not told the friction: these are plans for this road."""
    out = []
    for k, (v, acc, dec, lat, line) in enumerate(PLANS):
        shape = dict(v_cap=round(max(v * grip**0.5, 5.0), 2), a_acc=round(acc * grip, 2), a_dec=round(dec * grip, 2), a_lat=round(max(lat * grip, 2.0), 3), line=line)
        if grip == 1.0 and k == 2:
            shape = {}  # exactly the Phase I controller
        out.append(DriverSpec(SLIP_MPC, None, **shape))
        if k >= 3:
            out.append(DriverSpec(SLIP_RL, SEED, **shape))
    return out


def version(spec: DriverSpec) -> dict:
    """What a lap of this driver depends on, apart from the road. The MPC alone has no policy: its laps count whatever evaluates the policies."""
    return dict(physics=vehicle.VERSION, surfaces=surfaces.VERSION, racing=software()["racing"], backends=backends_of(spec))


def one(job) -> dict:
    from backend.adapters.pilot.drivers import PilotDriver
    from backend.race.ghosts import drive

    (track, direction, grip), spec = job
    row = dict(track=track, direction=direction, grip=grip, driver=dataclasses.asdict(spec), **version(spec))
    t0 = time.time()
    try:
        d = PilotDriver(spec, track, direction)
        a = drive(Event(track, direction, grip), d, 2 * d.lap_time)
        s = a.summary()
        return dict(row, outcome=s["outcome"], valid=s["valid"], reason=s["reason"], time=s["lap_time"], ended=round(a.t, 2),
                    fallbacks=int(((a.recording.table[:, 11].astype(int) & 8) > 0).sum() // d.every), took=round(time.time() - t0, 1))
    except Exception as e:  # noqa: BLE001 - one impossible plan must not stop the others
        return dict(row, outcome="error", valid=False, reason=f"{type(e).__name__}: {e}"[:200], time=None, ended=0.0, fallbacks=0, took=round(time.time() - t0, 1))


def key(row) -> str:
    """Laps from before the backends were noted have None there, which is none of today's: they stay in the file and are not used."""
    return json.dumps([row.get(k) for k in ("track", "direction", "grip", "driver", "physics", "surfaces", "racing", "backends")], sort_keys=True)


def _short(driver: dict) -> dict:
    usual = dataclasses.asdict(DriverSpec())
    return {k: v for k, v in driver.items() if v is not None and (k == "controller" or v != usual[k])}


def page(table: dict) -> str:
    star = " \\*"
    out = ["# AI levels", "", "Lap times of the ghosts, driven under the rules of the game with `python -m tools.calibrate`. Levels are at least 3 % apart. "
           "A star marks the MPC with learned steering; the others are the MPC alone.", ""]
    for name, grip in GRIPS.items():
        out += [f"## {name.capitalize()} road, grip {grip * 100:.0f} %", "", "| Track | Easy | Normal | Hard | Expert | Smallest gap |", "| --- | --- | --- | --- | --- | --- |"]
        for k, z in table.items():
            track, direction, g = k.rsplit("-", 2)
            if float(g) == grip:
                of = {q["name"]: q for q in z}
                cell = lambda n, of=of: f"{of[n]['time']:.2f} s{star if 'seed' in of[n]['driver'] else ''}" if n in of else "–"
                gap = min((a["time"] / b["time"] - 1 for a, b in itertools.pairwise(z)), default=None)
                out.append(f"| {track}{', reverse' if direction == 'reverse' else ''} | {' | '.join(map(cell, NAMES[4]))} | {f'{gap * 100:.1f} %' if gap else '–'} |")
        out.append("")
    return "\n".join(out)


def choose(rows: list[dict]) -> list[dict]:
    """As many levels as the laps allow, evenly spread from the slowest to the fastest."""
    good = sorted((r for r in rows if r["valid"] and r["outcome"] == "finished" and not r["fallbacks"]), key=lambda r: -r["time"])
    for n in (4, 3, 2, 1):
        best = None
        for pick in itertools.combinations(good, n):
            steps = [a["time"] / b["time"] for a, b in itertools.pairwise(pick)]
            if any(s < APART for s in steps):
                continue
            learned = sum(r["driver"]["seed"] is not None for r in pick[-2:]) - 2 * sum(r["driver"]["seed"] is not None for r in pick[:-2])  # for the hard levels only
            score = (round(pick[0]["time"] / pick[-1]["time"], 2), min(steps, default=1.0) + 0.004 * learned)
            if best is None or score > best[0]:
                best = (score, pick)
        if best:
            return [dict(name=name, driver=_short(r["driver"]), time=round(r["time"], 3)) for name, r in zip(NAMES[n], best[1])]
    return []


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tracks", nargs="+", default=lines.tracks())
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 3))
    p.add_argument("--publish", action="store_true")
    p.add_argument("--again", action="store_true")
    a = p.parse_args()
    try:
        check()  # else every lap would be kept as a failed one
        if not policies()[SEED]:
            raise ValueError(f"The file of learned policy {SEED} is missing or damaged. See docs/backends.md")
    except ValueError as e:
        p.error(str(e))
    f = data_dir() / "calibration.jsonl"
    done = {key(r): r for r in map(json.loads, f.read_text().splitlines())} if f.is_file() else {}
    if not a.publish:
        jobs = [((t, d, g), s) for t in a.tracks for d in lines.DIRECTIONS for g in GRIPS.values() for s in candidates(g)]
        jobs = [j for j in jobs if key(dict(track=j[0][0], direction=j[0][1], grip=j[0][2], driver=dataclasses.asdict(j[1]), **version(j[1]))) not in done or a.again]
        print(f"{len(jobs)} laps to drive with {a.jobs} processes", flush=True)
        t0 = time.time()
        with multiprocessing.get_context("spawn").Pool(a.jobs) as pool, f.open("a") as out:
            for k, r in enumerate(pool.imap_unordered(one, jobs, chunksize=6), 1):
                done[key(r)] = r
                out.write(json.dumps(r) + "\n")
                out.flush()
                if k % 50 == 0:
                    print(f"{k} of {len(jobs)}, {time.time() - t0:.0f} s", flush=True)
    by: dict[str, list] = {}
    for r in done.values():
        if all(r.get(k) == v for k, v in version(DriverSpec(**r["driver"])).items()):
            by.setdefault(f"{r['track']}-{r['direction']}-{r['grip']:g}", []).append(r)
    if lost := set(json.loads((TRACKS / "levels.json").read_text())) - set(by):
        print(f"tracks/levels.json stays as it is: {len(lost)} of its conditions have no laps of this version and these backends yet. Run it without --tracks and --publish.", file=sys.stderr)
        return 1
    table = {k: z for k in sorted(by) if (z := choose(by[k]))}
    (TRACKS / "levels.json").write_text("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(z)}" for k, z in table.items()) + "\n}\n")
    (REPO / "docs/levels.md").write_text(page(table))
    count = [len(z) for z in table.values()]
    print(f"{len(table)} of {len(by)} conditions have levels:", {n: count.count(n) for n in sorted(set(count))})
    return 0


if __name__ == "__main__":
    sys.exit(main())
