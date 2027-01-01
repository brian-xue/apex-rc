"""Exercise the actual CLI, including optimized Python and colliding input names."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/player_bench/report.py"


def evidence(root, name, growth=0, precise=False):
    path = root / name / "player"
    path.mkdir(parents=True)
    host = []
    lines = []
    for t in range(1801):
        host.append(
            json.dumps(
                dict(epoch=t, host_ticks=[t, 0, t, 0], processes=[dict(pid=i, footprint=100) for i in range(1, 6)])
            )
        )
        if t and not t % 10:
            probe = dict(event="window", epoch=t, low=1, segment=1, timer=1, frame=1, long=0)
            lines.append("APEX_PROBE " + json.dumps(probe))
        if t and not t % 60:
            m = t // 60
            if precise:
                rss = 100 + (growth if m == 30 else 0)
                row = dict(
                    minute=m,
                    epoch=t,
                    rss=rss,
                    heap=10,
                    drift=1,
                    frames=100,
                    late=0,
                    span=min(t, 600),
                    rssKiB={str(i): (rss - 4) * 1024 if i == 1 else 1024 for i in range(1, 6)},
                )
                lines.append("APEX_MINUTE " + json.dumps(row))
            lines.append(
                f"{m:2} min  python {100 + (growth if m == 30 else 0):.0f} MB  page 10.0 MB  run 1 lap 1  crashes 0 stops 0  "
                f"clock 1.0 ms in {min(t, 600)} s  frames 100, 0 over 20 ms, longest 16 ms"
            )
    lines.append(
        f"after 5 minutes to the end: python {growth:.1f} %, page 0.0 %; "
        "largest clock change within 10 minutes 1.0 ms; 0 of 3000 frames over 20 ms"
    )
    (path / "endurance.txt").write_text("\n".join([*lines, "problems: none", ""]))
    (path / "endurance.jsonl").write_text("\n".join(host))
    keys = [f"r{i}" for i in range(1, 101)]
    ids = [f"race.{i}" for i in range(1, 101)]
    audit = json.dumps(dict(requests=keys, receipts=list(zip(keys, ids)), attempts=ids, final=ids[-1]))
    for task, n in [("latency", 500), ("retries", 100)]:
        summary = json.dumps(dict(n=n, p50=1, p95=2, p99=3, max=4))
        if task == "retries":
            summary += f" ghosts used: 1\nRETRY_AUDIT {audit}"
        (path / f"{task}.txt").write_text(f"{summary}\nproblems: none\n")
    return path


def report(*folders, status):
    result = subprocess.run([sys.executable, "-IBO", SCRIPT, *folders], capture_output=True, text=True)
    assert result.returncode == status, result.stderr or result.stdout[:500]
    data = json.loads(result.stdout)
    assert len(data) == len(folders)
    return list(data.values())


@pytest.mark.parametrize("reverse", [True, False])
def test_failure_survives_duplicate_names(tmp_path, reverse):
    pair = [evidence(tmp_path, "direct-1", 13.1), evidence(tmp_path, "direct-2", -41.4)]
    results = report(*(pair[::-1] if reverse else pair), status=1)
    assert sorted(row["acceptance"]["python_growth"] for row in results) == [False, True]


def test_all_pass_and_no_argument_is_lost(tmp_path):
    first = evidence(tmp_path, "one", 10)
    second = evidence(tmp_path, "two", 0, precise=True)
    rows = report(first, second, first, status=0)
    assert all(all(r["acceptance"].values()) for r in rows)


@pytest.mark.parametrize(
    ("file", "before", "after"),
    [
        ("endurance.txt", " 5 min  python", " 4 min  python"),
        ("endurance.txt", "APEX_PROBE", "MISSING"),
        ("endurance.txt", "0 of 3000", "0 of 2999"),
        ("endurance.txt", "problems: none", "problems: none\nproblems: failed"),
        ("endurance.jsonl", "", ""),
        ("retries.txt", "RETRY_AUDIT", "MISSING"),
        ("retries.txt", "ghosts used: 1", "ghosts used: 2"),
        ("latency.txt", "", ""),
        ("latency.txt", '"p95": 2', '"p95": -1'),
    ],
)
def test_incomplete_evidence_retains_other_runs(tmp_path, file, before, after):
    bad = evidence(tmp_path, "bad")
    target = bad / file
    if before:
        target.write_text(target.read_text().replace(before, after, 1))
    else:
        target.unlink()
    failed, good = report(bad, evidence(tmp_path, "good"), status=1)
    assert not all(failed["acceptance"].values())
    assert all(good["acceptance"].values())


def test_growth_above_limit_does_not_round_down(tmp_path):
    (result,) = report(evidence(tmp_path, "precise", 10.04, precise=True), status=1)
    assert not result["acceptance"]["python_growth"]


def test_clock_near_limit_and_harness_status(tmp_path):
    precise = evidence(tmp_path, "clock", precise=True)
    file = precise / "endurance.txt"
    file.write_text(
        file.read_text()
        .replace('"drift": 1', '"drift": 50.04', 1)
        .replace("clock 1.0 ms", "clock 50.0 ms", 1)
        .replace("10 minutes 1.0 ms", "10 minutes 50.0 ms")
    )
    bad = evidence(tmp_path, "interrupted")
    (bad / "run-status").write_text("incomplete")
    clock, interrupted = report(precise, bad, status=1)
    assert not clock["acceptance"]["inclusive_clock"]
    assert "Harness" in interrupted["error"]


def test_incomplete_raw_minutes_cannot_fall_back_to_display_values(tmp_path):
    path = evidence(tmp_path, "partial", precise=True)
    file = path / "endurance.txt"
    file.write_text(file.read_text().replace("APEX_MINUTE ", "missing ", 1))
    (only,) = report(path, status=1)
    assert "Incomplete raw" in only["error"]


@pytest.mark.parametrize("damage", ["raw", "timestamp", "hole", "legacy", "zero"])
def test_missing_or_contradictory_measurements(tmp_path, damage):
    path = evidence(tmp_path, "damaged", precise=damage != "legacy")
    file = path / "endurance.txt"
    if damage == "raw":
        (path / "run-status").write_text("complete")
        file.write_text(file.read_text().replace("APEX_MINUTE ", "missing "))
    elif damage == "timestamp":
        file.write_text(file.read_text().replace('"epoch": 120, "rss"', '"epoch": 60, "rss"'))
    elif damage == "hole":
        file = path / "endurance.jsonl"
        rows = file.read_text().splitlines(keepends=True)
        file.write_text("".join(rows[:600] + rows[1200:]))
    elif damage == "legacy":
        file.write_text(file.read_text().replace("30 min  python 100 MB", "30 min  python 140 MB"))
    else:
        file = path / "latency.txt"
        file.write_text(file.read_text().replace('"p50": 1, "p95": 2', '"p50": 0, "p95": 0'))
    (result,) = report(path, status=1)
    assert not all(result["acceptance"].values())
