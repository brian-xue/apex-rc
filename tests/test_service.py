"""The service with its real simulation process, driven over HTTP and WebSocket."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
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
    lost = ends[0]["tick"] + 300 - len(ticks)  # the first one told is -299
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
    s = prepared(base, track="Austin", opponent=dict(driver=dict(controller="own:gone")))
    assert s["status"] == "failed" and "unknown controller" in s["text"], s
    s = prepared(base, track="Austin", opponent=dict(driver=dict(controller="slip-rl", seed=2)))  # the learned policies come with the game
    assert s["status"] == "ready" and s["ghost_meta"]["backends"] == dict(mpc="fast", policy="numpy"), s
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


def test_keyboard_settings(base):
    """They are checked, reach the car, are kept with the lap, and do not split the records."""
    order = dict(track="Austin", handling="simcade", opponent=dict(level="normal"))
    for bad in (dict(steering=0.1), dict(release=3), dict(throttle="fast"), dict(brake="never"), dict(preset="magic"), dict(curve=1)):
        assert status_of(base, "/v1/attempts", {"Content-Type": "application/json"}, json.dumps(dict(order, keyboard=bad)).encode()) == 422
    mine, turned = dict(preset="custom", steering=0.5, release=1.2, throttle=0.8, brake="progressive", progressive=True), {}
    for name, more in dict(before={}, mine=dict(keyboard=mine)).items():
        seen = turned[name] = {}

        def hold_left(s, seen=seen):
            seen[s["tick"]] = s["delta"]
            return dict(steer=1.0, throttle=1.0, brake=0, gear="F", keys="stb")

        r = driven(base, dict(order, **more), drive=hold_left, timeout=40)
        h = http(base, "/v1/results")["results"][0]
        kept = http(base, f"/v1/assets/replays/{h['replay']}")["meta"]
        assert kept["input"]["keyboard"] == (mine if more else dict(preset="standard", steering=1.0, release=1.0, throttle=1.0, brake="immediate", progressive=False))
        turned[name + " class"] = r["prepared"]["record_class"]
    assert turned["before class"] == turned["mine class"]
    assert SHARED or 0 < turned["mine"][8] < 0.5 * turned["before"][8]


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


def test_the_best_is_found_behind_hundreds_of_later_laps(base, home, monkeypatch):
    """The service answers from the database, for exactly the conditions asked about, and the race against it can start."""
    monkeypatch.setenv("CAR_GAME_HOME", str(home))
    track = dict(track="Spielberg", handling="simcade")
    ask = lambda **more: http(base, "/v1/best?" + urllib.parse.urlencode(dict(track, **more)))["best"]  # noqa: E731
    assert ask() is None
    s, table = prepared(base, **track, mode="practice"), np.zeros((5, 14))
    slow, fast = (prepared(base, **track, mode="practice", assist=dict(mode="speed", pace=p)) for p in (0.5, 0.9))
    assert len({s["record_class"], slow["record_class"], fast["record_class"]}) == 3
    here = Store()

    def add(name, p, time_, cls=None):
        meta = {**p, "record_class": cls or p["record_class"]}
        return here.add(name, dict(meta, mode="race", outcome="finished", valid=True, reason=None, ranked=True, laps=[], lap_time=time_, splits=[time_], complete=True, ghost=None, ghost_meta=None), table)

    mine, at_50, at_90 = add("m", s, 50.0), add("m50", slow, 70.0), add("m90", fast, 55.0)
    add("m-old", s, 40.0, "older physics")  # newer in time, but not comparable
    for k in range(210):
        add(f"n{k}", s, 51.0 + k)
    assert mine["replay"] not in {r["replay"] for r in http(base, "/v1/results")["results"]}
    assert ask()["replay"] == mine["replay"] and ask()["lap_time"] == 50.0
    assert ask(assist="speed", pace=0.5)["replay"] == at_50["replay"] and ask(assist="speed", pace=0.9)["replay"] == at_90["replay"]
    for other in (dict(assist="speed", pace=0.6), dict(assist="coach"), dict(assist="steering"), dict(direction="reverse"), dict(grip=0.8), dict(handling="simulation"), dict(track="Austin", grip=0.6)):
        assert ask(**other) is None, other
    assert {r["replay"] for r in http(base, "/v1/results?bests=true")["results"]} >= {mine["replay"], at_50["replay"], at_90["replay"]}
    assert prepared(base, **track, mode="personal")["ghost"] == mine["replay"]
    assert prepared(base, **track, mode="personal", assist=dict(mode="speed", pace=0.9))["ghost"] == at_90["replay"]
    for bad in ("track=Austin&assist=magic", "track=Austin&pace=7", "direction=forward"):
        assert status_of(base, f"/v1/best?{bad}") == 422
    assert ask(track="Nowhere") is None
    here.close()


def test_a_question_about_records_does_not_disturb_a_race(base, home, monkeypatch):
    """Another page asks for a best on a track that has to be loaded first. That takes a second, so it waits until nobody drives."""
    monkeypatch.setenv("CAR_GAME_HOME", str(home))
    here = Store()
    lap(here, "z", 60.0, cls="unknown", track="Zandvoort")

    async def go():
        s = await asyncio.to_thread(lambda: prepared(base, track="Austin", mode="practice"))
        async with websockets.connect(base.replace("http", "ws") + "/v1/live", origin=base) as ws:
            await ws.send(json.dumps(dict(type="restart", key="k")))
            asked, ticks, at = None, [], None
            async with asyncio.timeout(15):
                async for text in ws:
                    m = json.loads(text)
                    if m["type"] == "event" and m["event"] == "suspended":
                        return s, ticks, m, asked, await asked
                    if m["type"] == "state" and m["phase"] in ("countdown", "driving"):
                        at = m["attempt"]
                        ticks.append(m["tick"])
                        if len(ticks) == 5:
                            asked = asyncio.create_task(asyncio.to_thread(http, base, "/v1/best?track=Zandvoort"))
                        if m["tick"] < 60:
                            await ws.send(json.dumps(dict(type="input", attempt=at, seq=len(ticks), steer=0, throttle=0, brake=0, gear="F")))

    _, ticks, end, _, answer = asyncio.run(go())
    assert answer == dict(best=None)  # there is a lap, but of another version
    if not SHARED:
        assert end["reason"] == "no_input" and ticks[-1] > 60
    here.close()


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
def lap(store, name, time, *, valid=True, ranked=True, cls="c1", mode="race", assist=None, track="Austin"):
    meta = dict(mode=mode, handling="simulation", record_class=cls, event=dict(track=track, direction="forward", grip=1.0, key="e"), outcome="finished", valid=valid,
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


WHERE = ("Austin", "forward", 1.0, "simulation")


def test_laps_with_help_never_touch_the_others(store):
    help_ = dict(mode="speed", pace=0.6, guides=[], version="1")
    assert not store.any_best(*WHERE, "off")
    assert lap(store, "own", 70.0)["best"]
    assert store.any_best(*WHERE, "off") and not store.any_best(*WHERE, "speed") and not store.any_best(*WHERE[:3], "simcade", "off")
    z = lap(store, "helped", 60.0, cls="c1-speed", assist=help_)
    assert z["best"] and z["previous"] is None and z["record"]["lap_time"] == 60.0 and z["record"]["splits"] == [30.0, 60.0]
    assert store.best("c1")["lap_time"] == 70.0 and store.best("c1-speed")["lap_time"] == 60.0
    assert [h["assist"] for h in store.history(5)] == [dict(mode="speed", pace=0.6), None]


def test_a_best_outlives_any_number_of_later_laps(store):
    mine = lap(store, "mine", 60.0)
    other = lap(store, "other", 80.0, cls="c2")
    for k in range(230):
        assert not lap(store, f"later{k}", 61.0 + k, valid=k % 3 > 0)["best"]
    assert mine["replay"] not in {h["replay"] for h in store.history(200)}  # what the menu used to look at
    assert store.best("c1")["replay"] == mine["replay"] and store.any_best(*WHERE, "off")
    assert [(h["replay"], h["best"]) for h in store.bests()] == [(other["replay"], True), (mine["replay"], True)]
    from backend.paths import asset

    assert asset("replays", mine["replay"]).is_file()  # and so does its recording
    assert store.db.execute("SELECT COUNT(*) FROM laps").fetchone()[0] == 232


def old_database(path, version, laps):
    """As an earlier version of the game left it. ``laps``: (class, time, assist or None, mode, valid)"""
    import sqlite3

    from backend.records.store import SCHEMA

    db = sqlite3.connect(path / "records.sqlite")
    for step in SCHEMA[:version]:
        db.executescript(step)
    db.execute(f"PRAGMA user_version = {version}")
    for k, (cls, time_, assist, mode, valid) in enumerate(laps, 1):
        meta = dict(laps=[], splits=[1.0, 2.0], ghost_meta=None, **(dict(assist=assist) if version > 1 else {}))
        db.execute("INSERT INTO laps (attempt, driven_at, mode, track, direction, grip, handling, record_class, outcome, valid, reason, lap_time, replay, meta)"
                   " VALUES (?, '2026-12-27T14:00:00+00:00', ?, 'Austin', 'forward', 1.0, 'simulation', ?, 'finished', ?, NULL, ?, ?, ?)", (f"a{k}", mode, cls, valid, time_, f"r{k}", json.dumps(meta)))
        if assist:
            db.execute("UPDATE laps SET assist = ? WHERE id = ?", (assist["mode"], k))
    db.execute("INSERT INTO bests SELECT record_class, id FROM (SELECT * FROM laps WHERE valid AND mode != 'practice' ORDER BY lap_time DESC) WHERE true"
               " ON CONFLICT(record_class) DO UPDATE SET lap = excluded.lap")
    db.commit()
    before = db.execute("SELECT id, attempt, record_class, lap_time, valid, replay, meta FROM laps").fetchall()
    db.close()
    return before


def test_records_from_before_the_help_stay(tmp_path, monkeypatch):
    """A database of the first version is brought up to date: every lap in it was driven without help, and the bests stay."""
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    before = old_database(tmp_path, 1, [("c1", 71.5, None, "race", 1), ("c1", 75.0, None, "race", 1)])
    for _ in range(2):  # the second time there is nothing left to do
        s = Store()
        assert s.best("c1")["lap_time"] == 71.5 and s.any_best(*WHERE, "off") and not s.any_best(*WHERE, "coach")
        assert [(h["attempt"], h["assist"], h["best"]) for h in s.history(5)] == [("a2", None, False), ("a1", None, True)]
        assert [tuple(r) for r in s.db.execute("SELECT id, attempt, record_class, lap_time, valid, replay, meta FROM laps")] == before
        s.close()


def test_auto_speed_laps_are_sorted_by_their_pace(tmp_path, monkeypatch):
    """Before, a lap at 50 % competed with one at 100 %. All laps and recordings stay, and only the classes of Auto Speed change."""
    from backend.assist.assistant import Help
    from backend.race.event import Event, at_pace, key
    from backend.simulation import controls

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    e = Event("Austin")
    then = key(dict(event=e.key, handling="simulation", controls=controls.VERSION, assist=dict(mode="speed", version="1")))  # as it was worked out before
    speed = lambda p: dict(mode="speed", pace=p, guides=[], version="1")  # noqa: E731
    before = old_database(tmp_path, 2, [
        ("c-off", 70.0, None, "race", 1), ("c-coach", 72.0, dict(mode="coach", pace=0.9), "race", 1), ("c-steering", 73.0, dict(mode="steering", pace=0.5), "race", 1),
        (then, 90.0, speed(0.5), "race", 1), (then, 88.0, speed(0.5), "race", 1), (then, 60.0, speed(1.0), "race", 1), (then, 59.0, speed(1.0), "race", 0),
        (then, 80.0, speed(0.6), "practice", 1), ("older physics", 50.0, speed(0.5), "race", 1)])
    for _ in range(2):
        s = Store()
        assert {c: s.best(c)["lap_time"] for c in ("c-off", "c-coach", "c-steering")} == {"c-off": 70.0, "c-coach": 72.0, "c-steering": 73.0}
        now = {p: e.record_class("simulation", Help("speed", p).identity()) for p in (0.5, 0.6, 1.0)}
        assert s.best(now[0.5])["lap_time"] == 88.0 and s.best(now[1.0])["lap_time"] == 60.0  # a lap driven today meets the old ones
        assert s.best(now[0.6]) is None and s.best(then) is None  # practice is no record
        assert s.best(at_pace("older physics", 0.5))["lap_time"] == 50.0  # still apart from today's
        after = [tuple(r) for r in s.db.execute("SELECT id, attempt, record_class, lap_time, valid, replay, meta FROM laps")]
        assert [(*r[:2], *r[3:]) for r in after] == [(*r[:2], *r[3:]) for r in before]
        assert [r[2] for r in after[:3]] == [r[2] for r in before[:3]] and len(s.bests()) == 6
        s.close()


def test_a_migration_that_breaks_changes_nothing(tmp_path, monkeypatch):
    from backend.records import store as module

    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))
    before = old_database(tmp_path, 2, [("c", 60.0, dict(mode="speed", pace=0.5), "race", 1)])
    monkeypatch.setattr(module, "choose_best", lambda *_: (_ for _ in ()).throw(RuntimeError("power cut")))
    with pytest.raises(RuntimeError):
        Store()
    monkeypatch.undo()
    import sqlite3

    db = sqlite3.connect(tmp_path / "records.sqlite")
    assert db.execute("SELECT id, attempt, record_class, lap_time, valid, replay, meta FROM laps").fetchall() == before
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2 and db.execute("SELECT * FROM bests").fetchall() == [("c", 1)]
    db.close()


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
