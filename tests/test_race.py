"""Rules, timing and ghosts, on the real Austin."""

import contextlib
import io
import json
import math
import os
import sqlite3
import subprocess
import sys
import tarfile
import threading
import types

import numpy as np
import pytest

from backend.adapters.pilot import lines, reference
from backend.adapters.pilot.drivers import DriverSpec, PilotDriver
from backend.race import course, ghosts
from backend.race.attempt import Attempt
from backend.race.event import Event
from backend.race.recording import COLUMNS, ArrivalTimes, pack, unpack
from backend.race.timing import LapTimer
from backend.race.verify import redrive

DT = 0.01


@pytest.fixture(scope="module")
def austin():
    return course.load("Austin")


def walk(c, path, speed=8.0, t0=0.0):
    """A point that follows ``path`` through the timer: (timer, crossings)."""
    path = np.asarray(path)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(path, axis=0).T))]
    q = np.arange(0, s[-1], speed * DT)
    p = np.c_[np.interp(q, s, path[:, 0]), np.interp(q, s, path[:, 1])]
    t = LapTimer(c)
    t.reset(*p[0])
    out = []
    for k in range(len(p) - 1):
        d = c.tree.query(p[k + 1])[0]
        if (z := t.step(*p[k], *p[k + 1], t0 + k * DT, DT, d < c.half_width + 0.2)) is not None:
            out.append(z)
    return t, out


def along(c, a, b, offset=0.0):
    """Points along the road from station ``a`` to ``b`` [m] after the start, ``offset`` to the left of the middle."""
    i = np.arange(round(a / c.center.ds), round(b / c.center.ds), 1 if b > a else -1) + round(c.s0 / c.center.ds)
    i %= len(c.points)
    return c.points[i] + offset * c.normal[i]


@pytest.mark.parametrize("offset", [-1.1, 0.0, 1.1])
def test_a_lap_on_any_line_crosses_every_gate(austin, offset):
    c = austin
    t, z = walk(c, np.r_[along(c, 0, c.length + 3, offset)])
    assert [q.gate for q in z] == list(range(1, len(c.gates)))
    assert not t.missed and np.all(np.diff([q.time for q in z]) > 0)


def test_crossing_time_is_interpolated(austin):
    g, t = austin.gates[1], LapTimer(austin)
    t.reset(*along(austin, 0, 1)[0])
    t.progress, t.i = g.s, int(austin.center.idx(austin.s0 + g.s))
    t._s = float(austin.center.s[t.i])
    z = t.step(g.x - 0.03 * g.c, g.y - 0.03 * g.n, g.x + 0.05 * g.c, g.y + 0.05 * g.n, 12.34, DT, True)
    assert z.time == pytest.approx(12.34375, abs=1e-9)


def test_driving_backwards_never_counts(austin):
    c = austin
    t, z = walk(c, np.r_[along(c, 0, -60), along(c, -60, 30)])  # back over the line, then forward over it again
    assert [q.gate for q in z] == [1, 2] and not t.missed
    t, z = walk(c, along(c, 0, -c.length - 20))
    assert not z


def test_a_shortcut_is_noticed_and_cannot_win(austin):
    c = austin
    # across the infield between two parts of the road that lie close together but far apart in the lap
    near = [(i, j) for i, js in enumerate(c.tree.query_ball_point(c.points[::10], 14.0)) for j in js if 30 / c.center.ds < j - 10 * i < c.center.n / 3]
    i, j = near[0]
    a, b = (10 * i) * c.center.ds - c.s0, j * c.center.ds - c.s0
    t, z = walk(c, np.r_[along(c, 0, a), along(c, b, c.length + 2)])
    assert t.missed
    assert len(z) < len(c.gates) - 1
    assert z[-1].gate == len(c.gates) - 1  # the lap can still be closed, without credit


def test_wide_over_the_finish_line_goes_round_again(austin):
    c = austin
    t, z = walk(c, np.r_[along(c, 0, c.length - 5), along(c, c.length - 5, c.length + 9, 3.2), along(c, c.length + 9, c.length + 20)])
    assert t.missed and z[-1].gate < len(c.gates) - 1 and t.next == len(c.gates) - 1


def cruise(a, seconds, steer=0.0, accel=0.0):
    for _ in range(round(seconds / DT)):
        if a.outcome is None:
            a.tick(steer, accel)
    return a


def test_wall_ends_the_run(austin):
    a = cruise(Attempt(austin, Event()), 3.0, steer=0.1)
    assert a.outcome == "wall" and a.lap_time is None
    assert a.recording.n == a.k + 1


