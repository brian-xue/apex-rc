"""Compares who computes the AI (docs/backends.md): laps, computing time, start and memory. It needs only what every version of the game has, so an older
checkout can be measured with it as well.

    python -m tools.measure_backends laps  --out runs/fast                    # every level on all 44 layouts, dry, damp and wet
    CAR_GAME_MPC=equality python -m tools.measure_backends laps --out runs/equality --all       # and every candidate of tools.calibrate, failures too
    CAR_GAME_MPC=equality python -m tools.measure_backends times --out runs/equality --round 0  # one process, nothing else running
    CAR_GAME_MPC=equality python -m tools.measure_backends start --out runs/equality --round 0  # one race from an empty process
    python -m tools.measure_backends compare runs/before runs/fast runs/equality                # the first one is the measure
    python -m tools.measure_backends compare --levels runs/before runs/fast                     # only the levels, if one of them was driven with --all

``compare`` ends with status 1 if the runs did not all do the same: a case or a round that is missing or there twice, or a lap that ended in an error.

An older checkout: PYTHONPATH=OLD OLD/.venv/bin/python tools/measure_backends.py ...
"""

from __future__ import annotations

import time

BEGIN = time.perf_counter()

import argparse  # noqa: E402
import json  # noqa: E402
import multiprocessing  # noqa: E402
import resource  # noqa: E402
import sys  # noqa: E402
from collections import Counter  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

FIELDS = ("track", "direction", "grip", "level", "driver", "published")
TIMED = (("Austin", "forward"), ("Spielberg", "reverse"), ("Monza", "forward"))


def levels() -> list[tuple]:
    """(track, direction, grip, level, driver, published lap time)"""
    from backend.paths import TRACKS

    out = []
    for k, z in json.loads((TRACKS / "levels.json").read_text()).items():
        track, direction, grip = k.rsplit("-", 2)
        out += [(track, direction, float(grip), q["name"], q["driver"], q["time"]) for q in z]
    return out


def case(r: dict) -> str:
    """What was to be driven. Two runs can be compared only where this is the same."""
    return f"{r['track']} {r['direction']} {r['grip']:g} {json.dumps(r['driver'], sort_keys=True)}"


def lap(job, clock=None):
    from backend.adapters.pilot.drivers import DriverSpec, PilotDriver
    from backend.race import ghosts
    from backend.race.event import Event

    track, direction, grip, _, driver, _ = job
    t0 = time.perf_counter()
    d = PilotDriver(DriverSpec(**driver), track, direction)
    if clock is not None:
        act = d.act

        def timed(t, state):
            t0 = time.perf_counter()
            c = act(t, state)
            clock.append(time.perf_counter() - t0)
            return c

        d.act = timed
    a = ghosts.drive(Event(track, direction, grip), d, 3 * d.lap_time)
    return a, time.perf_counter() - t0, d


