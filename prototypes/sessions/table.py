"""One table out of many results of bench.py: python -m prototypes.sessions.table FOLDER   (the files lie in FOLDER/<job>-<round>/<name>.json)"""

from __future__ import annotations

import collections
import json
import pathlib
import statistics
import sys


def main(folder: str):
    runs = collections.defaultdict(list)
    for f in sorted(pathlib.Path(folder).glob("*/*.json")):
        runs[f.stem].append(json.loads(f.read_text()))
    m = lambda z, d=2: "" if not (z := [v for v in z if v is not None]) else f"{statistics.median(z):.{d}f}" + (f" ({min(z):.{d}f}–{max(z):.{d}f})" if len(z) > 1 else "")
    print("| Run | n | Late states, worst person, % | Longest silence, ms | Input to state p99, ms | Tick late p99, ms | Tick late max, ms | Ticks > 5 ms late | Work p50, ms | Work p99, ms | Processors busy, % | Stolen, % | Memory, MB | Service stands still max, ms | Paused | Never drove | Prepared beside, s |")
    print("|" + " --- |" * 17)
    for name in sorted(runs):
        z = runs[name]
        w = [r["worst"] for r in z]
        c = lambda k: [x.get(k) for x in w]  # noqa: B023
        print("|", " | ".join((name, str(len(z)), m(c("late_states_percent"), 3), m(c("silence_max_ms"), 0), m(c("input_to_state_p99_ms"), 1), m(c("tick_late_p99_ms")), m(c("tick_late_max_ms"), 1),
                               m([sum(t["later_than_5_ms"] for t in r["ticks"]) for r in z], 0), m(c("tick_work_p50_ms")), m(c("tick_work_p99_ms")), m([r.get("processors", {}).get("busy_percent") for r in z], 0),
                               m([r.get("processors", {}).get("stolen_percent") for r in z], 2), m([r.get("memory_racing_MB", {}).get("sum") for r in z], 0), m(c("service_max_ms"), 0), str(sum(x["paused"] for x in w)), str(sum(x.get("never_drove") or 0 for x in w)),
                               m([r["beside"]["times_s"].get("p50") for r in z], 1))), "|")


if __name__ == "__main__":
    main(sys.argv[1])
