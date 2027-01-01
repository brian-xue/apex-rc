"""Post-endurance validation. One job at a time. Keep the log and exit status of every step."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def suite(args):
    main, app, archive = (p.resolve() for p in (args.main, args.app, args.archive))
    roots = {"main": main, "player": app / "Contents/Resources/player"}
    os.environ["APEX_MAP_HOME"] = str(args.map_home.resolve())
    os.environ.pop("SESSION", None)
    os.environ.pop("CI", None)
    args.dest.mkdir(parents=True)
    os.chdir(args.dest)
    Path("logs").mkdir()
    Path("evidence").mkdir()
    failures = []

    def step(name, cmd, timeout=1200):
        print(time.ctime(), name, flush=True)
        started = time.time()
        with Path("logs", name).open("x") as log:
            try:
                code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                code = 124
        with Path("steps.jsonl").open("a") as f:
            print(json.dumps(dict(name=name, started=started, seconds=time.time() - started, status=code)), file=f)
        if code:
            failures.append(name)
            print("FAILED", name, code, flush=True)

    def tool(name, label, module, *extra):
        step(name, [HERE / "run.sh", roots[label], label, "tools." + module, *extra])

    def launcher(name, path, *extra):
        step(
            f"{name}.jsonl",
            [sys.executable, "-B", HERE / "launch.py", path, name, "--map-home", os.environ["APEX_MAP_HOME"], *extra],
        )

    if "faults" in args.phases:
        for name, target in roots.items():
            step(
                "faults-" + name,
                [
                    sys.executable,
                    "-B",
                    HERE / "drive.py",
                    target,
                    "faults-" + name,
                    "faults",
                    "--map-home",
                    os.environ["APEX_MAP_HOME"],
                ],
            )

    if "timings" in args.phases:
        for i in range(3):
            order = list(roots) if i != 1 else list(reversed(roots))
            for label in order:
                location = main
                if label == "player":
                    folder = Path(f"Extract {i}")
                    step(f"unzip-{i}", ["/usr/bin/ditto", "-x", "-k", archive, folder])
                    location = (folder / "Apex RC.app").resolve()
                launcher(f"startup-{label}-{i}", location)
            for label in order:
                tool(
                    f"timing-{label}-{i}",
                    label,
                    "measure_backends",
                    "times",
                    "--round",
                    str(i),
                    "--out",
                    "bench/" + label,
                )
        tool("timings", "main", "measure_backends", "compare", "bench/main", "bench/player")

    if "parity" in args.phases:
        for label in roots:
            for test in ("limits", "safety"):
                tool(f"{test}-{label}.jsonl", label, "player_bench." + test)
            for test in ("simulation", "extra", "geometry"):
                tool(f"{test}-{label}.jsonl", label, "player_bench.parity", test)
        step("checks", [sys.executable, HERE / "compare.py", "extras"])
        step("guards", ["cmp", "logs/safety-main.jsonl", "logs/safety-player.jsonl"])

    if "laps" in args.phases:
        for label in roots:
            tool("laps-" + label, label, "measure_backends", "laps", "--out", "runs/" + label, "--jobs", str(args.jobs))
        tool("comparison", "main", "measure_backends", "compare", "runs/main", "runs/player")
        step("grid", [sys.executable, HERE / "compare.py", "grid"])
        tool("tracks", "player", "check_tracks", "--jobs", str(min(3, args.jobs)))
        tool("assist", "player", "check_assist", "--workers", str(args.jobs))
        for label in roots:
            tool("recovery-" + label, label, "check_recovery", "--workers", str(args.jobs))
            tool("states-" + label, label, "same_laps")
            tool("prepared-" + label, label, "same_laps", "--prepared")
        step("recovery", ["cmp", "logs/recovery-main", "logs/recovery-player"])
        step("fingerprints", [sys.executable, HERE / "compare.py", "fingerprints"])

    if {"parity", "laps"}.issubset(args.phases):
        step("ghosts", [sys.executable, HERE / "compare.py", "ghosts"])

    if "browser" in args.phases:
        launcher("browser-main", main, "--browser", "loop")
        launcher("browser-player", app, "--browser", "loop", "assist", "keys", "devices", "retry-audit")
        launcher("browser-personal", app, "--browser", "personal")
        launcher("browser-lap", app, "--browser", "lap")
        launcher("browser-lap-reference", main, "--browser", "lap")
        profiles = ["browser-" + label + "/data" for label in ("main", "player", "personal")]
        for label in roots:
            tool(f"compat-{label}.jsonl", label, "player_bench.compat", *profiles)
        step("compatibility", ["cmp", "logs/compat-main.jsonl", "logs/compat-player.jsonl"])

    if failures:
        raise SystemExit(f"Failed steps {failures}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main", type=Path)
    parser.add_argument("app", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("phases", nargs="+", choices=("faults", "timings", "parity", "laps", "browser"))
    parser.add_argument("--map-home", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    suite(options)