def test_four_tires_off_marks_the_lap_and_the_car_drives_on(austin):
    a = Attempt(austin, Event())
    g = austin.gravel[0].representative_point()
    a.vehicle.state[:2] = g.x, g.y
    a.timer.reset(g.x, g.y)
    a.tick(0.0, 0.0)
    assert a.outcome is None and not a.valid and a.invalid_reason == "off_track" and a.invalid_at == 1
    assert [e["event"] for e in a.take_events()] == ["invalid"]
    assert a.under == [3, 3, 3, 3]
    v = a.vehicle.state[3]
    cruise(a, 0.5)
    assert a.vehicle.state[3] < v - 1.5 or a.outcome == "wall"


def test_partly_off_is_allowed(austin):
    a = Attempt(austin, Event())
    k = int(austin.center.idx(austin.s0 + 50))  # in a corner without walls
    x, y = austin.points[k] - (austin.half_width + 0.08) * austin.normal[k]
    a.vehicle.state[:5] = x, y, 0.0, 3.0, austin.center.psi[k]
    a.timer.reset(x, y)
    a.tick(0.0, 0.0)
    assert 0 < a.tires_in < 4 and a.valid


@pytest.fixture(scope="module")
def ghost(tmp_path_factory):
    with pytest.MonkeyPatch.context() as m:
        m.setenv("CAR_GAME_HOME", str(tmp_path_factory.mktemp("home")))
        yield ghosts.obtain(Event(), DriverSpec()), ghosts.obtain(Event(), DriverSpec())


def test_the_ai_drives_the_research_lap(austin, ghost):
    (_, table, meta), (_, again, _) = ghost
    ref = reference.session("Austin", 1.0)
    assert meta["outcome"] == "finished" and meta["valid"] and meta["solver_fallbacks"] == 0
    assert meta["lap_time"] == pytest.approx(ref.time, abs=0.1)
    n = min(len(table), len(ref.states))
    assert np.abs(table[: n - 5, :2] - ref.states[: n - 5, :2]).max() < 1e-3
    assert (table == again).all()  # the second one came from the cache
    assert sum(np.diff([0, *meta["splits"]])) == pytest.approx(meta["lap_time"], abs=1e-9)


def test_gap_to_the_ghost_is_its_own_time(ghost):
    _, table, meta = ghost[0]
    at = ArrivalTimes(table)
    for k in (100, 2000, 5000):
        assert at.at(table[k, COLUMNS.index("station")]) == pytest.approx(k * DT, abs=1e-3)
    assert at.at(1e4) is None and at.at(-5) is None
    half = ArrivalTimes(table[:3000])  # a ghost that crashed
    assert half.at(table[4000, COLUMNS.index("station")]) is None


