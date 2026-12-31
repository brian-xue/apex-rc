"""A measurement that is not complete says so. Else a race in which somebody was missing, or of which half was not written down, would pass as a good one."""

import argparse
import asyncio
import contextlib
import dataclasses
import http.server
import json
import pathlib
import sqlite3
import sys
import threading
import time

import numpy as np
import pytest

from tools import complete, measure_sessions
from tools.measure_sessions import (
    LIMITS,
    Host,
    at_most,
    beside_host,
    felt,
    looks,
    moments,
    shown,
    ticks,
    until,
    verdict,
)

T0, SECONDS = 1000.0, 60.0


def person(without=lambda t: False, countdown_s=3.0, lap_s=27.0, **more):
    """Laps without a break, one state every 10 ms, and what the simulation has written down. ``without(t)``: these states never came."""
    came, races = [], []
    for n in range(int(SECONDS / (countdown_s + lap_s))):
        ticks = np.arange(-round(countdown_s * 100) + 1, round(lap_s * 100) + 1)
        t = T0 + n * (countdown_s + lap_s) + 0.01 * np.arange(len(ticks))
        came += [x for a, k in zip(t, ticks, strict=True) if not without(a - T0) for x in (a, n, k)]
        races.append(dict(late=[[n, k - 1, 0.001, a] for a, k in zip(t, ticks, strict=True)], work=[[n, k, 0.001, a] for a, k in zip(t, ticks, strict=True)]))
    log = dict(races=[dict(late=[x for r in races for x in r["late"]], work=[x for r in races for x in r["work"]])])
    return dict(dict(came=came, events=[], laps=[dict(t=T0 + 30, attempt="a", saved=True, error=None)], ready_s=1.0, closed=None, silent=False), **more), log


def took_part(z, log):
    return complete.took_part("person 1", z, T0, T0 + SECONDS, log)


def test_somebody_who_drives_all_the_time():
    assert took_part(*person()) == []
    assert took_part(*person(without=lambda t: 20 < t < 20.03)) == []  # that is for the limits to judge


@pytest.mark.parametrize("what, change", {
    "no state for": dict(without=lambda t: 30 < t < 32.5),
    "no state for 5": dict(without=lambda t: t > 9),  # gone, and nobody has said so
    "no state for 15": dict(without=lambda t: t < 15),  # came late
    "states in": dict(without=lambda t: t % 1 < 0.1),  # never silent for long, but a tenth is missing
    "no states": dict(without=lambda t: True),
    "drove during": dict(countdown_s=9.0, lap_s=21.0),
    "connection was ended": dict(closed=(1006, "")),
    "nothing was heard": dict(silent=True),
    "was not saved: disk full": dict(laps=[dict(t=T0, attempt="a", saved=False, error="disk full")]),
}.items())
def test_somebody_who_was_not_there_all_the_time(what, change):
    assert any(what in p for p in took_part(*person(**change)))


def test_the_times_of_all_ticks_are_there():
    z, log = person()
    assert any("no times" in p for p in took_part(z, None))
    for name in ("late", "work"):
        cut = dict(races=[dict(log["races"][0], **{name: log["races"][0][name][:-500]})])
        assert any("not written down 500 ticks" in p and name in p for p in took_part(z, cut)), name
    late = [x for x in log["races"][0]["late"] if (x[0], x[1]) != (0, 3)]
    assert any("first ten" in p for p in took_part(z, dict(races=[dict(log["races"][0], late=late)])))
    assert took_part(z, dict(races=[]))


def test_a_silence_counts_also_across_the_edge():
    """A gap that begins while something happens and ends after it, a state that never came, and a race that began anew."""
    z, _ = person(without=lambda t: 10 < t < 10.5)
    assert felt(z, T0 + 8, T0 + 9)["gap_ms"]["max"] == pytest.approx(10, abs=0.1)
    assert felt(z, T0 + 9, T0 + 10.2)["gap_ms"]["max"] > 490 and felt(z, T0 + 10.3, T0 + 11)["gap_ms"]["max"] > 490
    assert felt(z)["lost"] == 49 and felt(z)["late_states_percent"] == pytest.approx(100 * 49 / 6000, abs=0.01)


