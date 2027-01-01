"""Summarize the original acceptance metrics and the independent diagnostic probes."""

from __future__ import annotations

import argparse
import json
import math
import re
from bisect import bisect_right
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


def successful(file):
    lines = file.read_text().splitlines()
    if [line for line in lines if line.startswith("problems:")] != ["problems: none"]:
        raise ValueError(f"Missing or ambiguous completion in {file.name}")
    return lines


def metrics(file):
    (line,) = [s for s in successful(file) if s.startswith('{"n":')]
    if file.name == "retries.txt":
        if not line.endswith(" ghosts used: 1"):
            raise ValueError("Expected one ghost across retries")
        line = line.removesuffix(" ghosts used: 1")
    row = json.loads(line)
    times = [row[k] for k in ("p50", "p95", "p99", "max")]
    if (
        not all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in times)
        or times != sorted(times)
        or not row["p95"]
    ):
        raise ValueError(f"Invalid timing summary in {file.name}")
    return row


def endurance(file):
    lines = successful(file)
    minutes = [line for line in lines if " min  python" in line]
    if [int(line.split()[0]) for line in minutes] != list(range(1, 31)):
        raise ValueError("Expected minutes 1 through 30 exactly once in order")
    (total,) = [s for s in lines if s.startswith("after 5 minutes to the end:")]
    match = re.fullmatch(
        r"after 5 minutes to the end: python ([-\d.]+) %, page ([-\d.]+) %; "
        r"largest clock change within 10 minutes ([\d.]+) ms; (\d+) of (\d+) frames over 20 ms",
        total,
    )
    if not match:
        raise ValueError("Malformed endurance totals")
    rss, heap, clock = map(float, match.groups()[:3])
    late, frames = map(int, match.groups()[3:])
    counts = [re.search(r"clock ([\d.]+) ms in (\d+) s  frames (\d+), (\d+) over 20 ms", m) for m in minutes]
    if not all(counts) or min(rss, heap) < -100:
        raise ValueError("Missing minute measurements")
    if (
        max(float(m[1]) for m in counts) != clock
        or max(int(m[2]) for m in counts) != 600
        or any(int(m[3]) <= 0 or int(m[3]) < int(m[4]) for m in counts)
        or sum(int(m[3]) for m in counts) != frames
        or sum(int(m[4]) for m in counts) != late
    ):
        raise ValueError("Inconsistent frame or clock evidence")

    # Legacy RSS was printed to 1 MiB and heap to 0.1 MiB. Only reject contradictions
    # that cannot be explained by display rounding. Never infer a pass from these bounds.
    readings = [re.search(r"python ([\d.]+) MB  page ([\d.]+) MB", m) for m in minutes]
    if not all(readings):
        raise ValueError("Missing minute memory readings")
    for index, margin, reported in ((1, 0.5, rss), (2, 0.05, heap)):
        start, end = float(readings[4][index]), float(readings[-1][index])
        if min(start, end) <= margin:
            raise ValueError("Invalid memory reading")
        minimum = ((end - margin) / (start + margin) - 1) * 100
        maximum = ((end + margin) / (start - margin) - 1) * 100
        if not minimum - 0.050001 <= reported <= maximum + 0.050001:
            raise ValueError("Growth inconsistent with rounded memory readings")

    # RC3 originally logged rounded summaries only. New runs keep full precision as well.
    raw = [json.loads(s.removeprefix("APEX_MINUTE ")) for s in lines if s.startswith("APEX_MINUTE ")]
    if raw or (file.parent / "run-status").exists():
        if [r["minute"] for r in raw] != list(range(1, 31)):
            raise ValueError("Incomplete raw minute evidence")
        epochs = [r["epoch"] for r in raw]
        if not all(math.isfinite(t) for t in epochs) or any(b <= a for a, b in zip(epochs, epochs[1:])):
            raise ValueError("Invalid minute timestamps")
        for r, m in zip(raw, counts, strict=True):
            if (r["frames"], r["late"], r["span"]) != tuple(int(m[i]) for i in (3, 4, 2)):
                raise ValueError("Minute counters disagree")
            if not all(math.isfinite(r[k]) and r[k] > 0 for k in ("rss", "heap")):
                raise ValueError("Invalid memory sample")
            if not math.isfinite(r["drift"]) or r["drift"] < 0:
                raise ValueError("Invalid clock sample")

        def growth(field):
            start = raw[4][field]
            return 100 * (raw[-1][field] - start) / start

        full = growth("rss"), growth("heap"), max(r["drift"] for r in raw)
        if any(abs(a - b) > 0.050001 for a, b in zip(full, (rss, heap, clock), strict=True)):
            raise ValueError("Summary disagrees with raw evidence")
        rss, heap, clock = full
    return minutes[-1], clock, late, frames, rss, heap, raw