def test_recordings_survive_a_round_trip_and_notice_damage(ghost):
    _, table, meta = ghost[0]
    d = pack(table, meta)
    t, m = unpack(d)
    assert np.allclose(t, table, atol=1e-3) and m == meta
    with pytest.raises(Exception):
        unpack(d[: len(d) // 2])


def test_a_failing_ai_is_shown_as_it_is():
    """0.6 grip, Phase I plan: SlipMPC is known to hit a wall here. The game drives the same accident at the same tick."""
    e = Event(grip=0.6)
    d = PilotDriver(DriverSpec(), "Austin", "forward")
    a = ghosts.drive(e, d, 200)
    ref = reference.session("Austin", 0.6)
    assert (a.outcome, ref.outcome) == ("wall", "wall_collision")
    assert abs(a.k - round(ref.time / DT)) <= 1


def test_start_is_steady_and_the_same_for_all(austin):
    s = lines.start_state("Austin", "forward", 1.0).state
    assert s[0] == pytest.approx(-0.359891, abs=1e-5) and s[1] == pytest.approx(-0.635792, abs=1e-5) and s[3] == pytest.approx(8.4)
    assert abs(austin.gates[0].ahead(s[0], s[1])) < 1e-9
    a = cruise(Attempt(austin, Event()), 0.2)
    assert abs(math.remainder(a.vehicle.state[4] - s[4], 2 * math.pi)) < 0.01


@pytest.mark.parametrize("direction", ["forward", "reverse"])
def test_the_car_rolls_evenly_to_the_start(direction):
    x, y, _, v, *_ = lines.start_state("Austin", direction, 1.0).state
    way = lines.run_up("Austin", direction, 3.0, 0.01, v)
    assert np.hypot(*np.diff(way[:, :2], axis=0).T) == pytest.approx(np.full(300, v * 0.01), abs=1e-4)  # not from point to point of the line
    assert np.abs(np.diff(np.unwrap(way[:, 2]), 2)).max() < 0.012
    assert way[-1, :2] == pytest.approx((x, y), abs=1e-9)


def test_practice_keeps_its_fastest_lap(tmp_path, monkeypatch):
    """Two laps and a bit, then the player leaves: the recording is the faster lap alone, from line to line."""
    from backend.race.recording import COLUMNS
    from backend.records.store import Store
    from backend.simulation.worker import Race
    from tools.bot import Bot, Keys, lap

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    sent = []
    r = Race(dict(attempt="p", mode="practice", track="Austin", direction="forward", grip=1.0, handling="simcade", power=0.5), sent.append)
    a = lap(Keys(Bot(r.course.drawing(), 4.0, 7.0, 3.4)), r.attempt, "simcade", limit_s=175.0)
    assert a.outcome is None and len(a.laps) == 2 and all(z["valid"] for z in a.laps), a.laps
    r.phase = "driving"
    r.work.extend([0.001] * 70_000)
    assert len(r.work) == 60_000
    r.put_away()
    r.put_away()
    (kind, _, meta, table), = [m for m in sent if m[0] == "result"]
    best = min(a.laps, key=lambda z: z["time"])
    assert (meta["outcome"], meta["valid"], meta["lap_time"], meta["lap"]) == ("finished", True, best["time"], best["lap"])
    assert -0.01 <= meta["offset"] <= 0.0
    assert (len(table) - 1) * 0.01 == pytest.approx(best["time"], abs=0.011)
    if best["lap"] == 1:
        assert redrive(*unpack(pack(table, meta)))["same"]
    s = table[:, COLUMNS.index("station")]
    assert s[0] < 0.2 and s[-1] == pytest.approx(r.course.length, abs=0.2) and (np.diff(s) > -0.01).all()
    store = Store()
    out = store.add("p", meta, table)
    assert out["saved"] and not out["best"]  # practice never counts as a record
    h = store.history(5)[0]
    assert h["valid"] and h["laps"] == 2 and h["lap_time"] == best["time"]
    store.close()


def test_a_recording_can_be_driven_again():
    """From its commands alone, stored and read back: the same lap to the last digit kept. A changed command is found where it was."""
    from tools.bot import Bot, Keys, lap

    c = course.load("Spielberg", "forward")
    a = lap(Keys(Bot(c.drawing(), 4.0, 7.0, 3.4)), Attempt(c, Event("Spielberg")), "simcade")
    table, meta = unpack(pack(a.recording.table, dict(a.summary(), event=a.event.identity())))
    r = redrive(table, meta)
    assert r["same"] and r["ticks"] == len(table) and r["apart"] < 1e-4 and r["lap_time"] == a.lap_time
    table[1000, COLUMNS.index("cmd_steer")] += 0.3
    r = redrive(table, meta)
    assert not r["same"] and 1000 < r["first"] < 1100


def test_only_what_is_held_at_the_start_counts(tmp_path, monkeypatch):
    """A key that was tapped in the countdown or before driving on does nothing. While driving, a tap between two ticks counts."""
    from time import perf_counter

    from backend.simulation.worker import Race

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    r = Race(dict(attempt="p", mode="practice", track="Austin", direction="forward", grip=1.0, handling="simulation", power=0.5), lambda m: None)
    r.start(1.5)
    n = 0

    def tap():
        nonlocal n
        for steer, throttle in ((1.0, 1.0), (0.0, 0.0)):
            n += 1
            r.input(dict(attempt=r.id, seq=n, steer=steer, throttle=throttle))

    def tick():
        r.go = perf_counter() - r.k * r.dt  # now it is due
        r.tick()
        return r.attempt.recording.table[-1, [COLUMNS.index("cmd_steer"), COLUMNS.index("cmd_accel")]].tolist()

    tap()
    r.k = 0
    steer, accel = tick()
    assert steer == 0.0 and accel < 0.0  # rolling
    tap()
    steer, accel = tick()
    assert steer > 0.4 and accel > 1.0
    assert tick()[0] == 0.0
    r.suspend("asked")
    r.resume()
    tap()
    steer, accel = tick()
    assert steer == 0.0 and accel < 0.0


def test_a_backup_holds_everything_and_can_be_unpacked_elsewhere(tmp_path, monkeypatch):
    from backend.paths import asset
    from backend.records import backup
    from backend.records.store import Store

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path / "here"))
    with contextlib.closing(Store()) as s:
        meta = dict(mode="race", handling="simcade", record_class="c", event=dict(key="k", track="Austin", direction="forward", grip=1.0), outcome="finished", valid=True, reason=None, ranked=True,
                    laps=[], lap_time=30.0, splits=[10.0, 20.0, 30.0], complete=True)
        mine = s.add("a", meta, np.zeros((3, len(COLUMNS))))
        backup.write(out := io.BytesIO())  # while the game has the database open
    backup.write(again := io.BytesIO())  # and after it has stopped
    for data in (out, again):
        data.seek(0)
        there = tmp_path / f"there-{id(data)}"
        with tarfile.open(fileobj=data) as t:
            assert {"records.sqlite", f"replays/{mine['replay']}.json.gz"} == set(t.getnames())
            t.extractall(there, filter="data")
        monkeypatch.setenv("CAR_GAME_HOME", str(there))
        with contextlib.closing(Store()) as s:
            assert s.best("c")["replay"] == mine["replay"] and asset("replays", mine["replay"]).is_file()


