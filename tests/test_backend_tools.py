"""The tools that compare or reuse laps of different backends: they never mix them up, and never compare what is not the same. See docs/backends.md."""

import dataclasses
import json

import numpy as np
import pytest

from backend.adapters.pilot.drivers import SLIP_MPC, SLIP_RL, DriverSpec
from backend.race.event import software
from tools import calibrate, measure_backends

LEARNED = DriverSpec(SLIP_RL, 2)


@pytest.fixture
def use(monkeypatch):
    def use(mpc="fast", policy="numpy"):
        monkeypatch.setenv("CAR_GAME_MPC", mpc)
        monkeypatch.setenv("CAR_GAME_POLICY", policy)

    monkeypatch.setattr(calibrate, "software", lambda: dict(racing="r"))  # PyTorch need not be here
    use()
    yield use
    software.cache_clear()


# --- calibration


def row(spec, **more):
    return dict(track="Spa", direction="forward", grip=1.0, driver=dataclasses.asdict(spec), **calibrate.version(spec), **more)


def test_laps_of_different_backends_have_different_keys(use):
    learned, alone = {}, {}
    for mpc in ("fast", "equality", "reference"):
        for policy in ("numpy", "sb3"):
            use(mpc, policy)
            learned[mpc, policy] = calibrate.key(json.loads(json.dumps(row(LEARNED))))  # as it comes back from the file
            alone[mpc, policy] = calibrate.key(row(DriverSpec(SLIP_MPC)))
            assert learned[mpc, policy] == calibrate.key(row(LEARNED, time=1.0))
    assert len(set(learned.values())) == 6
    assert len(set(alone.values())) == 3 and all(alone[m, "numpy"] == alone[m, "sb3"] for m, _ in alone)  # the MPC alone has no policy


