"""Do the places really have nothing to do with each other? Against a server of its own: python -m prototypes.sessions.check

One person drives all the time. Beside that race, others pause, restart, leave, crash and are killed. The race must not notice.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import signal
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error

import numpy as np
import websockets

from tools.bot import Bot

from .bench import ask

PORT = 8028
BASE = f"http://127.0.0.1:{PORT}"
RACE = dict(track="Austin", handling="simcade", opponent=dict(level="normal"))


class Person:
    def __init__(self, name, order=RACE, drive=None):
        self.name, self.order, self.drive = name, order, drive
        self.seen, self.events, self.came, self.n = [], [], [], 0

    async def __aenter__(self):
        self.s = await self.orders()
        self.bot = self.drive or Bot(await asyncio.to_thread(ask, BASE, f"/v1/assets/courses/{self.s['course']}"))
        self.ws = await websockets.connect(f"{BASE.replace('http', 'ws')}/v1/live?attempt={self.s['attempt']}", origin=BASE, max_size=None)
        self.attempt, self.seq = self.s["attempt"], 0
        await self.ws.send('{"type":"start"}')
        self.task = asyncio.create_task(self.drives())
        return self

    async def __aexit__(self, *_):
        await self.ws.close()
        self.task.cancel()

    async def orders(self):
        a = (await asyncio.to_thread(ask, BASE, "/v1/attempts", self.order, self.name))["attempt"]
        while (s := await asyncio.to_thread(ask, BASE, f"/v1/attempts/{a}", None, self.name))["status"] == "preparing":
            await asyncio.sleep(0.05)
        if s["status"] != "ready":
            raise RuntimeError(s["text"])
        return s

    async def drives(self):
        try:
            async for text in self.ws:
                m = json.loads(text)
                if m["type"] == "state" and m["attempt"] == self.attempt:
                    self.state = m
                    self.came.append((time.perf_counter(), m["tick"]))
                    if m["phase"] in ("countdown", "driving"):
                        self.seq += 1
                        await self.ws.send(json.dumps(dict(v=1, type="input", attempt=self.attempt, seq=self.seq, **self.bot(m))))
                elif m["type"] == "restarted":
                    self.attempt, self.seq, self.came = m["attempt"], 0, []
                elif m["type"] in ("event", "saved"):
                    self.events.append(m)
                    if m["type"] == "saved":
                        await self.tell("restart", key=f"r{(n := self.n)}")
                        self.n = n + 1
        except websockets.ConnectionClosed as e:
            self.closed = e.rcvd and (e.rcvd.code, e.rcvd.reason)

    async def tell(self, kind, **more):
        await self.ws.send(json.dumps(dict(type=kind, **more)))

    async def hears(self, name, seconds=5):
        async with asyncio.timeout(seconds):
            while not (e := [e for e in self.events if name in (e.get("event"), e["type"])]):
                await asyncio.sleep(0.01)
        return e[-1]

    def silence(self, since):
        t = [t for t, _ in self.came if t >= since]
        return float(np.diff(t).max() * 1e3) if len(t) > 1 else None


def refused(name, order=RACE):
    try:
        ask(BASE, "/v1/attempts", order, name)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())["detail"]


def simulations(pid):
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout.splitlines()
    rows = [line.split(None, 2) for line in out]
    kids = [int(p) for p, parent, c in rows if int(parent) == pid and "spawn_main" in c]
    return sorted(kids)  # builder first, then the places, in the order they were started


def report(what, **how):
    print(f"ok   {what}" + ("   " + ", ".join(f"{k} {v:.1f}" if isinstance(v, float) else f"{k} {v}" for k, v in how.items()) if how else ""), flush=True)


async def main():
    home = pathlib.Path(tempfile.mkdtemp(prefix="check-"))
    env = dict(os.environ, CAR_GAME_HOME=str(home), APEX_PLACES="2", APEX_IDLE_S="6")
    p = subprocess.Popen([sys.executable, "-m", "prototypes.sessions.server", "--port", str(PORT)], env=env)
    try:
        for _ in range(600):
            try:
                if all(z["up"] for z in ask(BASE, "/v1/ready")["places"]):
                    break
            except OSError:
                await asyncio.sleep(0.1)
        kids = simulations(p.pid)
        assert len(kids) == 3, kids

        # two at once who want the same: it is made once
        a, b = Person("a"), Person("b")
        await asyncio.gather(a.__aenter__(), b.__aenter__())
        assert a.s["ghost"] == b.s["ghost"] and a.s["attempt"] != b.s["attempt"]
        assert len(list((home / "ghosts").glob("[!.]*"))) == 1
        report("two races at the same time, one ghost made for both")
        await asyncio.sleep(4)
        assert a.state["phase"] == b.state["phase"] == "driving"

        t = time.perf_counter()
        code, text = await asyncio.to_thread(refused, "c")
        assert code == 409, text
        report("a third window is told that all places are taken", code=code)

        await b.tell("suspend", reason="focus")
        await b.hears("suspended")
        n = b.came[-1][1]
        await asyncio.sleep(1)
        assert b.came[-1][1] == n and a.state["phase"] == "driving"
        await b.tell("restart", key="x1")
        await asyncio.sleep(2.5)
        assert b.state["phase"] == "driving" and b.state["tick"] < a.state["tick"]
        report("pause and restart of one", other_silent_ms=a.silence(t))

        # a backup while both drive
        t = time.perf_counter()
        f = home / "backup.tar.gz"
        with f.open("wb") as out:
            await asyncio.to_thread(subprocess.run, [sys.executable, "-m", "backend.service.cli", "backup"], env=env, stdout=out, check=True)
        with tarfile.open(f) as z:
            assert "records.sqlite" in z.getnames()
        report("a backup while both drive", took_ms=(time.perf_counter() - t) * 1e3, other_silent_ms=max(a.silence(t), b.silence(t)))

        # one simulation is killed
        t = time.perf_counter()
        place = next(k for k, z in enumerate(ask(BASE, "/v1/ready")["places"]) if z["connected"])  # both are, so this is place 0
        os.kill(kids[1], signal.SIGKILL)
        for _ in range(200):
            if dead := [z for z in (a, b) if any(e.get("event") == "died" for e in z.events)]:
                break
            await asyncio.sleep(0.01)
        assert len(dead) == 1, place
        victim, other = dead[0], b if dead[0] is a else a
        report("a simulation is killed: its player is told", after_ms=(time.perf_counter() - t) * 1e3)
        await victim.__aexit__()
        while sum(z["up"] for z in ask(BASE, "/v1/ready")["places"]) < 2:
            await asyncio.sleep(0.05)
        back = time.perf_counter() - t
        assert other.state["phase"] in ("driving", "countdown") and not any(e.get("event") in ("died", "suspended") and e.get("reason") != "focus" for e in other.events), other.events
        report("its place is back, and the other race went on", back_s=back, other_silent_ms=other.silence(t))

        # the builder is killed while it works
        fresh = Person("d", dict(track="Spa", handling="simcade", opponent=dict(level="expert")))
        t = time.perf_counter()
        task = asyncio.create_task(fresh.orders())
        await asyncio.sleep(0.8)
        os.kill(kids[0], signal.SIGKILL)
        try:
            await task
            raise AssertionError("it should have failed")
        except RuntimeError as e:
            report("the builder is killed: who waits is told", text=repr(str(e)))
        async with fresh:
            assert fresh.s["ghost"]
            await asyncio.sleep(3.2)
            report("ordered again, it is made", after_s=time.perf_counter() - t, other_silent_ms=other.silence(t))
            # somebody pauses and goes away
            await fresh.tell("suspend", reason="focus")
            await asyncio.sleep(7)
            late = Person("e")
            async with late:
                await asyncio.sleep(0.5)
                assert fresh.closed[0] == 4408, fresh.closed
                assert other.state["phase"] in ("driving", "countdown")
                report("a place that was left alone goes to somebody else", told=repr(fresh.closed[1]))

        await other.__aexit__()
        await asyncio.sleep(1)

        # both crash again and again, and somebody makes backups all the time
        wall = lambda m: dict(steer=1.0, throttle=0.6, brake=0, gear="F")  # noqa: E731
        backups, short = 0, dict(track="Austin", handling="simcade", mode="race", opponent=dict(level="normal"))
        async with Person("f", short, wall) as f1, Person("g", short, wall) as g1:
            until = time.time() + 25
            while time.time() < until:
                f = home / f"backup-{backups}.tar.gz"
                with f.open("wb") as out:
                    await asyncio.to_thread(subprocess.run, [sys.executable, "-m", "backend.service.cli", "backup"], env=env, stdout=out, check=True)
                with tarfile.open(f) as z, tempfile.TemporaryDirectory() as d:
                    names = set(z.getnames())
                    z.extract("records.sqlite", d, filter="data")
                    db = sqlite3.connect(pathlib.Path(d) / "records.sqlite")
                    held = {f"replays/{r}.json.gz" for (r,) in db.execute("SELECT replay FROM laps WHERE replay IS NOT NULL")}
                    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and held <= names, held - names
                backups += 1
            each = [sum(e["type"] == "saved" and e["saved"] for e in z.events) for z in (f1, g1)]
        await asyncio.sleep(1)
        db = sqlite3.connect(home / "records.sqlite")
        n, different, kept = db.execute("SELECT count(*), count(DISTINCT attempt), count(replay) FROM laps").fetchone()
        files = len(list((home / "replays").glob("[!.]*")))
        assert n == different >= sum(each) > 4 and kept == files, (n, different, kept, files, each)
        report("two people save at the same time, backups in between", laps_each=each, in_database=n, recordings_kept=files, complete_backups=backups)

        # a second service on the same data folder: what Store does at its start
        w = home / "replays/.tmp-of-somebody-who-is-saving"
        (home / "replays").mkdir(exist_ok=True)
        w.write_bytes(b"half a lap")
        subprocess.run([sys.executable, "-c", "from backend.records.store import Store; Store()"], env=env, check=True)
        report("a second Store() on the same folder deletes what others are writing", deleted=not w.exists())
    finally:
        p.send_signal(signal.SIGTERM)
        p.wait(15)


if __name__ == "__main__":
    asyncio.run(main())