def lap_of(store, name, valid=True):
    meta = dict(mode="race", handling="simcade", record_class="c", event=dict(key="k", track="Austin", direction="forward", grip=1.0), outcome="finished", valid=valid,
                reason=None if valid else "off_track", ranked=True, laps=[], lap_time=30.0, splits=[10.0, 20.0, 30.0], complete=True)
    return store.add(name, meta, np.zeros((3, len(COLUMNS))))["replay"]


def unpacked(data, there):
    """-> the recordings that the laps in a backup refer to. The archive has exactly these, whole, and the game opens it."""
    data.seek(0)
    with tarfile.open(fileobj=data) as t:
        t.extractall(there, filter="data")
    with contextlib.closing(sqlite3.connect(there / "records.sqlite")) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        wanted = {r for (r,) in db.execute("SELECT replay FROM laps WHERE replay IS NOT NULL")}
        assert db.execute("SELECT COUNT(*) FROM bests JOIN laps ON laps.id = bests.lap WHERE replay IS NULL").fetchone()[0] == 0
    files = {f.name: f for f in there.glob("replays/*")}
    assert set(files) == {f"{r}.json.gz" for r in wanted}
    assert all(unpack(f.read_bytes())[1]["id"] == name[:16] for name, f in files.items())
    return wanted


@pytest.fixture
def here(tmp_path, monkeypatch):
    from backend.records.store import Store

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path / "here"))
    with contextlib.closing(Store()) as s:
        yield s
        assert not list((tmp_path / "here").glob(".backup-*"))


def test_backups_while_laps_are_saved_removed_and_pruned(here, tmp_path, monkeypatch):
    from backend.records import backup
    from backend.records.store import KEEP_FAILED, Store

    done, count = threading.Event(), 0
    best = lap_of(here, "best")
    for k in range(KEEP_FAILED):
        lap_of(here, f"failed {k}", valid=False)

    def play():
        nonlocal count
        while not done.is_set():
            lap_of(here, f"more {count}", valid=False)  # the oldest failed one goes
            here.remove(lap_of(here, f"short {count}"))
            count += 1

    player = threading.Thread(target=play, daemon=True)
    player.start()
    try:
        for k in range(12):
            backup.write(out := io.BytesIO())
            assert best in unpacked(out, tmp_path / f"there {k}")
    finally:
        done.set()
        player.join()
    assert count > KEEP_FAILED  # so many that every failed lap of the beginning has gone
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path / "there 11"))
    with contextlib.closing(Store()) as s:  # to play on with
        assert s.best("c")["replay"] == best and lap_of(s, "after")


@pytest.mark.parametrize("links", [True, False])
def test_a_backup_keeps_what_the_game_removes_while_it_is_written(here, tmp_path, monkeypatch, links):
    from backend.records import backup
    from backend.records.store import KEEP_FAILED

    if not links:  # as on some disks
        monkeypatch.setattr(backup.os, "link", lambda *_: (_ for _ in ()).throw(PermissionError("no links here")))
    mine = {lap_of(here, "a"), lap_of(here, "b"), *(lap_of(here, f"failed {k}", valid=False) for k in range(KEEP_FAILED))}

    add = tarfile.TarFile.add

    def and_then_the_game_goes_on(tar, f, name, **more):
        add(tar, f, name, **more)
        if name == "records.sqlite":
            for k in range(KEEP_FAILED):
                lap_of(here, f"later {k}", valid=False)
            for r in mine:
                here.remove(r)

    monkeypatch.setattr(tarfile.TarFile, "add", and_then_the_game_goes_on)
    backup.write(out := io.BytesIO())
    assert unpacked(out, tmp_path / "there") == mine
    assert not mine & {h["replay"] for h in here.history(100)}


