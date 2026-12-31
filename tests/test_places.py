"""What goes wrong in one part of the game stays there: the places with their simulations, the builder, the packer. With real processes that are really ended."""

import asyncio
import contextlib
import functools
import io
import json
import os
import pathlib
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time

import pytest
import websockets
from test_service import SHARED, live, loaded, order_from

from tools.bot import Bot, http

SERVICE = """
import sys, uvicorn
from backend.service import app, game, link
for name, value in {settings!r}.items():
    setattr(game, name, value)
class Quick(link.Patience):  # as patient as the game, but a minute is a tenth of a second
    def __init__(self, within_s, first_s, most_s, deaths=3):
        super().__init__(within_s, first_s / 60, most_s / 60, deaths)
link.Patience = game.Patience = Quick
a = app.create(sessions={sessions})
@a.get("/v1/test/processes")
def processes():
    g = a.state.game
    pid = lambda p: p.link.process.pid if p.link else None
    return dict(places=[pid(p) for p in g.places], builder=pid(g.builder), packer=pid(g.packer))
a.router.routes.insert(0, a.router.routes.pop())
uvicorn.run(a, host="127.0.0.1", port={port}, log_level="warning", ws_per_message_deflate=False)
"""


@contextlib.contextmanager
def service(home, sessions=1, **settings):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([sys.executable, "-c", SERVICE.format(settings=settings, sessions=sessions, port=port)], env=dict(os.environ, CAR_GAME_HOME=str(home), CAR_GAME_STALE_INPUT_MS="400"))
    base = f"http://127.0.0.1:{port}"
    try:
        until(lambda: http(base, "/v1/ready")["ready"], 60)
        yield base
        assert p.poll() is None  # whatever has happened: the service itself never went away
    finally:
        p.terminate()
        p.wait(20)


