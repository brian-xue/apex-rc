"""Two people race at the same time. What does each feel of the other, and of everything beside them? This decides whether a computer has room for two.

    uv run python -m tools.measure_sessions --minutes 10 --out race.json    # two races, and courses and ghosts are made during every second minute
    uv run python -m tools.measure_sessions --checks --out checks.json      # one race goes on while the other pauses, retries, closes and dies. Then both save 20 laps

The people are programs, each in a process of its own on this same computer, so they take a little of its time, too. On the server: deploy/gcp/measure.sh.

--proxy    the port of an HTTPS proxy in front of the game, as when it is deployed. Then --port says where the proxy looks for the game

A state is late when it comes more than 15 ms after the best of the last 200: then its picture is drawn without it.
"""

from __future__ import annotations

import argparse
import array
import asyncio
import contextlib
import gc
import gzip
import io
import json
import multiprocessing
import os
import pathlib
import shutil
import signal
import sqlite3
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from time import perf_counter

import numpy as np

from .bot import Bot
from .measure_load import FRESH, LINUX, memory, served, spread

TRACKS = ("Austin", "Spielberg", "Monza", "Budapest")  # one for each race
LIMITS = dict(tick_late_p99_ms=2, tick_late_max_ms=10, late_states_percent=0.1, pauses=0, first_ten_ticks_late_ms=10, gap_ms=30, refused_after_s=2, freed_after_s=10, memory_mb=2000)


def trusting():
    c = ssl.create_default_context()  # the proxy of a measurement has a certificate of its own
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    return c


def ask(base, path, body=None, window="nobody"):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", "X-Window": window})
    with urllib.request.urlopen(r, timeout=300, context=trusting() if base.startswith("https") else None) as f:
        d = f.read()
        return json.loads(gzip.decompress(d) if f.headers.get("Content-Encoding") == "gzip" else d)


class Person:
    """One window with one race after the other. ``wall``: turns into the wall after three seconds, so that a lap ends and is saved."""

    def __init__(self, base: str, window: str, track: str, wall: bool = False):
        self.base, self.window, self.track, self.wall = base, window, track, wall
        self.came, self.events, self.saved, self.n, self.state, self.closed = array.array("d"), [], 0, 0, None, None

    async def orders(self):
        t = perf_counter()
        a = (await asyncio.to_thread(ask, self.base, "/v1/attempts", dict(track=self.track, handling="simcade", opponent=dict(level="normal")), self.window))["attempt"]
        while (s := await asyncio.to_thread(ask, self.base, f"/v1/attempts/{a}", None, self.window))["status"] == "preparing":
            await asyncio.sleep(0.1)
        if s["status"] != "ready":
            raise RuntimeError(s["text"])
        self.attempt, self.ready_s = a, perf_counter() - t
        self.bot = Bot(await asyncio.to_thread(ask, self.base, f"/v1/assets/courses/{s['course']}"))
        return self

    async def drives(self, over=lambda: False):
        import websockets

        more, seq = dict(ssl=trusting()) if self.base.startswith("https") else {}, 0
        async with websockets.connect(f"{self.base.replace('http', 'ws')}/v1/live?attempt={self.attempt}", max_size=None, origin=self.base, **more) as self.ws:
            await self.ws.send('{"type":"start"}')
            try:
                async for text in self.ws:
                    now, m = perf_counter(), json.loads(text)
                    if m["type"] == "state" and m["attempt"] == self.attempt:
                        self.state = m
                        self.came.extend((now, self.n, m["tick"]))
                        if m["phase"] in ("countdown", "driving"):
                            seq += 1
                            want = dict(steer=1.0, throttle=0.5, brake=0, gear="F") if self.wall and m["tick"] >= 300 else self.bot(m)
                            await self.ws.send(json.dumps(dict(v=1, type="input", attempt=self.attempt, seq=seq, **want)))
                    elif m["type"] == "restarted":
                        self.attempt, seq = m["attempt"], 0
                    elif m["type"] == "saved":
                        self.saved += bool(m["saved"])
                        await self.again()
                    elif m["type"] == "event":
                        self.events.append((now, m["event"], m.get("reason")))
                        if m["event"] in ("suspended", "held") and m.get("reason") != "focus":  # not asked for: the game has fallen behind
                            await self.again()
                    if over():
                        return self
            except websockets.ConnectionClosed as e:
                self.closed = e.rcvd and (e.rcvd.code, e.rcvd.reason)
        return self

    async def again(self):
        self.n += 1
        await self.tell("restart", key=f"r{self.n}")

    async def tell(self, kind, **more):
        await self.ws.send(json.dumps(dict(type=kind, **more)))

    async def hears(self, *names, since=0.0, seconds=20):
        async with asyncio.timeout(seconds):
            while not any(t >= since and e in names for t, e, _ in self.events):
                await asyncio.sleep(0.005)

    async def sees(self, phase, seconds=20):
        async with asyncio.timeout(seconds):
            t = perf_counter()
            while not (self.came and self.came[-3] > t and self.state["phase"] == phase):
                await asyncio.sleep(0.005)