def test_a_number_that_is_missing_is_never_good_enough():
    nan = float("nan")
    for memory, first in ((nan, (1, 1)), (1500, (nan, 1)), (1500, (1, nan))):
        out = dict(ticks=[dict(late_ms=dict(p99=1, max=3), first_ten_late_ms=f) for f in first], people=[dict(late_states_percent=0, pauses=[])] * 2, memory_mb=memory)
        assert [v["what"] for v in verdict(out) if not v["good"]] == ["memory_mb" if first == (1, 1) else "first_ten_ticks_late_ms"]


# ---------------------------------------------------------------- unrounded
def results(**worst):
    """What a race and the checks give, all of it far below the limits, apart from ``worst``."""
    w = dict(dict.fromkeys(LIMITS, 0.0), **worst)
    ticks = [dict(late_ms=dict(p99=w["tick_late_p99_ms"], max=w["tick_late_max_ms"]), first_ten_late_ms=w["first_ten_ticks_late_ms"])]
    return (dict(ticks=ticks, people=[dict(late_states_percent=w["late_states_percent"], pauses=[0] * int(w["pauses"]))], memory_mb=w["memory_mb"]),
            dict(ticks=ticks, beside=dict(x=w["gap_ms"]), refused_after_s=w["refused_after_s"], freed_after_s=w["freed_after_s"], other=dict(pauses=[0] * int(w["pauses"])), laps=dict(pauses=0)))


@pytest.mark.parametrize("name", LIMITS)
def test_every_limit_is_exact(name):
    """On the limit is good, and the smallest step beyond it is not, however it looks when it is printed."""
    bad = lambda x: {v["what"] for z in results(**{name: x}) for v in verdict(z) if not v["good"]}  # noqa: E731
    assert bad(LIMITS[name]) == set()
    assert bad(1 if name == "pauses" else np.nextafter(LIMITS[name], np.inf)) == {name}


def test_the_limits_are_the_ones_that_were_agreed():
    assert LIMITS == dict(tick_late_p99_ms=2, tick_late_max_ms=10, late_states_percent=0.1, pauses=0, first_ten_ticks_late_ms=10, gap_ms=30, refused_after_s=2, freed_after_s=10, memory_mb=2000)


@pytest.mark.parametrize("late_s, name", [(0.0020004, "tick_late_p99_ms"), (0.0100004, "tick_late_max_ms"), (0.0100004, "first_ten_ticks_late_ms")])
def test_ticks_are_not_rounded_on_the_way(tmp_path, late_s, name):
    late = [[0, k, late_s if name != "tick_late_max_ms" or k == 500 else 0.0, 0.0] for k in range(1000)]
    (tmp_path / "ticks-1.json").write_text(json.dumps(dict(races=[dict(late=late, work=[[0, k, 0.001, 0.0] for k in range(1000)])], collected=[])))
    race, _ = results()
    v = {v["what"]: v for v in verdict(dict(race, ticks=ticks(tmp_path)))}[name]
    assert not v["good"] and v["worst"] == pytest.approx(late_s * 1e3, abs=1e-9)
    assert shown(v).split()[2] == str(v["worst"])  # and not "10.000 of at most 10"


def test_states_and_gaps_are_not_rounded_on_the_way():
    z, _ = person(without=lambda t: 10 <= t < 10.0601 - 1e-6 or 40 < t < 40.0001)
    late = felt(z)["late_states_percent"]
    n = felt(z)["states"] + felt(z)["lost"]
    assert late == 100 * felt(z)["lost"] / n
    z = dict(z, came=[x for k in range(500) for x in (T0 + 0.01 * k + (0.02004 if k >= 250 else 0), 0, k)])
    assert felt(z)["gap_ms"]["max"] == pytest.approx(30.04, abs=1e-6)  # was 30.0, and within the limit


