"""Summarize first and second launches, plus throughput on the paired, warmed laps."""

import argparse
import json
from pathlib import Path
from statistics import median

import numpy as np


def startup(base, label):
    rows = []
    for i in range(3):
        lines = (base / "logs" / f"startup-{label}-{i}.jsonl").read_text().splitlines()
        pair = [json.loads(line) for line in lines]
        assert [p["round"] for p in pair] == [1, 2]
        assert pair[0]["ghost"] == pair[1]["ghost"]
        for row in pair:
            for stage in ("idle", "memory"):
                processes = row[stage]["processes"]
                assert len(processes) == (6 if label == "player" else 5)
                row[stage + "_MB"] = sum(p["footprint"] for p in processes) / 1e6
        rows.extend(pair)
    cols = ("menu", "prepare", "total", "cached", "stop", "idle_MB", "memory_MB")
    return {
        phase: {key: median(r[key] for r in rows if r["round"] == i) for key in cols}
        for i, phase in [(1, "first"), (2, "repeat")]
    }


def throughput(base, label):
    seconds, actions, drivers = [], [], []
    for i in range(3):
        with np.load(base / "bench" / label / f"times{i}.npz", allow_pickle=False) as data:
            seconds.append(float(data["took"].sum()))
            actions.append(data["act"])
            drivers.append(data["case"].tolist())
    assert drivers[0] == drivers[1] == drivers[2]
    decisions = np.median(actions, axis=0)
    return dict(
        rounds=len(seconds),
        ghosts_per_round=len(drivers[0]),
        decisions_per_round=len(decisions),
        ghost_seconds_by_round=seconds,
        mean_ghost_seconds=median(seconds) / len(drivers[0]),
        decisions_per_wall_second_including_simulation=len(decisions) / median(seconds),
        decision_ms_p50_p95_p99=np.percentile(decisions * 1000, [50, 95, 99]).tolist(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    data = {}
    for label in ("main", "player"):
        data[label] = dict(startup=startup(args.folder, label), warm=throughput(args.folder, label))
    print(json.dumps(data, indent=2))