def person(k: int, base: str, out, stop, begin):
    """In a process of its own. Tells when its race is ready, and at the end what it has felt."""
    async def go():
        p = await Person(base, f"person-{k}", TRACKS[k]).orders()
        gc.disable()  # a browser has none that could hold up a state
        out.put((k, "ready"))
        await asyncio.to_thread(begin.wait)
        await asyncio.sleep(0.0137 * k)  # the ticks of two races neither fall together by design nor apart
        await p.drives(stop.is_set)
        return dict(came=p.came, events=p.events, saved=p.saved, ready_s=p.ready_s)

    try:
        out.put((k, asyncio.run(go())))
    except Exception as e:  # noqa: BLE001 - told in the result
        out.put((k, dict(failed=f"{type(e).__name__}: {e}")))


@contextlib.contextmanager
def people(base: str, n: int):
    """n of them race. -> a function that ends it and gives what each has felt."""
    ctx = multiprocessing.get_context("spawn")
    said, stop, begin = ctx.Queue(), ctx.Event(), ctx.Event()
    all_ = [ctx.Process(target=person, args=(k, base, said, stop, begin), daemon=True) for k in range(n)]

    def heard(one=None):
        k, z = said.get(timeout=300)
        if isinstance(z, dict) and "failed" in z:
            raise SystemExit(f"person {k}: {z['failed']}")
        return k, z

    def end():
        stop.set()
        return [z for _, z in sorted((heard() for _ in all_), key=lambda x: x[0])]

    for p in all_:  # one after the other: so each waits only for its own course and ghost
        p.start()
        heard()
    begin.set()
    try:
        yield end
    finally:
        for p in all_:
            p.terminate()


# ---------------------------------------------------------------- what they felt
def felt(z: dict, since: float = 0.0, until: float = float("inf")) -> dict:
    c = np.array(z["came"]).reshape(-1, 3)
    c = c[(c[:, 0] >= since) & (c[:, 0] <= until)]
    late, gaps, lost = [], [], 0
    for r in np.unique(c[:, 1]):
        t, k = c[c[:, 1] == r][:, 0], c[c[:, 1] == r][:, 2]
        d = t - k * 0.01
        best = np.lib.stride_tricks.sliding_window_view(np.r_[np.full(199, np.inf), d], 200).min(1)
        late += (d - best).tolist()
        gaps += np.diff(t).tolist()
        lost += int(k[-1] - k[0] + 1 - len(k))
    late = np.array(late)
    pauses = [(e, why) for t, e, why in z["events"] if e in ("suspended", "held", "died") and why != "focus" and since <= t <= until]
    return dict(states=len(late), late_states_percent=round(float((late > 0.015).mean() * 100), 3), gap_ms=spread(gaps), lost=lost, pauses=pauses, laps_saved=z["saved"], ready_s=round(z["ready_s"], 1))


