"""The service with its real simulation process, driven over HTTP and WebSocket."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import numpy as np
import pytest
import websockets

from backend.records.store import Store
from tools.bot import Paused, http, race

SHARED = bool(os.environ.get("CI"))  # a computer that others use, too: it may stand still for a moment, and that says nothing about the game


@pytest.fixture(scope="module")
def home(tmp_path_factory):
    return tmp_path_factory.mktemp("home")


@pytest.fixture(scope="module")
def base(home):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, CAR_GAME_HOME=str(home))
    p = subprocess.Popen([sys.executable, "-m", "backend.service.cli", "play", "--api-only", "--no-browser", "--port", str(port)], env=env)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(300):
            try:
                if http(url, "/v1/ready")["ready"]:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        yield url
    finally:
        p.terminate()
        p.wait(10)


def driven(base, order, **how):
    """A race. When a shared computer is too slow, the game pauses: there it gets two more chances."""
    for left in (2, 1, 0) if SHARED else (0,):
        try:
            return asyncio.run(race(base, order, **how))
        except Paused as e:
            print("paused:", e)
            if not left:
                raise


def status_of(base, path, headers=None, body=None):
    r = urllib.request.Request(base + path, body, headers or {})
    try:
        return urllib.request.urlopen(r).status
    except urllib.error.HTTPError as e:
        return e.code


def test_only_this_computer(base):
    assert status_of(base, "/v1/catalog") == 200
    assert status_of(base, "/v1/catalog", {"Origin": "https://example.com"}) == 403
    assert status_of(base, "/v1/catalog", {"Host": "example.com"}) == 403
    for bad in ("/v1/assets/ghosts/..%2f..%2frecords", "/v1/assets/ghosts/0123456789abcdef", "/v1/assets/secrets/0123456789abcdef", "/v1/tracks/..%2fx/preview"):
        assert status_of(base, bad) == 404
    order = json.dumps(dict(track="Austin", opponent=dict(driver=dict(controller="/tmp/evil.py")))).encode()
    a = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/v1/attempts", order, {"Content-Type": "application/json"})).read())
    while (s := http(base, f"/v1/attempts/{a['attempt']}"))["status"] == "preparing":
        time.sleep(0.05)
    assert s["status"] == "failed" and "unknown controller" in s["text"]


def test_a_race_from_countdown_to_wall_and_retry(base):
    seen = []

    def into_the_wall(s):
        seen.append(s)
        return dict(steer=1.0, throttle=0.3, brake=0, gear="F")

    r = driven(base, dict(track="Austin", opponent=dict(level="normal")), laps=3, drive=into_the_wall, timeout=60)
    ends = [e for e in r["events"] if e.get("event") == "end"]
    assert [e["outcome"] for e in ends] == ["wall"] * 3, r["events"]
    assert len({e["tick"] for e in ends}) == 1  # the same inputs from the same start: the same accident
    assert all(z["saved"] and not z["best"] for z in r["results"])
    first = [s for s in seen if s["attempt"] == r["prepared"]["attempt"]]
    ticks, at = [s["tick"] for s in first], {s["tick"]: s for s in first}
    assert ticks == sorted(at) and -300 <= ticks[0] < 0 < ticks[-1] == ends[0]["tick"]  # in order, none twice, up to the accident
    lost = ends[0]["tick"] + 301 - len(ticks)
    assert lost <= (len(ticks) // 4 if SHARED else 0)  # when the connection is late, only the newest state is sent
    if not SHARED or {-1, 0} <= at.keys():
        assert at[0]["x"] == pytest.approx(-0.3599, abs=1e-3) and at[0]["v_mps"] == pytest.approx(8.4)
        assert abs(at[-1]["x"] - at[0]["x"]) < 0.12  # the run-up ends where the race begins
    k, t = np.array(r["arrivals"][: len(first)]).T
    assert np.polyfit(k, t - t[0], 1)[0] == pytest.approx(0.01, rel=0.02)  # [s] per tick
    assert {z["outcome"] for z in http(base, "/v1/results")["results"]} == {"wall"}


def prepared(base, **order):
    a = http(base, "/v1/attempts", order)["attempt"]
    while (s := http(base, f"/v1/attempts/{a}"))["status"] == "preparing":
        time.sleep(0.05)
    return s


def test_what_is_missing_is_explained(base):
    s = prepared(base, track="Austin", opponent=dict(driver=dict(controller="slip-rl", seed=2)))
    assert s["status"] == "failed" and "setup" in s["text"], s
    assert status_of(base, "/v1/attempts", {"Content-Type": "application/json"}, json.dumps(dict(track="Austin", mode="personal")).encode()) == 409


def test_against_the_own_best(base, home, monkeypatch):
    """A stored lap is the ghost; losing to it changes nothing; a damaged one is explained and never becomes a result."""
    from backend.race import ghosts
    from backend.race.event import Event
    from backend.race.recording import unpack

    monkeypatch.setenv("CAR_GAME_HOME", str(home))
    order = dict(track="Austin", handling="simcade")
    s = prepared(base, **order, opponent=dict(level="normal"))
    table, ghost = unpack((home / "ghosts" / next(f.name for f in (home / "ghosts").iterdir() if s["ghost"] in f.name)).read_bytes())
    here = Store()
    mine = here.add("mine", dict(mode="race", handling="simcade", record_class=s["record_class"], event=s["event"], outcome="finished", valid=True, reason=None, ranked=True, laps=[],
                                 lap_time=ghost["lap_time"], splits=ghost["splits"], complete=True, ghost=None, ghost_meta=None), table)
    assert mine["best"] and ghosts.ghost_key(Event("Austin"), ghosts_spec()) == s["ghost"]
    n = len(here.history(100))
    r = driven(base, dict(order, mode="personal"), drive=lambda s: dict(steer=1.0, throttle=0.3, brake=0, gear="F"), timeout=30)
    assert r["prepared"]["ghost"] == mine["replay"] and r["prepared"]["ghost_meta"]["label"] == "You"
    assert r["prepared"]["best"]["lap_time"] == ghost["lap_time"]
    assert not r["results"][0]["best"] and here.best(s["record_class"])["replay"] == mine["replay"]
    f = home / "replays" / next(f.name for f in (home / "replays").iterdir() if mine["replay"] in f.name)
    f.write_bytes(f.read_bytes()[:2000])
    bad = prepared(base, **order, mode="personal")
    assert bad["status"] == "failed" and "damaged" in bad["text"]
    assert len(here.history(100)) == n + 1 and here.best(s["record_class"])["lap_time"] == ghost["lap_time"]
    assert status_of(base, f"/v1/results/{mine['replay']}/telemetry") == 422
    assert status_of(base, "/v1/results/0123456789abcdef/telemetry") == 404
    here.close()


def test_driving_help(base):
    """Settings are checked, the line comes once, every state says who has what, and laps with help are kept apart."""
    order = dict(track="Austin", handling="simcade", opponent=dict(level="normal"))
    for bad in (dict(mode="magic"), dict(mode="speed", pace=0.3), dict(mode="speed", guides=["magic"]), dict(mode="speed", lines=1)):
        assert status_of(base, "/v1/attempts", {"Content-Type": "application/json"}, json.dumps(dict(order, assist=bad)).encode()) == 422
    without, seen = prepared(base, **order), []
    assert without["assist"] is None and without["guide"] is None

    def hold_left(s):
        seen.append(s)
        return dict(steer=1.0, throttle=1.0, brake=0, gear="F")

    r = driven(base, dict(order, assist=dict(mode="speed", pace=0.5, guides=["line", "cues"])), drive=hold_left, timeout=40)
    p, guide = r["prepared"], r["prepared"]["guide"]
    assert p["assist"] == dict(mode="speed", pace=0.5, guides=["line", "cues"], line="L2", version="1", failed=None)
    assert len(guide["points"]) == 2 * round(guide["length"] / guide["step"]) and p["record_class"] != without["record_class"]
    assert all((s["assist"]["steering"], s["assist"]["pedals"]) == ("you", "ai") for s in seen if s["phase"] == "driving" and s["assist"]["state"] == "driving")
    assert all(s["assist"]["zones"] and "ai_pedal" in s["assist"] for s in seen[:10])  # there is advice before the car moves
    h = http(base, "/v1/results")["results"][0]
    assert h["assist"] == dict(mode="speed", pace=0.5) and h["record_class"] == p["record_class"]
    kept = http(base, f"/v1/assets/replays/{h['replay']}")["meta"]
    assert kept["assist"] == p["assist"] and "guide" not in kept
    watched = prepared(base, **order, mode="watch", assist=dict(mode="speed"))
    assert watched["status"] == "ready" and watched["assist"] is None


def ghosts_spec():
    from backend.race import levels

    return levels.driver_of("Austin", "forward", 1.0, "normal")


def test_a_late_goodbye_does_not_end_the_next_race(base):
    async def go():
        first = websockets.connect(base.replace("http", "ws") + "/v1/live", origin=base)
        prepared(base, track="Austin", mode="practice")
        ws = await first
        s = prepared(base, track="Austin", mode="practice")
        await ws.close()
        await asyncio.sleep(0.2)
        async with websockets.connect(base.replace("http", "ws") + "/v1/live", origin=base) as ws:
            await ws.send(json.dumps(dict(type="start")))
            async with asyncio.timeout(5):
                while (m := json.loads(await ws.recv()))["type"] != "state":
                    pass
                return m["attempt"] == s["attempt"]

    assert asyncio.run(go())


def test_silence_suspends_and_the_lap_no_longer_counts(base):
    async def go():
        a = http(base, "/v1/attempts", dict(track="Austin", mode="practice"))["attempt"]
        while http(base, f"/v1/attempts/{a}")["status"] == "preparing":
            await asyncio.sleep(0.05)
        async with websockets.connect(base.replace("http", "ws") + "/v1/live", origin=base) as ws:
            async with websockets.connect(base.replace("http", "ws") + "/v1/live", origin=base) as second:
                with pytest.raises(websockets.ConnectionClosed) as e:
                    await second.recv()
                assert e.value.rcvd.code == 4409
            await ws.send(json.dumps(dict(type="start")))
            async with asyncio.timeout(10):
                async for text in ws:
                    m = json.loads(text)
                    if m["type"] == "event":
                        return m

    for _ in range(3 if SHARED else 1):
        m = asyncio.run(go())
        if m["reason"] != "late":
            break
    assert (m["event"], m["reason"]) == ("suspended", "no_input") and (1 if SHARED else 10) <= m["tick"] <= 20


def test_retry_key_counts_once(base):
    async def go():
        a = http(base, "/v1/attempts", dict(track="Austin", mode="practice"))["attempt"]
        while http(base, f"/v1/attempts/{a}")["status"] == "preparing":
            await asyncio.sleep(0.05)
        ids = []
        async with websockets.connect(base.replace("http", "ws") + "/v1/live", origin=base) as ws:
            for key in ("k1", "k1", "k2"):
                await ws.send(json.dumps(dict(type="restart", key=key)))
            async with asyncio.timeout(10):
                async for text in ws:
                    m = json.loads(text)
                    if m["type"] == "restarted":
                        ids.append(m["attempt"])
                        if len(ids) == 3:
                            return ids

    a, b, c = asyncio.run(go())
    assert a == b != c


# ---------------------------------------------------------------- records, without a server
def lap(store, name, time, *, valid=True, ranked=True, cls="c1", mode="race", assist=None):
    meta = dict(mode=mode, handling="simulation", record_class=cls, event=dict(track="Austin", direction="forward", grip=1.0, key="e"), outcome="finished", valid=valid,
                reason=None if valid else "off_track", ranked=ranked, laps=[], lap_time=time, splits=[time / 2, time], complete=True, ghost=None, ghost_meta=None, assist=assist)
    return store.add(name, meta, np.zeros((5, 14)))


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    s = Store()
    yield s
    s.close()


def test_only_valid_ranked_laps_become_the_best(store):
    assert lap(store, "a", 70.0)["best"]
    assert not lap(store, "b", 60.0, valid=False)["best"]
    assert not lap(store, "c", 60.0, ranked=False)["best"]
    assert not lap(store, "d", 71.0)["best"]
    z = lap(store, "e", 65.0)
    assert z["best"] and z["previous"] == 70.0
    assert lap(store, "f", 99.0, cls="c2")["best"]  # other conditions, other record
    assert store.best("c1")["lap_time"] == 65.0
    store.remove(z["replay"])
    assert store.best("c1")["lap_time"] == 70.0


def test_laps_with_help_never_touch_the_others(store):
    order, help_ = dict(track="Austin", direction="forward", grip=1.0, handling="simulation"), dict(mode="speed", pace=0.6, guides=[], version="1")
    assert store.best_of(dict(order, assist=dict(mode="speed"))) is None
    assert lap(store, "own", 70.0)["best"]
    assert store.best_of(dict(order, assist=dict(mode="speed"))) is None and store.best_of(order)["lap_time"] == 70.0
    z = lap(store, "helped", 60.0, cls="c1-speed", assist=help_)
    assert z["best"] and z["previous"] is None
    assert store.best("c1")["lap_time"] == store.best_of(order)["lap_time"] == store.best_of(dict(order, assist=dict(mode="off")))["lap_time"] == 70.0
    assert store.best_of(dict(order, assist=dict(mode="speed", pace=0.9)))["lap_time"] == 60.0
    assert [h["assist"] for h in store.history(5)] == [dict(mode="speed", pace=0.6), None]


def test_records_from_before_the_help_stay(tmp_path, monkeypatch):
    """A database of the first version is brought up to date: every lap in it was driven without help, and the bests stay."""
    import sqlite3

    from backend.records.store import SCHEMA

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    db = sqlite3.connect(tmp_path / "records.sqlite")
    db.executescript(f"{SCHEMA[0]}; PRAGMA user_version = 1;")
    meta = dict(laps=[], splits=[1.0, 2.0], ghost_meta=None)
    db.execute("INSERT INTO laps (attempt, driven_at, mode, track, direction, grip, handling, record_class, outcome, valid, reason, lap_time, replay, meta)"
               " VALUES ('old', '2026-12-27T14:00:00+00:00', 'race', 'Austin', 'forward', 1.0, 'simcade', 'c1', 'finished', 1, NULL, 71.5, 'abc', ?)", (json.dumps(meta),))
    db.execute("INSERT INTO bests VALUES ('c1', 1)")
    db.commit()
    db.close()
    for _ in range(2):  # the second time there is nothing left to do
        s = Store()
        order = dict(track="Austin", direction="forward", grip=1.0, handling="simcade")
        assert s.best("c1")["lap_time"] == s.best_of(order)["lap_time"] == 71.5 and s.best_of(dict(order, assist=dict(mode="coach"))) is None
        assert [(h["attempt"], h["assist"], h["best"]) for h in s.history(5)] == [("old", None, True)]
        s.close()


def test_a_failed_save_keeps_the_best(store, monkeypatch, tmp_path):
    lap(store, "a", 70.0)
    monkeypatch.setattr("os.replace", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        lap(store, "b", 60.0)
    assert store.best("c1")["lap_time"] == 70.0 and len(store.history(10)) == 1
    assert not list(tmp_path.glob("replays/.tmp-*"))


def test_records_survive_a_restart(store):
    lap(store, "a", 70.0)
    again = Store()
    assert again.best("c1")["lap_time"] == 70.0
    again.close()