def test_memory_is_not_rounded_on_the_way(monkeypatch):
    from tools import measure_load
    files = {"/proc/7/stat": "7 (python) S 1 7", "/proc/7/smaps_rollup": "Rss: 9 kB\nPss: 2048400 kB\n"}
    monkeypatch.setattr(measure_load, "LINUX", True)
    monkeypatch.setattr(measure_load.pathlib.Path, "glob", lambda self, _: [pathlib.Path("/proc/7/stat")])
    monkeypatch.setattr(measure_load.pathlib.Path, "read_text", lambda self: files[str(self)])
    monkeypatch.setitem(measure_load.SERVICES, "x", 7)
    assert measure_load.memory("x") == [2048400 / 1024] and 2000 < sum(measure_load.memory("x")) < 2000.5


# ---------------------------------------------------------------- what else is told
def written(folder, late, work):
    (folder / "ticks-1.json").write_text(json.dumps(dict(races=[dict(late=late, work=work)], collected=[])))
    return folder


def test_the_work_before_a_late_tick_is_that_of_the_tick_before(tmp_path):
    """The simulation writes down how late tick k is with the number k, and its work after it, with k + 1."""
    late = [[0, k, 0.012 if k == 7 else 0.0, T0 + 0.01 * k] for k in range(10)]
    work = [[0, k + 1, 0.001 * (k + 1), T0 + 0.01 * k] for k in range(10)]  # tick 6 took 7 ms
    (m,) = moments(dict(began=T0 - 1, made=[], heard=[]), written(tmp_path, late, work))
    assert (m["tick"], m["work_before_ms"], m["ms"]) == (7, 7.0, 12.0)


def test_late_ticks_are_told_also_beside_longer_gaps(tmp_path):
    late = [[0, 100 * k, 0.011, T0 + k] for k in range(5)]
    came = [x for k in range(60) for x in (T0 + 0.05 * k, 0, k)]
    kinds = [m["what"] for m in moments(dict(began=T0 - 1, made=[], heard=[dict(came=came)]), written(tmp_path, late, []))]
    assert kinds.count("tick") == 5 and kinds.count("gap") == 40


def host(at, taken):
    h = Host()
    h.at.extend(at)
    h.taken.extend(taken)
    return h


def test_what_the_host_took_away():
    h = host([10.0, 10.1, 10.2, 10.3, 10.4], [500, 500, 530, 530, 540])
    assert h(10.15, 10.16) == 30 and h(10.31, 10.32) == 10 and h(0, 99) == 40 and Host()(0, 99) == 0


def test_the_host_explains_but_excuses_nothing(tmp_path):
    late = [[0, k, 0.012 if k in (50, 90) else 0.001, T0 + 0.01 * k] for k in range(100)]
    h = host([T0 + 0.1 * k for k in range(-2, 12)], [0] * 7 + [100] * 7)
    z = beside_host(written(tmp_path, late, []), T0, T0 + 1, h)
    assert (z["taken"]["more_than_10_ms"], z["else"]["more_than_10_ms"]) == (1, 1) and z["taken"]["late_ms"]["n"] + z["else"]["late_ms"]["n"] == 100
    assert ticks(tmp_path)[0]["late_ms"]["max"] == pytest.approx(12) and ticks(tmp_path)[0]["more_than_10_ms"] == 2  # what the verdict looks at