def ticks(folder: pathlib.Path) -> list[dict]:
    """Of every simulation: how late each tick began, how long it took, and the first ten after the first GO of a process."""
    out = []
    for f in sorted(folder.glob("ticks-*.json")):
        r = json.loads(f.read_text())
        late, work = ([x for z in r["races"] for x in z[k]] for k in ("late", "work"))
        ms = np.array([x for _, k, x, _ in late if k >= 0]) * 1e3
        first = [x * 1e3 for i, k, x, _ in late if i == late[0][0] and 0 <= k < 10]
        out.append(dict(late_ms=spread(ms / 1e3, 2), more_than_2_ms=int((ms > 2).sum()), more_than_10_ms=int((ms > 10).sum()), work_ms=spread([x for _, k, x, _ in work if k >= 0], 2), first_ten_late_ms=round(max(first), 2),
                        collector_ms=spread([d for _, d, _ in r["collected"]], 1), file=f.name))
    return out


def moments(out: dict, folder: pathlib.Path) -> list[dict]:
    """The worst of it: when it was, and what went on. Ticks that began more than 5 ms late, gaps of more than 20 ms between two states, and when the service stood still."""
    t0, made, z = out.pop("began"), out.pop("made"), []
    building = lambda a, b: any(s < b and e > a for s, e in made)  # noqa: E731
    for f in sorted(folder.glob("ticks-*.json")):
        r = json.loads(f.read_text())
        late, work, seen = [x for q in r["races"] for x in q["late"] if x[1] >= 0], {(n, k): w for q in r["races"] for n, k, w, _ in q["work"]}, 0.0
        for i, (n, k, x, t) in enumerate(late):
            if x > 0.005 and t > seen:  # the first of several: those after it catch up
                seen = t + 0.2
                around = late[i:i + 20]
                z.append(dict(what="tick", who=f.stem, at_s=t - t0, ms=max(q[2] for q in around) * 1e3, ticks=sum(q[2] > 0.005 for q in around), tick=int(k), run=int(n), work_before_ms=work.get((n, k - 1), 0) * 1e3,
                              collector_ms=sum(d for s, d, _ in r["collected"] if t - 0.1 < s < t) * 1e3, building=building(t - x, t)))
    for p, person_ in enumerate(out.pop("heard")):
        c = np.array(person_["came"]).reshape(-1, 3)
        for i in np.flatnonzero((np.diff(c[:, 0]) > 0.020) & (np.diff(c[:, 1]) == 0)):
            z.append(dict(what="gap", who=f"person {p}", at_s=c[i, 0] - t0, ms=(c[i + 1, 0] - c[i, 0]) * 1e3, tick=int(c[i, 2]), run=int(c[i, 1]), building=building(c[i, 0], c[i + 1, 0])))
    if (f := folder / "stalls.json").is_file():
        for t, took, cpu in json.loads(f.read_text())["stalls"]:
            if t > t0:
                z.append(dict(what="service", who="service", at_s=t - t0, ms=took * 1e3, processor_ms=cpu * 1e3, building=building(t, t + took)))
    z = [m for m in z if m["at_s"] > 0]
    worst = sorted(z, key=lambda m: -m["ms"])[:40]
    return [{k: round(v, 3 if k == "at_s" else 1) if isinstance(v, float) else v for k, v in m.items()} for m in sorted(worst, key=lambda m: m["at_s"])]