def drive(job) -> dict:
    out, job = job
    row = dict(zip(FIELDS, job))
    try:
        a, took, d = lap(job)
    except Exception as e:  # noqa: BLE001 - one impossible plan must not stop the others
        return dict(row, outcome="error", valid=False, time=None, ended=0.0, fallbacks=0, reason=f"{type(e).__name__}: {e}"[:200])
    s, t = a.summary(), a.recording.table
    if job[3] != "-":
        np.savez_compressed(out / f"{job[0]}-{job[1]}-{job[2]:g}-{job[3]}.npz", t=t)
    return dict(row, outcome=s["outcome"], valid=s["valid"], time=s["lap_time"], ended=round(a.t, 2), took=took,
                fallbacks=int(((t[:, 11].astype(int) & 8) > 0).sum() // d.every))


def laps(a):
    jobs = levels()
    if a.all:
        from backend.race.event import GRIPS
        from tools.calibrate import _short, candidates

        key = lambda j: (*j[:3], json.dumps(j[4], sort_keys=True))
        known = {key(j) for j in jobs}
        more = [(t, d, g, "-", _short(vars(s)), None) for t, d in sorted({j[:2] for j in jobs}) for g in GRIPS.values() for s in candidates(g)]
        jobs += [j for j in more if key(j) not in known]
    if a.tracks:
        jobs = [j for j in jobs if j[0] in a.tracks]
    jobs.sort(key=lambda j: j[:2])
    a.out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with multiprocessing.get_context("spawn").Pool(a.jobs) as pool:
        rows = list(pool.imap_unordered(drive, [(a.out, j) for j in jobs], chunksize=4))
    (a.out / "laps.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"{a.out.name}: {len(rows)} laps in {time.time() - t0:.0f} s, {sum(r['outcome'] == 'error' for r in rows)} errors, {sum(r['fallbacks'] for r in rows)} fallbacks of the solver")


def times(a):
    """One process, back to back: every decision, and every ghost from its order to its end. The course and the line are loaded before."""
    jobs = [j for j in levels() if j[:2] in TIMED and j[3] in ("normal", "expert")]
    for j in {j[:2]: j for j in jobs}.values():
        lap(j)
    acts, took = [], []
    for j in jobs:
        clock = []
        took.append(lap(j, clock)[1])
        acts.append(clock)
    a.out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(a.out / f"times{a.round}.npz", took=took, n=[len(c) for c in acts], act=np.concatenate(acts), learned=["seed" in j[4] for j in jobs],
                        case=[case(dict(zip(FIELDS, j))) for j in jobs])
    act = np.concatenate(acts) * 1000
    print(f"{a.out.name}: decision ms p50 {np.median(act):.3f} p95 {np.percentile(act, 95):.3f} p99 {np.percentile(act, 99):.3f} max {act.max():.2f}, {len(act)} decisions; ghosts {sum(took):.1f} s")


def start(a):
    """What the simulation process does until the first ghost of Austin is there. Times from the start of Python's own code [s], memory [MB]."""
    import warnings

    warnings.filterwarnings("ignore")
    from backend.adapters.pilot import drivers

    if hasattr(drivers, "warm_up"):
        drivers.warm_up()
    from backend.simulation.catalog import catalog

    catalog()
    ready = time.perf_counter() - BEGIN
    job = next(j for j in levels() if j[:4] == ("Austin", "forward", 1.0, "expert"))
    from backend.race import course

    course.load(*job[:2])
    loaded, clock = time.perf_counter() - BEGIN, []
    took = lap(job, clock)[1]
    r = dict(menu=ready, course=loaded - ready, ghost=took, first=clock[0], second=clock[1], race_ready=time.perf_counter() - BEGIN,
             memory=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e6 if sys.platform == "darwin" else 1e3), torch="torch" in sys.modules)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"start{a.round}.json").write_text(json.dumps(r))
    print(a.out.name, {k: round(v, 4) for k, v in r.items()})


def gaps(what: str, of: dict[Path, list]) -> list[str]:
    """What one run lacks that another one has, or has more than once."""
    every, out = set().union(*of.values()), []
    for d, mine in of.items():
        n = Counter(mine)
        for wrong, z in (("missing", every - set(n)), ("there more than once", {c for c in n if n[c] > 1})):
            if z:
                out.append(f"{d.name}: {len(z)} of {len(every)} {what} {wrong}: {'; '.join(sorted(z)[:5])}{f'; and {len(z) - 5} more' if len(z) > 5 else ''}")
    return out


def compare_laps(runs: list[Path], only_levels: bool) -> list[str]:
    rows = {d: [json.loads(r) for r in f.read_text().splitlines()] if (f := d / "laps.jsonl").is_file() else [] for d in runs}
    if only_levels:
        rows = {d: [r for r in z if r["level"] != "-"] for d, z in rows.items()}
    if not any(rows.values()):
        return []
    wrong = gaps("cases", {d: [case(r) for r in z] for d, z in rows.items()})
    of = {d: {case(r): r for r in z} for d, z in rows.items()}
    first, details = of[runs[0]], []
    print("| | Laps | Errors | Finished and valid | Other end | Fallbacks of the solver | Cases with another number of them | Largest difference of a lap time, s | "
          "Farthest apart at the same moment, median, m | 95 % | largest | Same to the last bit |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for d in runs:
        errors = [r for r in rows[d] if r["outcome"] == "error"]
        wrong += [f"{d.name}: error: {case(r)}: {r['reason']}" for r in errors]
        both = [(first[k], r) for k, r in of[d].items() if k in first]
        other = [(p, q) for p, q in both if (p["outcome"], p["valid"]) != (q["outcome"], q["valid"])]
        fell = [(p, q) for p, q in both if p["fallbacks"] != q["fallbacks"]]
        apart = [abs(p["time"] - q["time"]) for p, q in both if p["time"] and q["time"]]
        far, same = [], 0
        for p, q in both:
            if "-" in (p["level"], q["level"]) or "error" in (p["outcome"], q["outcome"]):
                continue  # these have no recording
            name = f"{q['track']}-{q['direction']}-{q['grip']:g}-{q['level']}.npz"
            if lost := [z.name for z in (runs[0], d) if not (z / name).is_file()]:
                wrong.append(f"{d.name}: no recording {name} in {lost[0]}")
                continue
            x, y = np.load(runs[0] / name)["t"], np.load(d / name)["t"]
            n = min(len(x), len(y))
            far.append(np.hypot(*(x[:n, :2] - y[:n, :2]).T).max())
            same += len(x) == len(y) and np.array_equal(x, y, equal_nan=True)
        q = np.percentile(far, [50, 95, 100]) if far else [np.nan] * 3
        good = sum(r["outcome"] == "finished" and r["valid"] for r in rows[d])
        print(f"| {d.name} | {len(rows[d])} | {len(errors)} | {good} | {len(other)} of {len(both)} | {sum(r['fallbacks'] for r in rows[d])} | {len(fell)} of {len(both)} | "
              f"{max(apart, default=0):.4f} | {q[0]:.2g} | {q[1]:.2g} | {q[2]:.2g} | {same} of {len(far)} |")
        details += [f"{d.name}: other end: {case(r)}: {p['outcome']} {p['ended']} -> {r['outcome']} {r['ended']}" for p, r in other]
        details += [f"{d.name}: other fallbacks: {case(r)}: {p['fallbacks']} -> {r['fallbacks']}" for p, r in fell]
    print(*details, sep="\n", end="\n" * bool(details), file=sys.stderr)
    return wrong


def compare_times(runs: list[Path]) -> list[str]:
    of = {d: {f.stem: np.load(f) for f in sorted(d.glob("times*.npz"))} for d in runs}
    if not any(of.values()):
        return []
    wrong = gaps("rounds of times", {d: list(z) for d, z in of.items()})
    cases = {}
    print("\n| | Decision, median, ms | 95 % | 99 % | largest that comes back | largest of all, raw | MPC alone, median | with learned steering | Ghost, mean, s |\n"
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for d, z in of.items():
        if old := [name for name, q in z.items() if "case" not in q]:
            wrong.append(f"{d.name}: {', '.join(old)} do not say which cases they timed. Measure them again")
            continue
        z = list(z.values())
        if not z:
            continue
        cases[d] = z[0]["case"].tolist()
        if any(not np.array_equal(q[k], z[0][k]) for q in z for k in ("case", "n")):
            wrong.append(f"{d.name}: its rounds differ in their cases or in the number of decisions")
            continue
        act = np.median([q["act"] for q in z], 0) * 1000  # every decision: its median over the rounds, so without interruptions by the computer
        raw = max(q["act"].max() for q in z) * 1000  # and with them
        who = np.repeat(z[0]["learned"], z[0]["n"])
        print(f"| {d.name} | {np.median(act):.3f} | {np.percentile(act, 95):.3f} | {np.percentile(act, 99):.3f} | {act.max():.2f} | {raw:.2f} | "
              f"{np.median(act[~who]):.3f} | {np.median(act[who]):.3f} | {np.median([q['took'].mean() for q in z]):.2f} |")
    return wrong + (gaps("timed cases", cases) if cases else [])


def compare_starts(runs: list[Path]) -> list[str]:
    of = {d: {f.stem: json.loads(f.read_text()) for f in sorted(d.glob("start*.json"))} for d in runs}
    if not any(of.values()):
        return []
    print("\n| | Menu ready, s | Course, s | First ghost, s | Race ready, s | First decision, ms | Second, ms | Memory, MB |\n| --- | --- | --- | --- | --- | --- | --- | --- |")
    for d, z in of.items():
        if z := list(z.values()):
            m = {k: float(np.median([q[k] for q in z])) for k in z[0]}
            print(f"| {d.name} | {m['menu']:.2f} | {m['course']:.2f} | {m['ghost']:.2f} | {m['race_ready']:.2f} | {m['first'] * 1000:.1f} | {m['second'] * 1000:.2f} | {m['memory']:.0f} |")
    return gaps("rounds of starts", {d: list(z) for d, z in of.items()})


def compare(a) -> int:
    if empty := [str(d) for d in a.runs if not any(d.glob("laps.jsonl")) and not any(d.glob("times*.npz")) and not any(d.glob("start*.json"))]:
        print(f"Nothing was measured in {', '.join(empty)}", file=sys.stderr)
        return 1
    wrong = compare_laps(a.runs, a.levels) + compare_times(a.runs) + compare_starts(a.runs)
    if wrong:
        print("\nThese runs did not all do the same, so do not compare them as they are:", *wrong, sep="\n- ")
        return 1
    print("\nAll runs did the same: no case and no round is missing or there twice, and no lap ended in an error.")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="what", required=True)
    for name in ("laps", "times", "start"):
        q = s.add_parser(name)
        q.add_argument("--out", type=Path, required=True)
        q.add_argument("--round", type=int, default=0)
    s.choices["laps"].add_argument("--all", action="store_true")
    s.choices["laps"].add_argument("--tracks", nargs="+")
    s.choices["laps"].add_argument("--jobs", type=int, default=7)
    s.add_parser("compare").add_argument("runs", type=Path, nargs="+")
    s.choices["compare"].add_argument("--levels", action="store_true")
    a = p.parse_args()
    return dict(laps=laps, times=times, start=start, compare=compare)[a.what](a)


if __name__ == "__main__":
    sys.exit(main())