def test_the_memory_is_read_as_often_as_before(monkeypatch):
    """One process after the other now, but each of them every time."""
    monkeypatch.setattr(measure_sessions, "family", lambda _: {1, 2, 3})
    monkeypatch.setattr(measure_sessions, "takes", lambda pid: [100.0 * pid])
    monkeypatch.setattr(measure_sessions, "behind_the_game", lambda: None)
    now, at = [50.0], []
    monkeypatch.setattr(measure_sessions, "perf_counter", lambda: now[0])
    monkeypatch.setattr(measure_sessions.time, "sleep", lambda s: (at.append(s), now.__setitem__(0, now[0] + s)))
    used = looks("x", 600, 10)
    assert used == [[100.0, 200.0, 300.0]] * 60 and complete.measured(used, 3, 600, 10) == []
    assert now[0] == pytest.approx(650.3) and at[:5] == pytest.approx([10, 0.1, 0.1, 0.1, 9.7])


def test_from_an_input_to_the_state_that_knows_it():
    z, _ = person()
    assert felt(dict(z, answered=[T0 + 1, 0.012, T0 + 2, 0.018]))["input_ms"]["max"] == pytest.approx(18) and felt(z)["input_ms"] == {}


# ---------------------------------------------------------------- nothing waits for ever
def test_whoever_waits_says_for_what_and_gives_up():
    t, asked = time.monotonic(), []
    with pytest.raises(TimeoutError, match="the place took more than 0.3 s"):
        asyncio.run(until("the place", 0.3, lambda: asked.append(1)))
    assert len(asked) > 2 and time.monotonic() - t < 2
    asyncio.run(until("the place", 0.3, lambda: True))


@pytest.mark.parametrize("wait", [lambda: time.sleep(20), lambda: asyncio.run(asyncio.sleep(20)), lambda: asyncio.run(until("x", 20, lambda: False))], ids=["asleep", "in asyncio", "in a thread"])
def test_all_of_it_has_an_end(wait):
    t = time.monotonic()
    with pytest.raises(SystemExit, match="the measurement took more than 0.4 s"), at_most(0.4):
        wait()
    assert time.monotonic() - t < 3
    time.sleep(0.5)  # and then it is really over
    with at_most(0.2):
        pass
    time.sleep(0.3)


class Stuck(http.server.BaseHTTPRequestHandler):
    """A game of which one part never comes: ``path`` -> what it says for ever."""
    says = {}

    def do_GET(self):
        code, z = next((z for p, z in self.says.items() if self.path.startswith(p)), (404, {}))
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(z).encode())

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.do_GET()

    def log_message(self, *_):
        pass


@pytest.fixture
def stuck():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stuck)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


UP, DOWN = dict(places=[1, 2], up=[True, True], builder=3, packer=4), dict(places=[1, 2], up=[True, False], builder=3, packer=4)


@pytest.mark.parametrize("wait, says, text", [
    ("START_S", {"/v1/measure/processes": (200, DOWN)}, "until all simulations had started, it took more than 0.5 s"),
    ("PREPARED_S", {"/v1/measure/processes": (200, UP), "/v1/attempts": (200, dict(attempt="a", status="preparing"))}, "a race was not ready after 0.5 s"),
    (None, {"/v1/measure/processes": (200, UP), "/v1/attempts": (200, dict(attempt="a", status="preparing"))}, "the measurement took more than 2 s"),
])
def test_a_measurement_that_gets_stuck_is_incomplete(stuck, tmp_path, monkeypatch, capsys, wait, says, text):
    """It says what it has waited for, leaves a result that says so too, ends with 2, and cleans up behind itself."""
    gone = []

    @contextlib.contextmanager
    def served(home, *_, **__):
        try:
            yield stuck
        finally:
            gone.append(home)

    monkeypatch.setattr(Stuck, "says", says)
    monkeypatch.setattr(measure_sessions, "served", served)
    if wait:
        monkeypatch.setattr(measure_sessions, wait, 0.5)
    monkeypatch.setattr("sys.argv", ["x", "--checks", "--out", str(tmp_path / "out.json"), *([] if wait else ["--at-most", "2"])])
    t = time.monotonic()
    with pytest.raises(SystemExit) as e:
        measure_sessions.main()
    out = json.loads((tmp_path / "out.json").read_text())
    assert e.value.code == 2 and out["complete"] is False and out["verdict"] == [] and any(text in p for p in out["problems"]), out
    assert "INCOMPLETE" in capsys.readouterr().out and time.monotonic() - t < 10
    assert len(gone) == 1 and not gone[0].exists()