def beside_ghosts(folder: pathlib.Path, began: float, ended: float, made: list) -> dict:
    """The ticks of both races, apart: those that fell into the making of a ghost, and all others."""
    late, work = [], []
    for f in sorted(folder.glob("ticks-*.json")):
        for r in json.loads(f.read_text())["races"]:
            late += [(t, x) for _, k, x, t in r["late"] if k >= 0]
            work += [(t, x) for _, k, x, t in r["work"] if k >= 0]
    out, spans = {}, sorted((max(s, began), min(e, ended)) for s, e in made if s < ended)
    for name, z in (("late_ms", late), ("work_ms", work)):
        t, x = np.array(z).T
        inside = np.zeros(len(t), bool)
        for s, e in spans:
            inside |= (t >= s) & (t <= e)
        for what, these in (("while_made", inside), ("else", ~inside)):
            these = these & (t >= began) & (t <= ended)
            out.setdefault(what, {})[name] = spread(x[these], 2)
            if name == "late_ms":
                out[what].update(more_than_2_ms=int((x[these] > 0.002).sum()), more_than_10_ms=int((x[these] > 0.010).sum()))
    seconds = sum(e - s for s, e in spans)
    out["while_made"]["seconds"], out["else"]["seconds"] = round(seconds, 1), round(ended - began - seconds, 1)
    return out


def processors() -> np.ndarray:
    return np.array([float(v) for v in pathlib.Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]) if LINUX else np.zeros(8)


def share(d: np.ndarray) -> dict:
    return dict(busy_percent=round(float(100 * (1 - (d[3] + d[4]) / d.sum())), 1), stolen_percent=round(float(100 * d[7] / d.sum()), 3)) if d.sum() else {}