def retry_audit(file):
    logs = [s for s in file.read_text().splitlines() if s.startswith("RETRY_AUDIT ")]
    if len(logs) != 1:
        return False
    row = json.loads(logs[0].removeprefix("RETRY_AUDIT "))
    base = row["final"].rsplit(".", 1)[0]
    keys = [f"r{i}" for i in range(1, 101)]
    attempts = [f"{base}.{i}" for i in range(1, 101)]
    return (
        bool(base)
        and row["requests"] == keys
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
    # Absence is allowed for historical runs, which predate the harness marker.
    status = folder / "run-status"
    if status.exists() and status.read_text().strip() != "complete":
        raise ValueError("Harness did not complete successfully")
    last, clock, late, frames, rss, heap, raw = endurance(folder / "endurance.txt")
    browser = probes(folder / "endurance.txt")
    windows = [r for r in browser if r["event"] == "window"]
    if (
        len(windows) < 180
        or not any(w["low"] is not None for w in windows)
        or any(b["epoch"] <= a["epoch"] for a, b in zip(windows, windows[1:]))
    ):
        raise ValueError("Incomplete or unordered ten-second probe windows")
    observed = (folder / "worker.jsonl").exists()
    worker = [r for r in rows(folder / "worker.jsonl") if r["epoch"] <= browser[-1]["epoch"]] if observed else []
    ticks = [r for r in worker if r["event"] == "tick"]
    host = rows(folder / "endurance.jsonl")
    if (
        len(host) < len(windows)
        or host[0]["epoch"] > windows[0]["epoch"]
        or host[-1]["epoch"] < windows[-1]["epoch"] - 2
    ):
        raise ValueError("Incomplete host timeline")
    epochs = [r["epoch"] for r in host]
    if any(bisect_right(epochs, a["epoch"]) == bisect_right(epochs, b["epoch"]) for a, b in zip(windows, windows[1:])):
        raise ValueError("Missing host samples for a probe interval")
    pids = [p["pid"] for p in host[0]["processes"]]
    # Direct runs include a native launcher before the Python service and its four children.
    if len(pids) not in (5, 6) or len(set(pids)) != len(pids):
        raise ValueError("Incomplete process tree")
    for sample in host:
        if [p["pid"] for p in sample["processes"]] != pids:
            raise ValueError("Process coverage changed")
    for r in raw:
        if (
            set(r["rssKiB"]) != set(map(str, pids[-5:]))
            or not all(v > 0 for v in r["rssKiB"].values())
            or sum(r["rssKiB"].values()) / 1024 != r["rss"]
        ):
            raise ValueError("RSS population or sum disagrees with minute sample")
    utilization = []
    memory = []
    for previous, current in zip(host, host[1:]):
        elapsed = [end - start for start, end in zip(previous["host_ticks"], current["host_ticks"], strict=True)]
        if current["epoch"] <= previous["epoch"] or min(elapsed) < 0 or not sum(elapsed):
            raise ValueError("Invalid host sampling interval")
        utilization.append(100 * (1 - elapsed[2] / sum(elapsed)))
        memory.append(sum(p["footprint"] for p in current["processes"][-5:]) / 1e6)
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
        inclusive_clock=clock <= 50,
        frames=late / frames <= 0.01,
        keys=keys["n"] == 500 and keys["p95"] <= 80,
        retries=retries["n"] == 100 and retries["p95"] <= 250,
        exact_restarts=retry_audit(folder / "retries.txt"),
        python_growth=rss <= 10,
        page_growth=heap <= 10,
    )
    return dict(
        acceptance=passed,
        inclusive_clock_ms=clock,
        frames=frames,
        over_20_ms=late,
        growth_percent=dict(python=rss, page=heap),
        last_minute=last,
        precision="raw" if raw else "legacy-rounded",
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
    results = {}
    failed = False
    for folder in args.folders:
        # Keep the single-run API. Paths distinguish equal basenames, even across deeper nested suites.
        name = folder.name if len(args.folders) == 1 else str(folder)
        key = name
        count = 1
        while key in results:
            count += 1
            key = f"{name} #{count}"
        try:
            result = summarize(folder)
            json.dumps(result, allow_nan=False)
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError) as error:
            result = dict(acceptance={"evidence": False}, error=f"{type(error).__name__}: {error}")
        results[key] = result
        if not all(result["acceptance"].values()):
            failed = True
    print(json.dumps(results, indent=2, allow_nan=False))
    if failed:
        raise SystemExit(1)