def test_a_service_that_never_gets_ready(monkeypatch, tmp_path):
    from tools import measure_load
    monkeypatch.setattr(measure_load, "READY_S", 0.5)
    monkeypatch.setattr(measure_load, "http", lambda *_: dict(ready=False))
    real, started = measure_load.subprocess.Popen, []
    monkeypatch.setattr(measure_load.subprocess, "Popen", lambda *a, **k: started.append(real([sys.executable, "-c", "import time; time.sleep(60)"])) or started[0])
    with pytest.raises(SystemExit, match="not ready after 0.5 s"), measure_load.served(tmp_path, argparse.Namespace(server_cpus=""), tmp_path / "t.json"):
        pass
    assert started[0].poll() is not None  # and it does not go on without anybody


def test_processes_that_ended():
    a = dict(places=[1, 2], builder=3, packer=4)
    assert complete.helped(a, a, [0, 1]) == []
    assert "simulation 2 has ended" in complete.helped(a, dict(a, places=[1, 9]), [0, 1])[0] and complete.helped(a, dict(a, places=[1, 9]), [0]) == []
    assert "builder" in complete.helped(a, dict(a, builder=9), [0])[0] and "packer" in complete.helped(a, dict(a, packer=None), [0])[0]


@pytest.fixture(scope="module")
def recording(tmp_path_factory):
    """A real, short recording. -> (attempt, replay, outcome, valid) -> bytes"""
    from backend.race.recording import COLUMNS, pack

    table = np.zeros((30, len(COLUMNS)))
    return lambda attempt, replay, outcome="finished", valid=True, **more: pack(table, dict(attempt=attempt, id=replay, outcome=outcome, valid=valid, **more))


WHOLE = dict(outcome="finished", valid=True, complete=True, lap_time=61.2)


@pytest.mark.parametrize("change, why", [
    (dict(outcome="wall"), "did not finish: wall"),
    (dict(outcome="fault"), "did not finish: fault"),
    (dict(outcome="gave_up"), "did not finish: gave_up"),
    (dict(outcome=None), "did not finish"),
    (dict(valid=False, reason="off_track"), "does not count: off_track"),
    (dict(valid=None), "does not count"),
    (dict(valid="true"), "does not count"),
    (dict(complete=False), "recording is not complete"),
    (dict(complete=None), "recording is not complete"),
    *((dict(lap_time=t), "no lap time") for t in (None, 0, -1.0, float("nan"), float("inf"), True, "61.2")),
])
def test_only_a_whole_lap_that_counts_is_a_ghost(tmp_path, recording, change, why):
    def problems(**about):
        (tmp_path / "x").write_bytes(recording("", "x", **about))
        return complete.ghosts([(0, 60)], [], [tmp_path / "x"], 0, 100)

    assert problems(**WHOLE) == []
    (one,) = problems(**dict(WHOLE, **change))
    assert why in one, one
    without = {k: v for k, v in dict(WHOLE, reason=None).items() if k not in change}
    assert complete.lap(without), "what is not said does not count either"


def test_ghosts_as_the_game_describes_them():
    """This check and the game use the same words."""
    from backend.race.attempt import Attempt, Event
    from backend.race.course import load
    for outcome in ("wall", "fault", "gave_up"):
        a = Attempt(load("Austin"), Event("Austin", "forward", 1.0))
        a._end(outcome)
        assert complete.lap(a.summary()) == f"it did not finish: {outcome}"