class Here:
    """A pool that works in this process."""

    def __init__(self, *_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def Pool(self, _):  # noqa: N802
        return self

    def imap_unordered(self, f, jobs, chunksize):
        return map(f, jobs)


@pytest.fixture
def calibration(use, tmp_path, monkeypatch):
    """Runs tools.calibrate on one track with laps that cost nothing; says how many it drove."""
    driven = []

    def one(job):
        (track, direction, grip), spec = job
        driven.append(spec)
        time = (100 if calibrate.backends_of(spec)["mpc"] == "fast" else 200) - 5 * spec.v_cap
        return dict(track=track, direction=direction, grip=grip, driver=dataclasses.asdict(spec), **calibrate.version(spec), outcome="finished", valid=True, reason=None, time=time, fallbacks=0)

    (tmp_path / "docs").mkdir()
    (tmp_path / "levels.json").write_text("{}")
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(calibrate, "one", one)
    monkeypatch.setattr(calibrate, "TRACKS", tmp_path)
    monkeypatch.setattr(calibrate, "REPO", tmp_path)
    monkeypatch.setattr(calibrate.multiprocessing, "get_context", Here)

    def run(*options):
        driven.clear()
        monkeypatch.setattr("sys.argv", ["calibrate", "--tracks", "Spielberg", *options])
        return calibrate.main(), len(driven)

    run.levels, run.laps = tmp_path / "levels.json", tmp_path / "home/calibration.jsonl"
    return run


def test_calibration_drives_again_for_another_backend_and_only_then(use, calibration):
    times = lambda: {q["time"] for z in json.loads(calibration.levels.read_text()).values() for q in z}
    assert calibration() == (0, 78)
    fast = calibration.levels.read_text()
    assert max(times()) < 100 and calibration() == (0, 0)
    use("equality")
    assert calibration() == (0, 78) and min(times()) > 100  # its levels come from its own laps alone
    use("fast")
    assert calibration() == (0, 0) and calibration.levels.read_text() == fast
    assert calibration("--publish") == (0, 0) and calibration.levels.read_text() == fast
    assert len(calibration.laps.read_text().splitlines()) == 156


def test_laps_from_before_the_backends_were_noted_are_kept_but_not_used(calibration):
    calibration()
    old = [json.dumps({k: v for k, v in json.loads(r).items() if k != "backends"}) for r in calibration.laps.read_text().splitlines()]
    calibration.laps.write_text("\n".join(old) + "\n")
    assert calibration() == (0, 78)
    assert calibration.laps.read_text().splitlines()[:78] == old


def test_levels_are_never_replaced_by_fewer(use, calibration, capsys):
    calibration()
    before = calibration.levels.read_text()
    use("equality")
    assert calibration("--publish") == (1, 0) and "6 of its conditions" in capsys.readouterr().err
    assert calibration.levels.read_text() == before


def test_calibration_does_not_start_with_a_wrong_choice(use, calibration, capsys):
    use("shifted")
    with pytest.raises(SystemExit) as e:
        calibration()
    assert e.value.code == 2 and "CAR_GAME_MPC=shifted: choose from" in capsys.readouterr().err and not calibration.laps.exists()


# --- measurements


def lap(track="Spa", level="expert", **more):
    return dict(track=track, direction="forward", grip=1.0, level=level, driver=dict(controller="slip-mpc", v_cap=9 if level == "-" else 8), published=None,
                outcome="finished", valid=True, time=60.0, ended=60.0, fallbacks=0) | more


def measured(d, laps, rounds=(0, 1), cases=("a", "b"), slow=0.009):
    """What ``laps``, ``times`` and ``start`` leave behind. One decision in round 0 is slow."""
    d.mkdir()
    (d / "laps.jsonl").write_text("".join(json.dumps(r) + "\n" for r in laps))
    for r in laps:
        if r["level"] != "-" and r["outcome"] != "error":
            np.savez(d / f"{r['track']}-forward-1-{r['level']}.npz", t=np.zeros((5, 12)))
    for k in rounds:
        act = np.full(4 * len(cases), 0.001)
        act[1] = slow if k == 0 else 0.001
        np.savez(d / f"times{k}.npz", took=[1.0] * len(cases), n=[4] * len(cases), act=act, learned=[False, True, False][:len(cases)], case=cases)
        (d / f"start{k}.json").write_text(json.dumps(dict.fromkeys(("menu", "course", "ghost", "first", "second", "race_ready", "memory"), 1.0)))
    return d


@pytest.fixture
def compare(monkeypatch, capsys):
    def compare(*runs):
        monkeypatch.setattr("sys.argv", ["measure_backends", "compare", *map(str, runs)])
        status, (out, err) = measure_backends.main(), capsys.readouterr()
        return status, out, err

    return compare


def cells(out, table, name):
    """{heading: cell} of one run in the table that has this heading."""
    lines = out.splitlines()
    k = next(k for k, z in enumerate(lines) if f"| {table}" in z)
    mine = next(z for z in lines[k:] if z.startswith(f"| {name} |"))
    return dict(zip((c.strip() for c in lines[k].split("|")), (c.strip() for c in mine.split("|"))))


def test_runs_of_the_same_cases_are_compared(compare, tmp_path):
    a, b = (measured(tmp_path / n, [lap(), lap("Monza")]) for n in "ab")
    status, out, err = compare(a, b)
    assert status == 0 and "All runs did the same" in out and not err
    z = cells(out, "Laps", "b")
    assert (z["Laps"], z["Errors"], z["Other end"], z["Same to the last bit"]) == ("2", "0", "0 of 2", "2 of 2")


@pytest.mark.parametrize("first, second, text", [
    ([lap(), lap("Monza")], [lap()], "b: 1 of 2 cases missing: Monza forward 1 "),
    ([lap()], [lap(), lap("Monza")], "a: 1 of 2 cases missing: Monza forward 1 "),
    ([lap()], [lap(), lap()], "b: 1 of 1 cases there more than once: Spa forward 1 "),
    ([lap()], [], "b: 1 of 1 cases missing: Spa"),
    ([lap()], [lap(grip=0.8)], "b: 1 of 2 cases missing: Spa forward 1 "),  # as many, but others
])
def test_other_cases_are_reported(compare, tmp_path, first, second, text):
    status, out, _ = compare(measured(tmp_path / "a", first), measured(tmp_path / "b", second))
    assert status == 1 and text in out and "All runs did the same" not in out


def test_only_the_levels_can_be_compared(compare, tmp_path):
    a, b = measured(tmp_path / "a", [lap()]), measured(tmp_path / "b", [lap(), lap(level="-")])
    assert compare(a, b)[0] == 1
    assert compare("--levels", a, b)[0] == 0


def test_errors_are_reported(compare, tmp_path):
    a, b = measured(tmp_path / "a", [lap()]), measured(tmp_path / "b", [lap(outcome="error", valid=False, time=None, reason="OSError: gone")])
    status, out, err = compare(a, b)
    assert status == 1 and "b: error: Spa forward 1 " in out and "OSError: gone" in out and cells(out, "Laps", "b")["Errors"] == "1"


def test_other_fallbacks_are_reported_even_if_the_lap_ends_the_same(compare, tmp_path):
    a, b = measured(tmp_path / "a", [lap(fallbacks=1), lap("Monza")]), measured(tmp_path / "b", [lap(), lap("Monza", fallbacks=1)])
    status, out, err = compare(a, b)
    z = cells(out, "Laps", "b")
    assert status == 0 and z["Fallbacks of the solver"] == "1" and z["Cases with another number of them"] == "2 of 2"  # as many in all, but elsewhere
    assert "b: other fallbacks: Spa" in err and "1 -> 0" in err and "0 -> 1" in err


def test_a_lost_recording_is_reported(compare, tmp_path):
    a, b = (measured(tmp_path / n, [lap(), lap("Monza")]) for n in "ab")
    (b / "Spa-forward-1-expert.npz").unlink()
    status, out, _ = compare(a, b)
    assert status == 1 and "no recording Spa-forward-1-expert.npz in b" in out and cells(out, "Laps", "b")["Same to the last bit"] == "1 of 1"


def test_the_raw_maximum_is_shown_beside_the_one_that_comes_back(compare, tmp_path):
    a, b = measured(tmp_path / "a", [lap()], rounds=(0, 1, 2)), measured(tmp_path / "b", [lap()], rounds=(0, 1, 2), slow=0.02)
    status, out, _ = compare(a, b)
    z = cells(out, "Decision, median", "b")
    assert status == 0 and (z["largest that comes back"], z["largest of all, raw"]) == ("1.00", "20.00")


@pytest.mark.parametrize("other, text", [
    (dict(rounds=(0,)), "b: 1 of 2 rounds of times missing: times1"),
    (dict(rounds=(0,)), "b: 1 of 2 rounds of starts missing: start1"),
    (dict(rounds=()), "b: 2 of 2 rounds of times missing"),
    (dict(cases=("a", "c")), "b: 1 of 3 timed cases missing: b"),
    (dict(cases=("a",)), "b: 1 of 2 timed cases missing: b"),
    (dict(cases=("a", "a")), "b: 1 of 2 timed cases there more than once: a"),
])
def test_other_timed_cases_and_rounds_are_reported(compare, tmp_path, other, text):
    status, out, _ = compare(measured(tmp_path / "a", [lap()]), measured(tmp_path / "b", [lap()], **other))
    assert status == 1 and text in out


def test_times_that_do_not_say_what_they_timed_are_not_used(compare, tmp_path):
    a, b = (measured(tmp_path / n, [lap()]) for n in "ab")
    z = dict(np.load(b / "times0.npz"))
    z.pop("case")
    np.savez(b / "times0.npz", **z)
    status, out, _ = compare(a, b)
    assert status == 1 and "b: times0 do not say which cases they timed" in out


def test_an_empty_run_is_an_error(compare, tmp_path):
    status, _, err = compare(measured(tmp_path / "a", [lap()]), tmp_path / "gone")
    assert status == 1 and "Nothing was measured in" in err and "gone" in err


def test_what_times_writes_can_be_compared(use, compare, tmp_path, monkeypatch):
    """The real thing, on one short lap: the file names its cases as ``laps`` does."""
    level = next(j for j in measure_backends.levels() if j[:4] == ("Spielberg", "reverse", 1.0, "expert"))
    monkeypatch.setattr(measure_backends, "levels", lambda: [level])
    for n in "ab":
        monkeypatch.setattr("sys.argv", ["measure_backends", "times", "--out", str(tmp_path / n)])
        assert not measure_backends.main()
    assert compare(tmp_path / "a", tmp_path / "b")[0] == 0
    assert np.load(tmp_path / "a/times0.npz")["case"].tolist() == [measure_backends.case(dict(zip(measure_backends.FIELDS, level)))]
