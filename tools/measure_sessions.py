"""Two people race at the same time. What does each feel of the other, and of everything beside them? This decides whether a computer has room for two.

    uv run python -m tools.measure_sessions --minutes 10 --out race.json    # two races, and courses and ghosts are made during every second minute
    uv run python -m tools.measure_sessions --checks --out checks.json      # one race goes on while the other pauses, retries, closes and dies. Then both save 20 laps

The people are programs, each in a process of its own on this same computer, so they take a little of its time, too. On the server: deploy/gcp/measure.sh.

--proxy    the port of an HTTPS proxy in front of the game, as when it is deployed. Then --port says where the proxy looks for the game

A state is late when it comes more than 15 ms after the best of the last 200: then its picture is drawn without it. One that never came counts as late, too.

Limits are compared with what was measured, unrounded. Only what is printed is rounded. No wait is without an end: when something takes too long, that is said, and nothing is left running.

A result only counts when it is complete: both drove all the time for at least ten minutes, every tick was written down, ghosts were made during at least half of the time, and
nothing ended on its own (tools/complete.py). Else this says INCOMPLETE and what is missing, and ends with 2. With 1 it ends when something is over its limit.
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
import queue
import shutil
import signal
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from time import perf_counter

import numpy as np

from . import complete
from .bot import Bot
from .measure_load import FRESH, LINUX, family, served, takes

TRACKS = ("Austin", "Spielberg", "Monza", "Budapest")  # one for each race
START_S, PREPARED_S, FREED_S, BACK_S, BACKUP_S = 120, 180, 30, 60, 120  # how long to wait: for all simulations at the start, a race that is prepared, a place that gets free, a simulation that was killed, a backup
CHECKS_S, MORE_S = 13 * 60, 6 * 60  # for all of the checks, and for a race beside its minutes. deploy/gcp/measure.sh allows two minutes more, so that this can still say what was wrong
LIMITS = dict(tick_late_p99_ms=2, tick_late_max_ms=10, late_states_percent=0.1, pauses=0, first_ten_ticks_late_ms=10, gap_ms=30, refused_after_s=2, freed_after_s=10, memory_mb=2000)


def trusting():
    c = ssl.create_default_context()  # the proxy of a measurement has a certificate of its own
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    return c


def ask(base, path, body=None, window="nobody"):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", "X-Window": window})
    with urllib.request.urlopen(r, timeout=120, context=trusting() if base.startswith("https") else None) as f:
        d = f.read()
        return json.loads(gzip.decompress(d) if f.headers.get("Content-Encoding") == "gzip" else d)


async def until(what: str, seconds: float, done, pause_s: float = 0.05):
    """Waits until ``done()``, but not for ever. It may take its time, and does so in a thread of its own."""
    end = perf_counter() + seconds
    while not await asyncio.to_thread(done):
        if perf_counter() > end:
            raise TimeoutError(f"{what} took more than {seconds:g} s")
        await asyncio.sleep(pause_s)


def all_up(near: str, what: str, seconds: float):
    return until(what, seconds, lambda: all(ask(near, "/v1/measure/processes")["up"]))


@contextlib.contextmanager
def at_most(seconds: float):
    """All of it together. When the time is over, whatever is going on ends here, and again after 45 s if the end does not come to an end."""
    def over(*_):
        raise SystemExit(f"the measurement took more than {seconds:g} s")  # not an Exception: nothing on the way takes it for its own, and asyncio lets it through

    before = signal.signal(signal.SIGALRM, over)
    signal.setitimer(signal.ITIMER_REAL, seconds, 45)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


class Person:
    """One window with one race after the other. ``wall``: turns into the wall after three seconds, so that a lap ends and is saved."""

    def __init__(self, base: str, window: str, track: str, wall: bool = False):
        self.base, self.window, self.track, self.wall = base, window, track, wall
        self.came, self.answered, self.events, self.laps, self.n, self.state, self.closed, self.silent = array.array("d"), array.array("d"), [], [], 0, None, None, False

    async def orders(self):
        t = perf_counter()
        a = (await asyncio.to_thread(ask, self.base, "/v1/attempts", dict(track=self.track, handling="simcade", opponent=dict(level="normal")), self.window))["attempt"]
        while (s := await asyncio.to_thread(ask, self.base, f"/v1/attempts/{a}", None, self.window))["status"] == "preparing":
            if perf_counter() - t > PREPARED_S:
                raise TimeoutError(f"a race was not ready after {PREPARED_S} s")
            await asyncio.sleep(0.1)
        if s["status"] != "ready":
            raise RuntimeError(s["text"])
        self.attempt, self.first, self.ready_s = a, a, perf_counter() - t
        self.bot = Bot(await asyncio.to_thread(ask, self.base, f"/v1/assets/courses/{s['course']}"))
        return self

    async def drives(self, over=lambda: False):
        import websockets

        more, seq, sent = dict(ssl=trusting()) if self.base.startswith("https") else {}, 0, {}
        async with websockets.connect(f"{self.base.replace('http', 'ws')}/v1/live?attempt={self.attempt}", max_size=None, origin=self.base, **more) as self.ws:
            await self.ws.send('{"type":"start"}')
            try:
                async for text in self.ws:
                    now, m = perf_counter(), json.loads(text)
                    if m["type"] == "state" and m["attempt"] == self.attempt:
                        self.state = m
                        self.came.extend((now, self.n, m["tick"]))
                        if t := sent.pop(m["ack"], None):  # the first state that knows this input. Those before it are older
                            self.answered.extend((now, now - t))
                            sent = {k: t for k, t in sent.items() if k > m["ack"]}
                        if m["phase"] in ("countdown", "driving"):
                            seq += 1
                            want = dict(steer=1.0, throttle=0.5, brake=0, gear="F") if self.wall and m["tick"] >= 300 else self.bot(m)
                            sent[seq] = perf_counter()
                            await self.ws.send(json.dumps(dict(v=1, type="input", attempt=self.attempt, seq=seq, **want)))
                    elif m["type"] == "restarted":
                        self.attempt, seq, sent = m["attempt"], 0, {}
                    elif m["type"] == "saved" and m["attempt"].split(".")[0] == self.first:  # not one that this measurement has put there
                        self.laps.append(dict(t=now, attempt=m["attempt"], saved=bool(m["saved"]), error=m.get("error")))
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

    async def drives_on(self, over=lambda: False):
        """Drives, and does not wait for ever for a game that says nothing."""
        t, began = asyncio.create_task(self.drives(over)), perf_counter()
        while not (await asyncio.wait({t}, timeout=1))[0]:
            if perf_counter() - (self.came[-3] if self.came else began) > 10:
                self.silent = True
                t.cancel()
                break
        with contextlib.suppress(asyncio.CancelledError):
            await t
        return self

    def felt(self) -> dict:
        return dict(came=self.came, answered=self.answered, events=self.events, laps=self.laps, ready_s=self.ready_s, closed=self.closed, silent=self.silent)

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
        return (await p.drives_on(stop.is_set)).felt()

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
        end_at = perf_counter() + 300
        while True:
            with contextlib.suppress(queue.Empty):
                k, z = said.get(timeout=2)
                break
            if gone := [k for k, p in enumerate(all_) if p.exitcode]:
                raise SystemExit(f"person {gone[0]} has ended without a word")
            if perf_counter() > end_at:
                raise SystemExit("a person has said nothing for five minutes")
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
def spread(z, times=1e3) -> dict:
    """In ms, and not rounded: this is compared with the limits."""
    z = np.asarray(z, float) * times
    return dict(p50=float(np.median(z)), p99=float(np.percentile(z, 99)), max=float(z.max()), n=len(z)) if len(z) else {}


def felt(z: dict, since: float = 0.0, until: float = float("inf")) -> dict:
    c = np.array(z["came"]).reshape(-1, 3)
    c = c[max(0, np.searchsorted(c[:, 0], since) - 1):np.searchsorted(c[:, 0], until, "right") + 1]  # with the one before and the one after: a silence may begin or end outside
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
    return dict(states=len(late), late_states_percent=100 * float((late > 0.015).sum() + lost) / (len(late) + lost), gap_ms=spread(gaps), lost=lost, pauses=pauses, laps_saved=sum(p["saved"] for p in z["laps"]), ready_s=z["ready_s"],
                input_ms=spread([w for t, w in np.array(z.get("answered", [])).reshape(-1, 2) if since <= t <= until]))  # from an input to the first state that knows it


def ticks(folder: pathlib.Path) -> list[dict]:
    """Of every simulation: how late each tick began, how long it took, and the first ten after the first GO of a process."""
    out = []
    for f in sorted(folder.glob("ticks-*.json")):
        r = json.loads(f.read_text())
        late, work = ([x for z in r["races"] for x in z[k]] for k in ("late", "work"))
        if not late:
            continue  # nobody has driven with this one. Whether somebody should have, tools/complete.py knows
        ms = np.array([x for _, k, x, _ in late if k >= 0]) * 1e3
        first = [x * 1e3 for i, k, x, _ in late if i == late[0][0] and 0 <= k < 10] or [float("nan")]
        out.append(dict(late_ms=spread(ms, 1), more_than_2_ms=int((ms > 2).sum()), more_than_10_ms=int((ms > 10).sum()), work_ms=spread([x for _, k, x, _ in work if k >= 0]), first_ten_late_ms=max(first),
                        collector_ms=spread([d for _, d, _ in r["collected"]]), file=f.name))
    return out


def moments(out: dict, folder: pathlib.Path, host=lambda a, b: 0.0) -> list[dict]:
    """The worst of it: when it was, and what went on. Ticks that began more than 5 ms late, gaps of more than 20 ms between two states, and when the service stood still."""
    t0, made, z = out.pop("began"), out.pop("made"), []
    building = lambda a, b: any(s < b and e > a for s, e in made)  # noqa: E731
    for f in sorted(folder.glob("ticks-*.json")):
        r = json.loads(f.read_text())
        late, seen = [x for q in r["races"] for x in q["late"] if x[1] >= 0], 0.0
        work = {(n, k): w for q in r["races"] for n, k, w, _ in q["work"]}  # written down after a tick, so with the number of the next one: (n, k) is the tick before k
        for i, (n, k, x, t) in enumerate(late):
            if x > 0.005 and t > seen:  # the first of several: those after it catch up
                seen = t + 0.2
                around = late[i:i + 20]
                z.append(dict(what="tick", who=f.stem, at_s=t - t0, ms=max(q[2] for q in around) * 1e3, ticks=sum(q[2] > 0.005 for q in around), tick=int(k), run=int(n), work_before_ms=work.get((n, k), 0) * 1e3, host_ms=host(t - x, t),
                              collector_ms=sum(d for s, d, _ in r["collected"] if t - 0.1 < s < t) * 1e3, building=building(t - x, t)))
    for p, person_ in enumerate(out.pop("heard")):
        c = np.array(person_["came"]).reshape(-1, 3)
        for i in np.flatnonzero((np.diff(c[:, 0]) > 0.020) & (np.diff(c[:, 1]) == 0)):
            z.append(dict(what="gap", who=f"person {p}", at_s=c[i, 0] - t0, ms=(c[i + 1, 0] - c[i, 0]) * 1e3, tick=int(c[i, 2]), run=int(c[i, 1]), host_ms=host(c[i, 0], c[i + 1, 0]), building=building(c[i, 0], c[i + 1, 0])))
    if (f := folder / "stalls.json").is_file():
        for t, took, cpu in json.loads(f.read_text())["stalls"]:
            if t > t0:
                z.append(dict(what="service", who="service", at_s=t - t0, ms=took * 1e3, processor_ms=cpu * 1e3, building=building(t, t + took)))
    z = [m for m in z if m["at_s"] > 0]
    worst = [m for kind in ("tick", "gap", "service") for m in sorted((m for m in z if m["what"] == kind), key=lambda m: -m["ms"])[:40]]  # 40 of each: a gap is always longer than a late tick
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
            out.setdefault(what, {})[name] = spread(x[these])
            if name == "late_ms":
                out[what].update(more_than_2_ms=int((x[these] > 0.002).sum()), more_than_10_ms=int((x[these] > 0.010).sum()))
    seconds = sum(e - s for s, e in spans)
    out["while_made"]["seconds"], out["else"]["seconds"] = round(seconds, 1), round(ended - began - seconds, 1)
    return out


def beside_host(folder: pathlib.Path, began: float, ended: float, host) -> dict:
    """The ticks of both races, apart: those around which the host of a rented computer took the processor away for 20 ms or more, and all others. Only to explain: the verdict is about all of them."""
    z = np.array([(t, x, host(t - x, t)) for f in sorted(folder.glob("ticks-*.json")) for r in json.loads(f.read_text())["races"] for _, k, x, t in r["late"] if k >= 0 and began <= t <= ended]).reshape(-1, 3)
    of = lambda x: dict(late_ms=spread(x), more_than_10_ms=int((x > 0.010).sum()), more_than_15_ms=int((x > 0.015).sum()))  # noqa: E731
    return dict(taken=of(z[z[:, 2] >= 20, 1]), **{"else": of(z[z[:, 2] < 20, 1])}, stolen_ms=host(began, ended))


class Host(threading.Thread):
    """Writes down ten times a second how much of the processor the host of a rented computer has taken away. The kernel counts it in steps of 10 ms."""

    def __init__(self):
        super().__init__(daemon=True)
        self.at, self.taken, self.over = array.array("d"), array.array("d"), threading.Event()

    def __enter__(self):
        if LINUX:
            self.start()
        return self

    def __exit__(self, *_):
        self.over.set()

    def run(self):
        behind_the_game()
        while not self.over.is_set():
            with open("/proc/stat") as f:
                taken = int(f.readline().split()[8]) * 10.0
            self.at.append(perf_counter())
            self.taken.append(taken)
            self.over.wait(0.1)

    def __call__(self, since: float, until: float) -> float:
        """[ms] of all threads of the processor together, from 0.1 s before to the next time it was looked at."""
        if not self.at:
            return 0.0
        a, b = np.searchsorted(self.at, since - 0.1, "right") - 1, np.searchsorted(self.at, until)
        return self.taken[min(b, len(self.at) - 1)] - self.taken[max(a, 0)]


def behind_the_game():
    """This thread waits when the game or its players want the processor. Only Linux can say that of a single thread."""
    if LINUX:
        os.setpriority(os.PRIO_PROCESS, 0, 10)


def looks(near: str, seconds: float, every_s: float) -> list[list[float]]:
    """The memory of every process, again and again. One process after the other, with a pause between them: all at once took 40 ms, and two races have no room for that."""
    used, t0 = [], perf_counter()
    behind_the_game()
    while (left := t0 + seconds - perf_counter()) > 0:
        time.sleep(min(left, max(0.0, t0 + every_s * (len(used) + 1) - perf_counter())))
        used.append([])
        for pid in family(near):
            used[-1] += takes(pid)
            time.sleep(0.1)
    return used


def processors() -> np.ndarray:
    return np.array([float(v) for v in pathlib.Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]) if LINUX else np.zeros(8)


def share(d: np.ndarray) -> dict:
    return dict(busy_percent=round(float(100 * (1 - (d[3] + d[4]) / d.sum())), 1), stolen_percent=round(float(100 * d[7] / d.sum()), 3)) if d.sum() else {}


# ---------------------------------------------------------------- the long run
def race(base: str, near: str, home: pathlib.Path, a) -> dict:
    """Both drive lap after lap. In every second minute, and a little longer, the builder makes one ghost after the other that nobody has asked for before."""
    made, failed, over, every_s = [], [], threading.Event(), min(10, a.minutes * 60)

    def builds():
        k = -1
        while not over.is_set():
            if (perf_counter() - t0) % (2 * a.period) < 0.9 * a.period:
                over.wait(0.2)
                continue
            t, k = perf_counter(), k + 1
            order = dict(track=FRESH[(k // 2) % len(FRESH)], direction=("forward", "reverse")[k // 2 // len(FRESH) % 2], grip=1.0, opponent=dict(driver=dict(controller="slip-rl", seed=1, v_cap=8.0 + 0.013 * k)))
            try:
                ask(near, "/v1/measure/build", order)
                made.append((t, perf_counter()))
            except Exception as e:  # noqa: BLE001 - told in the result
                failed.append(f"{type(e).__name__}: {e}")
                over.wait(1)

    with people(base, a.races) as end:
        before, there = ask(near, "/v1/measure/processes"), set((home / "ghosts").glob("[!.]*"))
        t0, p0 = perf_counter(), processors()
        b = threading.Thread(target=builds, daemon=True)
        if a.ghosts == "on":
            b.start()
        used = looks(near, a.minutes * 60, every_s)
        t1, busy = perf_counter(), share(processors() - p0)
        heard = end()
        over.set()
        if a.ghosts == "on":
            b.join(120)
            if b.is_alive():
                failed.append("the last one took more than two minutes")
        after = ask(near, "/v1/measure/processes")
    building, laps = sum(min(e, t1) - s for s, e in made if s < t1), complete.Laps(home)
    for z in heard:
        for p in z["laps"]:
            laps.tell(p["attempt"], None, p["t"])
    problems = complete.helped(before, after, range(a.races)) + complete.measured(used, a.races + 3, t1 - t0, every_s)
    if a.ghosts == "on":
        problems += complete.ghosts(made, failed, sorted(set((home / "ghosts").glob("[!.]*")) - there), t0, t1)
    if t1 - t0 < complete.MINUTES * 60:
        problems.append(f"{t1 - t0:.0f} s are too short, {complete.MINUTES} minutes are the least")
    out = dict(seconds=round(t1 - t0, 1), laps=laps.finish(exact=False), problems=problems + laps.problems, places=before["places"][:a.races])  # a lap that ended with the race may be there without anybody having heard of it
    return dict(out, ghosts=a.ghosts, people=[felt(z) for z in heard], began=t0, ended=t1, made=made, heard=heard, ghosts_made=len(made), building_percent=round(100 * building / (t1 - t0)), ghost_s=spread([(e - s) / 1e3 for s, e in made]), memory_mb=max(map(sum, used)) or float("nan"), processors=busy)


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
                await asyncio.to_thread(lambda r=replay: urllib.request.urlopen(f"{near}/v1/results/{r}/telemetry", timeout=60).read())
                out["downloads"] = out.get("downloads", 0) + 1
        with beside("a window closes, and its place is free"):
            b.ws.transport.abort()
            t = perf_counter()
            await until("until the place of a closed window was free, it", FREED_S, lambda: order("c")[0] == 200, 0)
            out["freed_after_s"] = perf_counter() - t
        await asyncio.sleep(4)  # what c has ordered is given up
        b = await comes("b")
        before = ask(near, "/v1/measure/processes")
        with beside("a simulation is killed, and comes back"):
            t = perf_counter()
            os.kill(before["places"][1], signal.SIGKILL)
            await b.hears("died", since=t)
            out["told_after_ms"] = (perf_counter() - t) * 1e3
            await all_up(near, "until a killed simulation was back, it", BACK_S)
            out["place_back_after_s"] = perf_counter() - t
        assert ask(near, "/v1/measure/processes")["places"][0] == before["places"][0]
        with beside("the builder is killed"):
            os.kill(before["builder"], signal.SIGKILL)
            await asyncio.sleep(4)
        for t in tasks:
            if t.done():
                t.result()  # tells what has gone wrong
            t.cancel()

    out["laps"], problems = asyncio.run(both_save(base, near, home, laps))  # first, so that there are laps to look at
    before = ask(near, "/v1/measure/processes")
    with people(base, 1) as end:
        time.sleep(4)
        asyncio.run(go())
        (a,) = end()
    after = ask(near, "/v1/measure/processes")
    if out.get("downloads") != 5:
        problems.append(f"{out.get('downloads', 0)} laps were downloaded, not 5")
    problems += complete.helped(before, after, [0], ["packer"]) + ([] if after["builder"] else ["the builder did not come back"])
    out["beside"] = {what: felt(a, t0, t1)["gap_ms"]["max"] for what, t0, t1 in marks}
    return dict(out, other=felt(a), problems=problems, heard=[a], marks=marks, began=marks[0][1], ended=marks[-1][2], places=before["places"][:1])


async def both_save(base: str, near: str, home: pathlib.Path, laps: int) -> tuple[dict, list[str]]:
    """Two people crash again and again: laps that do not count, more of them than keep their recordings. Beside them, a lap that counts is saved every few seconds, and
    somebody makes one backup after the other. Then every lap must be where it belongs, in the game and in each backup. -> (numbers, problems)"""
    book, two = complete.Laps(home), [Person(base, w, t, wall=True) for w, t in (("x", TRACKS[0]), ("y", TRACKS[1]))]

    def backup():
        t = perf_counter()
        p = subprocess.run([sys.executable, "-m", "backend.service.cli", "backup"], env=dict(os.environ, CAR_GAME_HOME=str(home)), capture_output=True, check=True, timeout=BACKUP_S)
        with tarfile.open(fileobj=io.BytesIO(p.stdout)) as z, tempfile.TemporaryDirectory() as d:
            (f := pathlib.Path(d) / "records.sqlite").write_bytes(z.extractfile("records.sqlite").read())
            book.backup(f, {pathlib.PurePath(n).name.removesuffix(".json.gz"): z.extractfile(n).read() for n in z.getnames() if n.startswith("replays/")}, t)

    async def counts():
        """The lap of a ghost, saved as if somebody had driven it. The driver of this measurement leaves the track too often for a lap that counts."""
        z = await asyncio.to_thread(ask, near, "/v1/measure/save", {})
        book.tell(z["saved"], True, perf_counter())

    async def again_and_again(what, pause_s):
        while not all(t.done() for t in tasks):
            await what()
            await asyncio.sleep(pause_s)

    for p in two:
        await p.orders()
    await counts()  # the first one before anybody drives: the ghost has to be read for it
    tasks = [asyncio.create_task(p.drives_on(lambda p=p: len(p.laps) >= laps)) for p in two]
    await asyncio.gather(again_and_again(lambda: asyncio.to_thread(backup), 1), again_and_again(counts, 4))
    problems = []
    for who, p in zip("xy", (t.result() for t in tasks), strict=True):
        for z in p.laps:
            book.tell(z["attempt"], False, z["t"])
        if len(p.laps) < laps or not all(z["saved"] for z in p.laps) or p.closed or p.silent:
            problems.append(f"person {who}: {sum(z['saved'] for z in p.laps)} of {laps} laps were saved. {p.closed or ''}")
    out = book.finish()
    if out["that_do_not"] <= complete.KEEP_FAILED or out["that_count"] < 5 or out["backups"] < 10:
        problems.append(f"too little was saved to say anything: {out}")
    return dict(out, pauses=sum(e in ("suspended", "held", "died") for p in two for _, e, _ in p.events)), problems + book.problems


# ---------------------------------------------------------------- is that good enough?
def verdict(out: dict) -> list[dict]:
    """What, the worst that was measured, what is allowed, and whether that is good enough. Nothing is rounded here."""
    t, z = out["ticks"], []
    most = lambda name, values: z.append(dict(what=name, worst=(v := float(np.max(list(values)))), allowed=LIMITS[name], good=v <= LIMITS[name]))  # noqa: E731 - one that is missing (nan) is the worst, and never good enough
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


def shown(v: dict) -> str:
    """For people. What is just over a limit does not look as if it were on it."""
    worst = f"{v['worst']:.3f}"
    return f"{'ok  ' if v['good'] else 'BAD '} {v['what']:26} {worst if v['good'] or float(worst) != v['allowed'] else v['worst']:>9} of at most {v['allowed']}"


def main():
    q = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    q.add_argument("--races", type=int, default=2)
    q.add_argument("--minutes", type=float, default=10)
    q.add_argument("--period", type=float, default=60, help="[s] without ghosts being made, then as long with it")
    q.add_argument("--ghosts", choices=("on", "off"), default="on", help="off: the same races without any ghost being made, to compare")
    q.add_argument("--checks", action="store_true")
    q.add_argument("--laps", type=int, default=20, help="that each of the two saves in the checks")
    q.add_argument("--look", action="store_true", help="also write down when the service stood still. That takes a little time itself")
    q.add_argument("--at-most", type=float, help="[s] for all of it. If you do not say: 13 minutes for the checks, and 6 more than its minutes for a race")
    q.add_argument("--port", type=int, default=0)
    q.add_argument("--proxy", type=int)
    q.add_argument("--home", type=pathlib.Path, help="the disk for the laps of this measurement. They are deleted afterwards")
    q.add_argument("--out", type=pathlib.Path)
    q.add_argument("--keep", type=pathlib.Path, help="a folder for everything that was written down in a race: every tick, state, and input. To look closer")
    a = q.parse_args()
    a.server_cpus, rehearsal = "", []
    if not a.checks:
        rehearsal = [why for no, why in ((a.races < 2, "only one race"), (a.ghosts == "off", "no ghosts were made: that is only to compare")) if no]
    tmp, home = pathlib.Path(tempfile.mkdtemp(prefix="sessions-")), pathlib.Path(tempfile.mkdtemp(prefix="laps-", dir=a.home))  # new, so every course and ghost has to be made
    os.environ["CAR_GAME_SESSIONS"] = str(max(2, a.races))
    out, host = {}, Host()
    try:
        with at_most(a.at_most or (CHECKS_S if a.checks else a.minutes * 60 + MORE_S)), served(home, a, tmp / "ticks.json", tmp if a.look else None, port=a.port) as near:
            asyncio.run(all_up(near, "until all simulations had started, it", START_S))
            base = near if not a.proxy else "https://localhost" + (f":{a.proxy}" if a.proxy != 443 else "")
            with host:
                out = checks(base, near, home, a.laps) if a.checks else race(base, near, home, a)
        for k, (z, pid) in enumerate(zip(out["heard"], out.pop("places"), strict=True), 1):
            f = tmp / f"ticks-{pid}.json"
            out["problems"] += complete.took_part(f"person {k}", z, out["began"], out["ended"], json.loads(f.read_text()) if f.is_file() else None)
        out["ticks"] = ticks(tmp)
        if a.checks:
            out["beside_host_ms"] = {what: host(t0, t1) for what, t0, t1 in out.pop("marks")}
            del out["heard"], out["began"], out["ended"]
        else:
            if a.keep:  # before anything is taken out of it
                a.keep.mkdir(parents=True, exist_ok=True)
                (a.keep / "race.json").write_text(json.dumps(dict({k: out[k] for k in ("began", "ended", "made")}, heard=[{k: list(v) if isinstance(v, array.array) else v for k, v in z.items()} for z in out["heard"]], host=[list(host.at), list(host.taken)])))
                for f in tmp.glob("ticks-*.json"):
                    shutil.copy(f, a.keep)
            out["ticks_beside_host"] = beside_host(tmp, out["began"], out["ended"], host)
            out["ticks_beside_ghosts"] = beside_ghosts(tmp, out["began"], out.pop("ended"), out["made"])
            out["moments"] = moments(out, tmp, host)
        out["verdict"] = verdict(out)
    except (Exception, SystemExit) as e:  # noqa: BLE001 - whatever it was: there is no result
        traceback.print_exc()
        out = dict({k: v for k, v in out.items() if k not in ("heard", "marks", "made", "began", "ended")}, problems=[*out.get("problems", []), f"{type(e).__name__}: {e}"], verdict=[])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)
    out["problems"] += rehearsal
    out["complete"] = not out["problems"]
    if a.out:
        a.out.write_text(json.dumps(out, indent=1))
    else:
        print(json.dumps(out, indent=1))
    for v in out["verdict"]:
        print(shown(v))
    for z in out["problems"]:
        print(f"INCOMPLETE  {z}")
    sys.exit(2 if out["problems"] else not all(v["good"] for v in out["verdict"]))


if __name__ == "__main__":
    main()