# ---------------------------------------------------------------- the long run
def race(base: str, near: str, a) -> dict:
    """Both drive lap after lap. In every second minute the builder makes one ghost after the other that nobody has asked for before."""
    made, over, used = [], threading.Event(), []

    def builds():
        k = 0
        while not over.is_set():
            if (perf_counter() - t0) % (2 * a.period) < a.period:
                over.wait(0.2)
                continue
            t = perf_counter()
            ask(near, "/v1/measure/build", dict(track=FRESH[(k // 2) % len(FRESH)], direction=("forward", "reverse")[k // 2 // len(FRESH) % 2], grip=1.0, opponent=dict(driver=dict(controller="slip-rl", seed=1, v_cap=8.0 + 0.013 * k))))
            made.append((t, perf_counter()))
            k += 1

    with people(base, a.races) as end:
        t0, p0 = perf_counter(), processors()
        b = threading.Thread(target=builds, daemon=True)
        if a.ghosts == "on":
            b.start()
        while perf_counter() - t0 < a.minutes * 60:
            time.sleep(min(10, a.minutes * 60))
            used.append(sum(memory(near)))
        t1, busy = perf_counter(), share(processors() - p0)
        heard = end()
        over.set()
        if a.ghosts == "on":
            b.join(120)
    building = sum(min(e, t1) - s for s, e in made if s < t1)
    return dict(ghosts=a.ghosts, people=[felt(z) for z in heard], began=t0, ended=t1, made=made, heard=heard, ghosts_made=len(made), building_percent=round(100 * building / (t1 - t0)), ghost_s=spread([(e - s) / 1e3 for s, e in made]), memory_mb=max(used), processors=busy)


# ---------------------------------------------------------------- one goes on, whatever the other does
def checks(base: str, near: str, home: pathlib.Path, laps: int) -> dict:
    out, marks = {}, []

    @contextlib.contextmanager
    def beside(what):
        t = perf_counter()
        yield
        marks.append((what, t, perf_counter() + 0.25))

    def order(window):
        t = perf_counter()
        try:
            ask(base, "/v1/attempts", dict(track="Monza", mode="practice"), window)
            return 200, perf_counter() - t
        except urllib.error.HTTPError as e:
            return e.code, perf_counter() - t

    async def go():
        async def comes(window):
            p = await Person(base, window, TRACKS[1]).orders()
            tasks.append(asyncio.create_task(p.drives()))
            await p.sees("driving")
            return p

        tasks = []
        with beside("somebody loads a race and begins"):
            b = await comes("b")
        with beside("a third window is refused"):
            code, out["refused_after_s"] = await asyncio.to_thread(order, "c")
        assert code == 409, code
        with beside("pause and go on"):
            t = perf_counter()
            await b.tell("suspend", reason="focus")
            await b.hears("suspended", since=t)
            await asyncio.sleep(1)
            await b.tell("resume")
            await b.sees("driving")
        with beside("retry"):
            await b.again()
            await b.sees("countdown")
            await b.sees("driving")
        with beside("records, and downloads of laps"):
            for replay in [z["replay"] for z in (await asyncio.to_thread(ask, base, "/v1/results"))["results"] if z["replay"]][:5]:
                await asyncio.to_thread(lambda r=replay: urllib.request.urlopen(f"{near}/v1/results/{r}/telemetry").read())
                out["downloads"] = out.get("downloads", 0) + 1
        with beside("a window closes, and its place is free"):
            b.ws.transport.abort()
            t = perf_counter()
            while (await asyncio.to_thread(order, "c"))[0] != 200:
                pass
            out["freed_after_s"] = perf_counter() - t
        await asyncio.sleep(4)  # what c has ordered is given up
        b = await comes("b")
        before = ask(near, "/v1/measure/processes")
        with beside("a simulation is killed, and comes back"):
            t = perf_counter()
            os.kill(before["places"][1], signal.SIGKILL)
            await b.hears("died", since=t)
            out["told_after_ms"] = (perf_counter() - t) * 1e3
            while not all(ask(near, "/v1/measure/processes")["up"]):
                await asyncio.sleep(0.05)
            out["place_back_after_s"] = perf_counter() - t
        assert ask(near, "/v1/measure/processes")["places"][0] == before["places"][0]
        with beside("the builder is killed"):
            os.kill(before["builder"], signal.SIGKILL)
            await asyncio.sleep(4)
        for t in tasks:
            t.cancel()

    out["laps"] = asyncio.run(both_save(base, home, laps))  # first, so that there are laps to look at
    with people(base, 1) as end:
        time.sleep(4)
        asyncio.run(go())
        (a,) = end()
    out["beside"] = {what: felt(a, t0, t1)["gap_ms"]["max"] for what, t0, t1 in marks}
    out["other"] = felt(a)
    return out


async def both_save(base: str, home: pathlib.Path, laps: int) -> dict:
    """Two people crash again and again, and somebody makes backups all the time. Then every lap must be there once, with its recording, also in each backup."""
    def backup():
        p = subprocess.run([sys.executable, "-m", "backend.service.cli", "backup"], env=dict(os.environ, CAR_GAME_HOME=str(home)), capture_output=True, check=True)
        with tarfile.open(fileobj=io.BytesIO(p.stdout)) as z, tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "records.sqlite").write_bytes(z.extractfile("records.sqlite").read())
            return complete(pathlib.Path(d) / "records.sqlite", {pathlib.PurePath(n).name for n in z.getnames()})

    def complete(database, files):
        with contextlib.closing(sqlite3.connect(database)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            rows = db.execute("SELECT attempt, replay FROM laps").fetchall()
        assert len({a for a, _ in rows}) == len(rows), "a lap is there twice"
        assert not (missing := [r for _, r in rows if r and not any(f.startswith(r) for f in files)]), missing
        return len(rows)

    before = complete(home / "records.sqlite", {f.name for f in (home / "replays").iterdir()}) if (home / "replays").is_dir() else 0
    two = [Person(base, w, t, wall=True) for w, t in (("x", TRACKS[0]), ("y", TRACKS[1]))]
    for p in two:
        await p.orders()
    tasks, backups = [asyncio.create_task(p.drives(lambda p=p: p.saved >= laps)) for p in two], []
    while not all(t.done() for t in tasks):
        backups.append(await asyncio.to_thread(backup))
        await asyncio.sleep(1)
    for t in tasks:
        t.result()
    await asyncio.sleep(1)
    after = complete(home / "records.sqlite", {f.name for f in (home / "replays").iterdir()})
    each = [p.saved for p in two]
    assert after - before == sum(each), (before, after, each)
    return dict(each=each, in_the_database=after - before, backups=len(backups), backup_grew=[min(backups), max(backups)], pauses=sum(e in ("suspended", "held", "died") for p in two for _, e, _ in p.events))


# ---------------------------------------------------------------- is that good enough?
def verdict(out: dict) -> list[tuple[str, float, float]]:
    """(what, the worst that was measured, what is allowed)"""
    t, z = out["ticks"], []
    most = lambda name, values: z.append((name, max(values), LIMITS[name]))  # noqa: E731
    if "people" in out:
        most("tick_late_p99_ms", [x["late_ms"]["p99"] for x in t])
        most("tick_late_max_ms", [x["late_ms"]["max"] for x in t])
        most("late_states_percent", [p["late_states_percent"] for p in out["people"]])
        most("pauses", [len(p["pauses"]) for p in out["people"]])
        most("memory_mb", [out["memory_mb"]])
    else:
        most("gap_ms", out["beside"].values())
        most("refused_after_s", [out["refused_after_s"]])
        most("freed_after_s", [out["freed_after_s"]])
        most("pauses", [len(out["other"]["pauses"]) + out["laps"]["pauses"]])
    most("first_ten_ticks_late_ms", [x["first_ten_late_ms"] for x in t])
    return z


def main():
    q = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    q.add_argument("--races", type=int, default=2)
    q.add_argument("--minutes", type=float, default=10)
    q.add_argument("--period", type=float, default=60, help="[s] without ghosts being made, then as long with it")
    q.add_argument("--ghosts", choices=("on", "off"), default="on", help="off: the same races without any ghost being made, to compare")
    q.add_argument("--checks", action="store_true")
    q.add_argument("--laps", type=int, default=20, help="that each of the two saves in the checks")
    q.add_argument("--look", action="store_true", help="also write down when the service stood still. That takes a little time itself")
    q.add_argument("--port", type=int, default=0)
    q.add_argument("--proxy", type=int)
    q.add_argument("--home", type=pathlib.Path, help="the disk for the laps of this measurement. They are deleted afterwards")
    q.add_argument("--out", type=pathlib.Path)
    a = q.parse_args()
    a.server_cpus = ""
    tmp, home = pathlib.Path(tempfile.mkdtemp(prefix="sessions-")), pathlib.Path(tempfile.mkdtemp(prefix="laps-", dir=a.home))  # new, so every course and ghost has to be made
    os.environ["CAR_GAME_SESSIONS"] = str(max(2, a.races))
    try:
        with served(home, a, tmp / "ticks.json", tmp if a.look else None, port=a.port) as near:
            while not all(ask(near, "/v1/measure/processes")["up"]):
                time.sleep(0.1)
            base = near if not a.proxy else "https://localhost" + (f":{a.proxy}" if a.proxy != 443 else "")
            out = checks(base, near, home, a.laps) if a.checks else race(base, near, a)
        out["ticks"] = ticks(tmp)
        if "began" in out:
            out["ticks_beside_ghosts"] = beside_ghosts(tmp, out["began"], out.pop("ended"), out["made"])
            out["moments"] = moments(out, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
    out["verdict"] = [dict(what=w, worst=round(float(v), 3), allowed=m, good=bool(v <= m)) for w, v, m in verdict(out)]
    if a.out:
        a.out.write_text(json.dumps(out, indent=1))
    else:
        print(json.dumps(out, indent=1))
    for v in out["verdict"]:
        print(f"{'ok  ' if v['good'] else 'BAD '} {v['what']:26} {v['worst']:>9} of at most {v['allowed']}")
    sys.exit(not all(v["good"] for v in out["verdict"]))


if __name__ == "__main__":
    main()
