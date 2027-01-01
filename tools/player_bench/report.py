"""Summarize the original acceptance metrics and the independent diagnostic probes."""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path


def quantiles(values):
    ordered = sorted(values)
    if not ordered:
        return {}
    return {str(q): ordered[math.ceil(q / 100 * len(values)) - 1] for q in (50, 95, 99, 100)}


def rows(file):
    return [json.loads(line) for line in file.read_text().splitlines()]


def probes(file):
    return [
        json.loads(line.removeprefix("APEX_PROBE "))
        for line in file.read_text().splitlines()
        if line.startswith("APEX_PROBE ")
    ]


def metrics(file):
    if not file.exists() or "problems: none" not in file.read_text():
        return None
    (row,) = [
        json.JSONDecoder().raw_decode(line)[0] for line in file.read_text().splitlines() if line.startswith('{"n":')
    ]
    return row


def retry_audit(file):
    if not file.exists():
        return False
    logs = [s for s in file.read_text().splitlines() if s.startswith("RETRY_AUDIT ")]
    if len(logs) != 1:
        return False
    row = json.loads(logs[0].removeprefix("RETRY_AUDIT "))
    base = row["final"].rsplit(".", 1)[0]
    keys = [f"r{i}" for i in range(1, 101)]
    attempts = [f"{base}.{i}" for i in range(1, 101)]
    return (
        row["requests"] == keys
        and row["attempts"] == attempts
        and row["receipts"] == [list(pair) for pair in zip(keys, attempts, strict=True)]
        and row["final"] == attempts[-1]
    )


def segments(windows, stops):
    """Diagnostic only. Never cross a stop, and never use a window overlapping recovery.

    A pause overlay and the last pending pre-pause snapshot can arrive in the
    same callback. In that case the JS observer may report zero recovery.
    Use worker times or, for direct launches, omit the neighboring windows
    on both sides of each overlay and group by attempt/segment.
    """
    previous = -1
    recent = []
    worst, used = 0.0, 0
    for window in windows:
        end = window["epoch"]
        if window["segment"] != previous:
            recent = []
            previous = window["segment"]
        if window["low"] is None or any(a <= end and end - 10.1 <= b for a, b in stops):
            recent = []
            continue
        recent = [*recent[-59:], window["low"]]
        worst = max(worst, max(recent) - min(recent))
        used += 1
    return dict(worst_ms=worst, windows=used, excluded=len(windows) - used)


def summarize(folder):
    lines = (folder / "endurance.txt").read_text()
    clock, late, frames = re.search(
        r"largest clock change within 10 minutes ([\d.]+) ms; (\d+) of (\d+) frames", lines
    ).groups()
    growth = re.search(r"to the end: python ([-\d.]+) %, page ([-\d.]+) %", lines).groups()
    minutes = [line for line in lines.splitlines() if " min  python" in line]
    assert len(minutes) == 30 and "problems: none" in lines
    browser = probes(folder / "endurance.txt")
    windows = [r for r in browser if r["event"] == "window"]
    observed = (folder / "worker.jsonl").exists()
    worker = [r for r in rows(folder / "worker.jsonl") if r["epoch"] <= browser[-1]["epoch"]] if observed else []
    ticks = [r for r in worker if r["event"] == "tick"]
    host = rows(folder / "endurance.jsonl")
    utilization = []
    memory = []
    for previous, current in zip(host, host[1:]):
        elapsed = [end - start for start, end in zip(previous["host_ticks"], current["host_ticks"], strict=True)]
        utilization.append(100 * (1 - elapsed[2] / sum(elapsed)))
        memory.append(sum(p["footprint"] for p in current["processes"]) / 1e6)
    pauses, stops = [], []
    if not observed:
        stops = [(p["epoch"] - 10, p["epoch"] + 10) for p in browser if p["event"] == "suspended"]
    for i, row in enumerate(worker):
        if row["event"] != "suspend":
            continue
        end = next((k for k in worker[i + 1 :] if k["event"] == "recovered"), None)
        request = next((k for k in worker[i + 1 :] if k["event"] == "resume_request"), None)
        stops.append((row["epoch"], end["epoch"] if end else math.inf))
        nearby = next((n for n, rec in enumerate(host[1:]) if rec["epoch"] >= row["epoch"]), len(host) - 2)
        delta = (end["monotonic"] - row["monotonic"]) * 1000 if end else None
        pauses.append(
            dict(
                worker=row,
                duration_ms=delta,
                request_ms=(request["monotonic"] - row["monotonic"]) * 1000 if request else None,
                wait_s=request["wait_s"] if request else None,
                recovered=end,
                clock_step_ms=row["late_ms"] + delta - end["late_ms"] if end and row["late_ms"] is not None else None,
                host_busy_percent=utilization[nearby],
                samples=host[max(0, nearby - 1) : nearby + 3],
                browser=[p for p in browser if abs(p["epoch"] - row["epoch"]) < 3],
            )
        )
    keys, retries = metrics(folder / "latency.txt"), metrics(folder / "retries.txt")
    passed = dict(
        inclusive_clock=float(clock) <= 50,
        frames=int(late) / int(frames) <= 0.01,
        keys=keys is not None and keys["n"] == 500 and keys["p95"] <= 80,
        retries=retries is not None and retries["n"] == 100 and retries["p95"] <= 250,
        exact_restarts=retry_audit(folder / "retries.txt"),
        python_growth=float(growth[0]) <= 10,
        page_growth=float(growth[1]) <= 10,
    )
    return dict(
        acceptance=passed,
        inclusive_clock_ms=float(clock),
        frames=int(frames),
        over_20_ms=int(late),
        growth_percent=dict(python=float(growth[0]), page=float(growth[1])),
        last_minute=minutes[-1],
        intervals=len(windows),
        input_ms=keys,
        retry_ms=retries,
        pauses=pauses,
        uninterrupted=segments(windows, stops),
        observer=observed,
        focus_events=[r for r in browser if r["event"] not in ("window", "timer-gap")],
        browser_steady_maxima_ms={k: max(r[k] for r in windows[1:]) for k in ("frame", "long", "timer")},
        worker_sample_quantiles_ms={
            k: quantiles([r[k] for r in ticks if r[k] is not None]) for k in ("late_ms", "age_ms", "last_work_ms")
        },
        host_busy_percent=quantiles(utilization),
        service_footprint_MB=quantiles(memory),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    results = {folder.name: summarize(folder) for folder in args.folders}
    print(json.dumps(results, indent=2))
    if not all(all(r["acceptance"].values()) for r in results.values()):
        raise SystemExit(1)