def test_ghosts(tmp_path, recording):
    def files(*valid):
        for k, v in enumerate(valid):
            (tmp_path / f"{k}").write_bytes(recording("", f"{k}", **dict(WHOLE, valid=v)))
        return [tmp_path / f"{k}" for k in range(len(valid))]

    ask = lambda made, failed=(), new=None: complete.ghosts(made, list(failed), files(*[True] * len(made)) if new is None else new, 0, 100)  # noqa: E731
    assert ask([(10, 40), (50, 75)]) == []
    assert "during 49.0 %" in ask([(10, 40), (50, 69)])[0]
    assert "during 30.0 %" in ask([(10, 40), (10, 40)])[0]  # the same time twice is no more
    assert "during 45.0 %" in ask([(10, 40), (85, 130)])[0]  # nor is what came after the end
    assert "could not be made: x" in ask([(0, 60)], ["x"])[0]
    assert "0 are on the disk" in ask([(0, 60)], new=[])[0]
    assert "during 50.0 %" in ask([(0, 49.99)])[0] and ask([(0, 50)]) == []
    assert "does not count" in ask([(0, 60)], new=files(False))[0]
    (tmp_path / "0").write_bytes(b"cut off")
    assert "damaged" in ask([(0, 60)], new=[tmp_path / "0"])[0]


def test_the_memory_of_every_process():
    assert complete.measured([[500, 400, 300, 200, 100]] * 6, 5, 60, 10) == []
    assert "only on Linux" in complete.measured([[]] * 6, 5, 60, 10)[0]  # that made 0 MB, and was within the limit
    assert "only on Linux" in complete.measured([*[[500, 400, 300, 200, 100]] * 5, [500, 400, 300, 200]], 5, 60, 10)[0]
    assert "only 2 times" in complete.measured([[1] * 5] * 2, 5, 60, 10)[0] and complete.measured([], 5, 5, 10)


# ---------------------------------------------------------------- laps
@dataclasses.dataclass
class Game:
    """Laps as the game keeps them, through the store of the game itself."""

    home: object
    recording: object
    n: int = 0

    def __post_init__(self):
        from backend.records.store import Store
        self.store, self.laps = Store(), complete.Laps(self.home)

    def lap(self, valid=True, told=True):
        from backend.records import store
        self.n += 1
        attempt, outcome = f"lap {self.n}", "finished" if valid else "wall"
        about = store.described(attempt, dict(mode="race", handling="simcade", record_class="c", event=dict(key="k", track="Austin", direction="forward", grip=1.0), outcome=outcome, valid=valid, reason=None, ranked=True,
                                              complete=True, lap_time=60.0, splits=[], laps=[]))
        (self.home / "replays" / f"{about['id']}.json.gz").write_bytes(self.recording(attempt, about["id"], outcome, valid))
        self.store.enter(about)
        if told:
            self.laps.tell(attempt, valid, self.n)
        return about["id"]

    def files(self):
        return {f.name.removesuffix(".json.gz"): f.read_bytes() for f in (self.home / "replays").iterdir()}

    def backup(self, files=None, asked_at=None):
        with contextlib.closing(sqlite3.connect(self.home / f"copy-{self.n}")) as copy:
            self.store.db.backup(copy)
        self.laps.backup(self.home / f"copy-{self.n}", self.files() if files is None else files, self.n + 1 if asked_at is None else asked_at)

    def sql(self, text, *values):
        with self.store.db:
            self.store.db.execute(text, values)

    def found(self, what, **how):
        self.laps.finish(**how)
        assert any(what in p for p in self.laps.problems), self.laps.problems
        return True


@pytest.fixture
def game(tmp_path, monkeypatch, recording):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    (tmp_path / "replays").mkdir(exist_ok=True)
    g = Game(tmp_path, recording)
    yield g
    g.store.close()