def until(true, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        with contextlib.suppress(OSError):
            if z := true():
                return z
        time.sleep(0.05)
    raise AssertionError("this has not happened in time")


@pytest.fixture(scope="module")
def home(tmp_path_factory):
    return tmp_path_factory.mktemp("home")


@pytest.fixture(scope="module")
def both(home):
    with service(home, sessions=2, PACKING_S=2.0) as base:
        yield base


def nobody_plays(base):
    return until(lambda: all(up(base)) and http(base, "/v1/ready")["playing"] is False)


@pytest.fixture
def two(both):
    """The game with two places, as it is deployed. Both are free: a test that has failed may have left a race behind."""
    nobody_plays(both)
    return both


class StoodStill(AssertionError):
    """The computer did not let the game run for so long that it paused a race, as it should."""


def repeated(test):
    """On a shared computer, a test in which that has happened gets two more chances, like the races in test_service.py. Nothing else about it is different."""
    @functools.wraps(test)
    def f(two, **more):
        for left in (2, 1, 0) if SHARED else (0,):
            try:
                return test(two=two, **more)
            except StoodStill as e:
                print("paused:", e)
                if not left:
                    raise
                nobody_plays(two)

    return f


def processes(base):
    return http(base, "/v1/test/processes")


def up(base):
    return processes(base)["places"]


def end(pid, how=signal.SIGKILL):
    os.kill(pid, how)


class Race:
    """A race in a window of its own. ``at``: {tick: what to do then}. After ``ticks`` it turns into the wall, which is there after 300, 400 and 800."""

    def __init__(self, base, window, ticks=300, at=None, track="Austin"):
        self.base, self.window, self.ticks, self.at, self.track = base, window, ticks, dict(at or {}), track
        self.seen, self.came, self.events, self.doing, self.saved, self.closed = [], [], [], [], None, None

    async def drive(self):
        code, a = await asyncio.to_thread(order_from, self.base, self.window, track=self.track, mode="race", opponent=dict(level="normal"))
        assert code == 200, a
        s = await asyncio.to_thread(loaded, self.base, a["attempt"])
        assert s["status"] == "ready", s
        bot = Bot(await asyncio.to_thread(http, self.base, f"/v1/assets/courses/{s['course']}"))
        self.attempt = a["attempt"]
        async with live(self.base, self.attempt) as ws:
            await ws.send('{"type":"start"}')
            async with asyncio.timeout(60):
                try:
                    async for text in ws:
                        m = json.loads(text)
                        if m["type"] == "state":
                            self.seen.append(m["tick"])
                            self.came.append(time.perf_counter())
                            if (do := self.at.pop(m["tick"], None)) or (do := next((self.at.pop(k) for k in sorted(self.at) if 0 <= k < m["tick"]), None)):
                                self.doing.append(asyncio.create_task(asyncio.to_thread(do)))  # the driver goes on
                            want = bot(m) if m["tick"] < self.ticks else dict(steer=1.0, throttle=0.5, brake=0, gear="F")
                            await ws.send(json.dumps(dict(v=1, type="input", attempt=self.attempt, seq=len(self.seen), **want)))
                        elif m["type"] == "saved":
                            self.saved = m
                            return self
                        elif m["type"] == "event":
                            self.events.append(m)
                            if m["event"] in ("died", "suspended"):
                                return self
                except websockets.ConnectionClosed as e:
                    self.closed = e
        return self

    def undisturbed(self):
        """From the countdown to the wall, without a pause. macOS sometimes does not let the service run for 15 to 30 ms, and then a state is skipped: that says nothing about
        the game, so milliseconds are judged by tools/measure_sessions.py. What once was wrong here took 100 to 300."""
        if any(e["event"] == "suspended" and e["reason"] in ("late", "no_input") for e in self.events):
            raise StoodStill(self.events)
        assert [e["event"] for e in self.events if e["event"] in ("died", "suspended", "held")] == [], self.events
        assert self.events[-1]["event"] == "end" and self.events[-1]["outcome"] == "wall"
        assert self.saved["saved"], self.saved
        missing = self.seen[-1] - self.seen[0] + 1 - len(self.seen)
        assert self.seen == sorted(set(self.seen)) and (SHARED or missing <= len(self.seen) // 100), missing
        assert SHARED or max(b - a for a, b in zip(self.came, self.came[1:], strict=False)) < 0.080  # [s] between two states
        return True


def driven(*races):
    async def go():
        await asyncio.gather(*(r.drive() for r in races))
        await asyncio.gather(*(t for r in races for t in r.doing))

    asyncio.run(go())
    return races[0] if len(races) == 1 else races


# ---------------------------------------------------------------- the helpers
@repeated
def test_a_race_goes_on_when_the_helpers_die(two):
    before = processes(two)
    r = driven(Race(two, "a", at={50: lambda: end(before["builder"]), 100: lambda: end(before["packer"]), 299: lambda: end(until(lambda: processes(two)["packer"]))}))
    assert r.undisturbed()
    after = until(lambda: (z := processes(two)) and all((z["builder"], z["packer"])) and z)
    assert after["builder"] != before["builder"] and after["packer"] != before["packer"] and after["places"] == before["places"]
    assert any(z["replay"] == r.saved["replay"] for z in http(two, "/v1/results")["results"])
    assert download(two, r.saved["replay"])[:2] == b"PK"  # the lap is complete, and so is the new packer


def download(base, replay):
    import urllib.request

    with urllib.request.urlopen(f"{base}/v1/results/{replay}/telemetry", timeout=30) as f:
        return f.read()


@repeated
def test_a_packer_that_hangs_costs_no_lap(two):
    r = driven(Race(two, "a", at={200: lambda: end(processes(two)["packer"], signal.SIGSTOP)}))
    assert r.undisturbed()
    until(lambda: processes(two)["packer"])
    assert download(two, r.saved["replay"])[:2] == b"PK"


@repeated
def test_an_order_does_not_need_the_builder(two):
    """It dies while it works on a course that nobody has loaded yet. The simulation then does it all itself, and a second race is not disturbed."""
    def order():
        code, a = order_from(two, "b", track="Spielberg", mode="race", opponent=dict(level="easy"))
        assert code == 200
        time.sleep(0.1)
        end(processes(two)["builder"])
        answers.append(loaded(two, a["attempt"]))

    answers, r = [], Race(two, "a", ticks=400)

    async def go():
        t = asyncio.create_task(r.drive())
        while not r.seen:
            await asyncio.sleep(0.05)
        await asyncio.to_thread(order)
        await t

    asyncio.run(go())
    assert answers[0]["status"] == "ready" and answers[0]["ghost"], answers
    assert r.undisturbed()


# ---------------------------------------------------------------- the simulations
@repeated
def test_two_races_at_once_and_one_simulation_dies(two):
    refused, before = [], up(two)

    def third():
        t = time.monotonic()
        refused.append((*order_from(two, "c", mode="practice"), time.monotonic() - t))

    a, b = driven(Race(two, "a", ticks=400, at={20: third, 200: lambda: end(before[0])}), Race(two, "b", ticks=400))
    code, answer, took = refused[0]
    assert code == 409 and "All places are taken" in answer["detail"] and took < 2
    dead, alive = (a, b) if a.events[-1]["event"] == "died" else (b, a)
    assert dead.events[-1]["event"] == "died" and "started again" in dead.events[-1]["reason"], dead.events
    assert alive.undisturbed()
    after = until(lambda: all(z := up(two)) and z)
    assert after[0] != before[0] and after[1] == before[1]
    assert driven(Race(two, "c")).undisturbed()


def test_who_does_not_name_a_race_gets_the_one_that_waits(two):
    """And not just the first empty place: which one an order gets depends on which simulation is up first, and nothing ever came from the other."""
    async def begun(ws):
        await ws.send('{"type":"start"}')
        while (m := json.loads(await asyncio.wait_for(ws.recv(), 5)))["type"] != "state":
            pass
        return m

    async def ordered(window):
        code, a = await asyncio.to_thread(order_from, two, window, mode="practice")
        assert code == 200 and (await asyncio.to_thread(loaded, two, a["attempt"]))["status"] == "ready", a
        return a["attempt"]

    async def go():
        async with live(two, await ordered("a")) as first:  # it has the first place
            await begun(first)
            waits = await ordered("b")
        async with live(two) as ws:  # by now the first place is empty
            assert (await begun(ws))["attempt"] == waits

    asyncio.run(go())


@repeated
def test_who_has_lost_a_simulation_can_order_again_at_once(two):
    """While the other place is taken, too: their own is coming back, and that is worth waiting for."""
    before, again = up(two), []

    async def loses():
        code, z = await asyncio.to_thread(order_from, two, "b", mode="practice")
        assert code == 200 and (await asyncio.to_thread(loaded, two, z["attempt"]))["status"] == "ready"
        async with live(two, z["attempt"]) as ws:
            await ws.send('{"type":"start"}')
            while json.loads(await ws.recv())["type"] != "state":
                pass
            end(before[place])
            while json.loads(await ws.recv()).get("event") != "died":
                pass
            again.append(await asyncio.to_thread(order_from, two, "b", mode="practice"))

    r = Race(two, "a", ticks=800)

    async def go():
        t = asyncio.create_task(r.drive())
        while not r.seen:
            await asyncio.sleep(0.05)
        await loses()
        await t

    place = 1  # the first race gets the first place
    asyncio.run(go())
    assert again[0][0] == 200 and loaded(two, again[0][1]["attempt"])["status"] == "ready", again
    assert r.undisturbed() and up(two)[0] == before[0] and up(two)[1] != before[1]


@repeated
def test_what_one_player_does_is_not_felt_by_the_other(two):
    """Pause, go on, try again, and a window that is gone without a word. Then somebody else gets the place."""
    r, took = Race(two, "a", ticks=800), []

    async def other():
        code, z = await asyncio.to_thread(order_from, two, "b", mode="practice", track="Spielberg")
        assert code == 200 and (await asyncio.to_thread(loaded, two, z["attempt"]))["status"] == "ready"
        ws = await live(two, z["attempt"])
        await ws.send('{"type":"start"}')
        async with asyncio.timeout(20):
            pause, on = dict(type="suspend", reason="focus"), dict(type="resume")
            for tell, heard in ((None, "state"), (pause, "held"), (on, "state"), (None, "suspended"), (on, "resumed"), (dict(type="restart", key="x"), "restarted"), (None, "state"), (pause, "held")):  # it never steers, so it is paused by itself after GO
                if tell:
                    await ws.send(json.dumps(tell))
                while heard not in ((m := json.loads(await ws.recv()))["type"], m.get("event")):
                    pass
        ws.transport.abort()
        t = time.monotonic()
        while (await asyncio.to_thread(order_from, two, "c", mode="practice"))[0] != 200:
            pass
        took.append(time.monotonic() - t)

    async def go():
        t = asyncio.create_task(r.drive())
        while not r.seen:
            await asyncio.sleep(0.05)
        await other()
        assert "wall" not in [e.get("outcome") for e in r.events]  # all of that was beside the race
        await t

    asyncio.run(go())
    assert r.undisturbed() and took[0] < 10


@repeated
def test_two_players_save_while_backups_are_made(home, two):
    """Every lap is there once, with its recording, also in every backup."""
    def backup():
        out = subprocess.run([sys.executable, "-m", "backend.service.cli", "backup"], env=dict(os.environ, CAR_GAME_HOME=str(home)), capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(out)) as z:
            (tmp := home / f"backup-{len(kept)}.sqlite").write_bytes(z.extractfile("records.sqlite").read())
            kept.append(laps(tmp, {pathlib.PurePath(n).name for n in z.getnames()}))

    def laps(database, files):
        with contextlib.closing(sqlite3.connect(database)) as db:
            rows = db.execute("SELECT attempt, replay FROM laps").fetchall()
        assert len({a for a, _ in rows}) == len(rows) and all(any(replay in f for f in files) for _, replay in rows if replay)
        return len(rows)

    kept, before = [], len(http(two, "/v1/results?limit=1000")["results"])
    for k in range(3):
        a, b = driven(Race(two, "a", at={250: backup}), Race(two, "b", at={350: backup}))
        assert a.undisturbed() and b.undisturbed(), k
    assert laps(home / "records.sqlite", {f.name for f in (home / "replays").iterdir()}) == before + 6 and len(kept) >= 3


def test_a_simulation_that_keeps_dying_is_left_alone(home):
    with service(home, STARTING_S=20.0) as base:
        for _ in range(2):
            end(until(lambda: up(base)[0]))
            until(lambda: http(base, "/v1/ready")["ready"] is False)
            code, a = order_from(base, "a")  # waits for the new one
            assert code == 200 and loaded(base, a["attempt"])["status"] == "ready", a
        end(up(base)[0])
        until(lambda: up(base)[0] is None)
        code, a = order_from(base, "a")
        assert code == 503 and "left alone" in a["detail"], a
        assert http(base, "/v1/ready")["ready"] is False  # with status 200: a container that is told to be ill would be started anew
        assert http(base, "/v1/catalog")["tracks"] and "results" in http(base, "/v1/results") and "best" in http(base, "/v1/best?track=Austin")
        until(lambda: http(base, "/v1/ready")["ready"], 30)  # the next try, by itself
        assert driven(Race(base, "a")).undisturbed()


# ---------------------------------------------------------------- pauses and updates
def test_only_a_race_that_stands_still_gives_way(home):
    """With ten minutes shortened to one and a half seconds."""
    async def go():
        a = Race(base, "a", ticks=10**6, at={300: lambda: refused.append(order_from(base, "b", mode="practice"))})
        t = asyncio.create_task(a.drive())
        while not refused:
            await asyncio.sleep(0.05)
        t.cancel()  # the page is gone, for all the service knows. Now one that stays:
        await asyncio.sleep(0.3)
        code, z = await asyncio.to_thread(order_from, base, "a", mode="practice")
        assert code == 200 and (await asyncio.to_thread(loaded, base, z["attempt"]))["status"] == "ready"
        async with live(base, z["attempt"]) as ws:
            await ws.send('{"type":"start"}')
            while json.loads(await ws.recv()).get("event") != "suspended":
                pass
            assert (await asyncio.to_thread(http, base, "/v1/ready"))["playing"]
            await asyncio.sleep(1.6)
            assert not (await asyncio.to_thread(http, base, "/v1/ready"))["playing"]  # an update need not wait for it
            await ws.send('{"type":"resume"}')  # nobody wanted the place: the player simply goes on
            while json.loads(await ws.recv())["type"] != "state":
                pass
            assert (await asyncio.to_thread(http, base, "/v1/ready"))["playing"]
            await asyncio.sleep(2.2)
            code, _ = await asyncio.to_thread(order_from, base, "b", mode="practice")
            assert code == 200
            with pytest.raises(websockets.ConnectionClosed) as e:
                while True:
                    await ws.recv()
            assert e.value.rcvd.code == 4408 and "ten minutes" in e.value.rcvd.reason

    refused = []
    with service(home, PAUSED_S=1.5) as base:
        asyncio.run(go())
    assert refused[0][0] == 409  # it had been driven for much longer than that


def note(home, **what):
    (home / "update.json").write_text(json.dumps(what))


def test_a_closed_game_revives_no_expired_race(home):
    """An update has closed the game and has heard that nobody plays. It relies on that, so whoever comes back too late hears why, however they try. Ten minutes are one and a half seconds here."""
    async def ask(base, path):
        return await asyncio.to_thread(http, base, path)

    async def playing(base):
        return (await ask(base, "/v1/ready"))["playing"]

    def close(yes=True):
        now = time.time()
        note(home, since=now, until=now + 60, closed=yes)

    async def refused(ws):
        with pytest.raises(websockets.ConnectionClosed) as e:
            while True:
                await ws.recv()
        assert e.value.rcvd.code == 4408 and "new version" in e.value.rcvd.reason

    async def ordered(base, window):
        code, a = await asyncio.to_thread(order_from, base, window, mode="practice")
        assert code == 200 and (await asyncio.to_thread(loaded, base, a["attempt"]))["status"] == "ready", a
        return a["attempt"]

    async def an_order(base):
        a = await ordered(base, "a")
        close()
        for _ in range(5):  # the page is still there: it keeps what it has
            await asyncio.sleep(0.4)
            await ask(base, f"/v1/attempts/{a}")
            assert await playing(base)
        await asyncio.sleep(1.3)
        assert not await playing(base)  # what the update hears
        for _ in range(3):
            assert (await ask(base, f"/v1/attempts/{a}"))["status"] == "ready" and not await playing(base)
        async with live(base, a) as ws:
            await refused(ws)
        assert not await playing(base)
        close(False)  # and without an update, a page that was hidden for a while goes on as ever
        await ask(base, f"/v1/attempts/{a}")
        assert await playing(base)
        async with live(base, a) as ws:
            await ws.send('{"type":"start"}')
            while json.loads(await ws.recv())["type"] != "state":
                pass

    async def paused(base, window, kind):
        async def hears(what):
            async with asyncio.timeout(20):
                while what not in ((m := json.loads(await ws.recv()))["type"], m.get("event")):
                    if m.get("event") == "held":  # the computer stood still in the countdown, so the start waits: the player goes on
                        await ws.send('{"type":"resume"}')

        async with live(base, await ordered(base, window)) as ws:
            await ws.send('{"type":"start"}')
            await hears("suspended")  # nobody steers
            close()
            await ws.send('{"type":"resume"}')  # in time: whoever has a race open can go on with it
            await hears("state")
            assert await playing(base)
            await hears("suspended")
            await asyncio.sleep(1.7)
            await ws.send(json.dumps(dict(type=kind, key="k", reason="focus")))
            await refused(ws)

    async def go(base):
        await an_order(base)
        for two in (("resume", "restart"), ("suspend", "start")):
            close(False)
            await asyncio.gather(*(paused(base, w, kind) for w, kind in zip("ab", two, strict=True)))
            assert not await playing(base)

    try:
        with service(home, sessions=2, PAUSED_S=1.5, OPENING_S=1.0) as base:
            asyncio.run(go(base))
    finally:
        (home / "update.json").unlink(missing_ok=True)


def test_an_update_that_has_waited_for_long_lets_nobody_begin(home, two):
    now = time.time()
    try:
        note(home, since=now - 1700, until=now + 60)
        code, a = order_from(two, "a")
        assert code == 200 and loaded(two, a["attempt"])["status"] == "ready"  # not that long yet

        async def go():
            async with live(two, a["attempt"]) as ws:
                note(home, since=now - 1900, until=now + 60)
                code, z = await asyncio.to_thread(order_from, two, "b")
                assert code == 503 and "new version" in z["detail"]
                for key in ("k1", "k2"):  # who has a race open can go on with it
                    await ws.send(json.dumps(dict(type="restart", key=key)))
                    while (m := json.loads(await ws.recv()))["type"] != "restarted":
                        pass
                return m["attempt"]

        assert asyncio.run(go()) == f"{a['attempt']}.2"
        for others in (dict(since=now - 9000, until=now - 1), dict(since=now, until=now + 60), dict(until=1), dict(since="soon", until=now + 60)):
            note(home, **others)
            assert order_from(two, "b")[0] == 200, others  # an old note, or a broken one, locks nobody out
        note(home, since=now, until=now + 60, closed=True)
        assert order_from(two, "b")[0] == 503
    finally:
        (home / "update.json").unlink()


# ---------------------------------------------------------------- without a service
def test_patience():
    from backend.service.link import Patience

    p = Patience(within_s=300, first_s=300, most_s=3600)
    assert [p.after_death(t) for t in (0, 200, 400)] == [0, 0, 0]  # never three within five minutes
    assert p.after_death(450) == 300  # the third since 200
    assert p.after_death(760) == 600  # it was back at 750
    assert [p.after_death(t) for t in (1400, 2700, 5200, 9000)] == [1200, 2400, 3600, 3600]
    assert p.after_death(9000 + 3600 + 301) == 0  # it has held out