def test_a_backup_that_cannot_be_consistent_is_none(here, tmp_path, monkeypatch, capfd):
    from backend.paths import asset
    from backend.records import backup
    from backend.service import cli

    monkeypatch.setattr(backup, "PAUSE_S", 0.001)
    a, b = lap_of(here, "a"), lap_of(here, "b")
    keep, seen = backup.keep, []

    def too_late(f, to):  # saved after the first look, and removed right after the database was copied: the next copy does not know the lap
        if f.name.startswith(b):
            seen.append(b)
            if len(seen) == 1:
                return False
            here.remove(b)
        return keep(f, to)

    monkeypatch.setattr(backup, "keep", too_late)
    backup.write(out := io.BytesIO())
    assert unpacked(out, tmp_path / "there") == {a} and seen == [b, b]
    monkeypatch.setattr(backup, "keep", keep)

    asset("replays", a).unlink()  # lost, and no newer copy changes that
    with pytest.raises(backup.Inconsistent, match=a):
        backup.write(out := io.BytesIO())
    assert out.getvalue() == b""
    monkeypatch.setattr(cli.sys.stdout, "isatty", lambda: False, raising=False)
    assert cli.backup(types.SimpleNamespace()) == 1
    said = capfd.readouterr()
    assert said.out == "" and a in said.err
    assert here.remove(a)
    backup.write(out := io.BytesIO())
    assert unpacked(out, tmp_path / "again") == set()


# ---------------------------------------------------------------- what the builder has made
AFRESH = """
import json, pathlib, sys, time
from backend.simulation import worker
worker.first_steps()
r = worker.Race(json.loads(sys.argv[1]), lambda m: None, pathlib.Path(sys.argv[2]))
r.start(worker.COUNTDOWN_S)
took = []
while r.k < 100:
    t = time.perf_counter()
    r.tick()
    took.append(time.perf_counter() - t)
    r.input(dict(attempt=r.id, seq=len(took), steer=0.2, throttle=0.5, brake=0, gear="F"))
print(json.dumps(dict(states=[list(map(float, z)) for z in r.attempt.recording.table], countdown=max(took[:300]), first=max(took[300:310]))))
"""


@pytest.mark.parametrize("handling", ["simulation", "simcade"])
def test_a_new_process_with_a_course_from_the_builder(handling, tmp_path):
    """It drives exactly the same, and none of its first ticks takes long: compiled code that is loaded after GO would pause the race."""
    from backend.race import builder
    from backend.simulation import worker

    order = dict(attempt="p", mode="practice", track="Austin", direction="forward", grip=0.9, handling=handling, power=0.5, opponent={})
    f = builder.build(order, tmp_path, lambda text: None)
    p = subprocess.run([sys.executable, "-c", AFRESH, json.dumps(order), str(f)], capture_output=True, text=True, check=True)
    there = json.loads(p.stdout)
    r = worker.Race(order, lambda m: None)  # with a course of its own
    r.start(worker.COUNTDOWN_S)
    for k in range(400):
        r.tick()
        r.input(dict(attempt=r.id, seq=k + 1, steer=0.2, throttle=0.5, brake=0, gear="F"))
    assert np.array_equal(np.array(there["states"]), r.attempt.recording.table)
    assert there["first"] < (0.05 if os.environ.get("CI") else 0.01), there["first"]


def test_a_course_from_the_builder_that_is_gone_or_damaged(tmp_path):
    from backend.race import prepared

    f = prepared.put(Event("Austin"), tmp_path)
    assert f.stat().st_size > 1e6 and prepared.put(Event("Austin"), tmp_path) == f
    f.write_bytes(f.read_bytes()[:1000])
    prepared.take(f)  # says nothing: the simulation works it out itself
    prepared.take(tmp_path / "gone")


def test_remembered():
    from backend.remember import remembered

    asked = []

    @remembered(2)
    def f(a, b=1):
        asked.append((a, b))
        return a + b

    assert [f(1), f(1, 1), f(a=1, b=1), f(2), f(1)] == [2, 2, 2, 3, 2] and asked == [(1, 1), (2, 1)]
    f.give(50, 5)
    assert f(5) == 50 and f.knows(5, b=1) and not f.knows(2)  # the one that nobody has asked for the longest is gone