def test_laps_that_count_stay_and_of_the_others_the_newest_30(game):
    from backend.records.store import KEEP_FAILED
    for k in range(45):
        game.lap(valid=False)
        if k % 5 == 0:
            game.lap()
        if k % 10 == 0:
            game.backup()
    game.backup()
    out = game.laps.finish()
    assert game.laps.problems == []
    assert out == dict(laps=54, that_count=9, that_do_not=45, of_these_with_recording=KEEP_FAILED, recordings_checked=54, backups=6, backup_grew=[2, 54])  # also those that have gone since


def test_a_lap_that_counts_has_lost_its_recording(game):
    r = game.lap()
    (game.home / "replays" / f"{r}.json.gz").unlink()
    assert game.found("1 recordings are missing")


def test_a_lap_that_counts_was_dropped_like_one_that_does_not(game):
    r = game.lap()
    game.sql("UPDATE laps SET replay = NULL")
    (game.home / "replays" / f"{r}.json.gz").unlink()
    assert game.found("1 laps that count have no recording")


@pytest.mark.parametrize("keeps, what", [(29, "of the newest 30 laps that do not count have no recording"), (31, "older laps that do not count still have one")])
def test_too_few_or_too_many_failed_ones_are_kept(game, monkeypatch, keeps, what):
    from backend.records import store
    monkeypatch.setattr(store, "KEEP_FAILED", keeps)
    for _ in range(35):
        game.lap(valid=False)
    assert game.found(what)


def test_a_recording_is_damaged_changed_or_of_another_lap(game):
    a, b = game.lap(), game.lap()
    game.backup()
    here = game.home / "replays"
    (here / f"{a}.json.gz").write_bytes((here / f"{b}.json.gz").read_bytes())
    assert game.found(f"recording {a} has changed")
    game.laps = complete.Laps(game.home)
    assert game.found("is not the one of lap lap 1", exact=False)
    (here / f"{a}.json.gz").write_bytes((here / f"{b}.json.gz").read_bytes()[:100])
    game.laps = complete.Laps(game.home)
    assert game.found("damaged", exact=False)
    (here / "f00.json.gz").write_bytes(b"")
    assert game.found("1 recordings belong to no lap", exact=False)


def test_a_backup_is_the_game_at_one_moment(game):
    game.lap()
    game.lap(valid=False)
    files = game.files()
    game.backup(files=dict(list(files.items())[:1]))
    assert game.found("backup 1: 1 recordings are missing")
    game.laps = complete.Laps(game.home)
    game.backup(asked_at=3)
    game.backup(asked_at=4)
    game.laps.tell("lap 1", True, 1)
    game.lap(valid=False, told=False)
    game.laps.tell("lap 3", False, 3)  # somebody was told, and only the second backup had to have it. That they were, is known only now
    assert game.found("backup 2: 1 laps that were saved are not in the history", exact=False)
    assert not any("backup 1" in p for p in game.laps.problems)
    at, laps, files = game.laps.backups[1]
    game.laps.backups.append((0, laps[1:], files))
    assert game.found("backup 3 is not the history", exact=False)


def test_a_lap_that_is_just_being_saved(game, monkeypatch):
    """The recording is there before the entry. That is no damage, but the measurement has to wait for it."""
    game.lap()
    (game.home / "replays" / "f00.json.gz").write_bytes(b"half")
    waits = []
    def sleep(s):
        waits.append(s)
        if len(waits) == 1:
            (game.home / "replays" / "f00.json.gz").unlink()
            game.lap()
    monkeypatch.setattr(complete.time, "sleep", sleep)
    assert game.laps.finish()["laps"] == 2 and game.laps.problems == [] and len(waits) == 2


def test_laps_that_are_there_twice_or_were_never_driven(game):
    game.lap(told=False)
    assert game.found("1 laps, but the players were told of 0")
    game.lap()
    r = game.lap()
    game.sql("UPDATE laps SET replay = ?", r)
    assert game.found("two laps have the same recording")
    laps = complete.rows(game.home / "records.sqlite")
    assert any("attempt is there twice" in p for p in complete.kept("x", [*laps, laps[0]], [r]))
