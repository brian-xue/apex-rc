"""The processes behind the places: one simulation for each, one for several (only to compare), and one that prepares.

Nothing of the game is changed. What a simulation loads from the builder instead of computing it, and what is measured, is put in from outside.
"""

from __future__ import annotations

import array
import asyncio
import collections
import contextlib
import gc
import multiprocessing
import os
import pathlib
import pickle
import sys
import threading
import time
import traceback
from collections import deque
from time import perf_counter

SHELF = "prepared"  # folder with one pickle per course: road, walls, surfaces and start states, ready to load


# ---------------------------------------------------------------- the service's end
class Line:
    """Like backend.service.link.Link, for any of the processes below."""

    def __init__(self, target, args, on_message, name):
        start = os.environ.get("APEX_START", "spawn")
        ctx = multiprocessing.get_context(start)
        if start == "forkserver":
            ctx.set_forkserver_preload(["prototypes.sessions.warm"])
        self.on_message, self.loop = on_message, asyncio.get_running_loop()
        self.pipe, far = ctx.Pipe()
        self.process = ctx.Process(target=target, args=(far, *args), daemon=True, name=name)
        self.process.start()
        far.close()
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        with contextlib.suppress(RuntimeError):  # the service is closing
            try:
                while True:
                    self.loop.call_soon_threadsafe(self.on_message, self.pipe.recv())
            except (EOFError, OSError):
                self.loop.call_soon_threadsafe(self.on_message, ("died",))

    def send(self, *message):
        with contextlib.suppress(OSError):  # "died" is on its way
            self.pipe.send(message)

    def close(self):
        self.send("quit")
        self.process.join(4)
        if self.process.is_alive():
            self.process.terminate()


# ---------------------------------------------------------------- courses that somebody else has made
def shelf() -> pathlib.Path:
    from backend.paths import data_dir

    return data_dir() / SHELF


def take_from_shelf(track: str, direction: str) -> bool:
    """Puts a prepared course where the game looks for it. 20 ms instead of a second or more."""
    from backend.adapters.pilot import lines
    from backend.race import course

    f = shelf() / f"{track}-{direction}.pickle"
    if not f.is_file():
        return False
    road, made, starts = pickle.loads(f.read_bytes())
    keep(lines, "track_of", (track, direction, "L0"), road)
    keep(course, "load", (track, direction), made)
    for grip, s in starts.items():
        keep(lines, "start_state", (track, direction, grip), s)
    return True


def first_steps():
    """The first tick of a process loads much of Numba, which takes a third of a second or more. In the game, computing the course does that before the race. With a
    course from the shelf nothing does, and the race would be paused right after GO: so it is done before the process says that it is ready."""
    from backend.simulation.vehicle import Vehicle

    for speed in (0.0, 6.0):  # near a standstill, and as in ordinary driving
        car = Vehicle()
        car.reset((0.0, 0.0, 0.0, speed, 0.0, 0.0, 0.0))
        for _ in range(3):
            car.step(0.05, 1.0)


def keep(module, name, key, value):
    """The game's functions remember what they made. This gives them something to remember."""
    f = getattr(module, name)
    if not hasattr(f, "given"):
        given, make = {}, f

        def f(*a, **k):
            full = (*a, "L0") if name == "track_of" and len(a) == 2 and not k else (*a, "forward") if name == "load" and len(a) == 1 and not k else a
            return given[full] if not k and full in given else make(*a, **k)

        f.given = given
        setattr(module, name, f)
    while len(f.given) >= 8:
        del f.given[next(iter(f.given))]
    f.given[key] = value


# ---------------------------------------------------------------- measuring
class Log(deque):
    """Of every tick: when, how long or how late."""

    def __init__(self, into):
        super().__init__(maxlen=60_000)
        self.into = into

    def append(self, x):
        self.into.extend((perf_counter(), x))
        super().append(x)


def measured(race, kept: dict):
    if (slow := float(os.environ.get("APEX_BURN", 1))) > 1:  # a slower processor, played: every tick takes that many times longer
        tick = race.tick

        def slower():
            t = perf_counter()
            tick()
            until = t + slow * (perf_counter() - t)
            while perf_counter() < until:
                pass

        race.tick = slower
    if where := os.environ.get("APEX_SLOW"):
        watch(race, pathlib.Path(where))
    race.work, race.late = Log(kept.setdefault("work", array.array("d"))), Log(kept.setdefault("late", array.array("d")))
    return race


def watch(race, where: pathlib.Path, more_than_s=0.05):
    """What does a tick do that takes much too long? Looks at the stack of the racing thread every 10 ms, and writes down what it sees in slow ticks."""
    began, main, tick = [0.0], threading.get_ident(), race.tick

    def ticking():
        began[0] = perf_counter()
        tick()
        began[0] = 0.0

    def look():
        seen, of, t0 = [], 0.0, 0.0
        while True:
            time.sleep(0.01)
            t = began[0]
            if t and perf_counter() - t > more_than_s:
                of, t0 = t, perf_counter() - t
                seen.append("".join(traceback.format_stack(sys._current_frames()[main])[-7:]))
            elif seen and t != of:
                with where.open("a") as f:
                    f.write(f"==== {race.track if hasattr(race, 'track') else race.id} tick {race.k} phase {race.phase}, at least {t0 * 1e3:.0f} ms, seen {len(seen)} times\n")
                    for stack, n in collections.Counter(seen).most_common(4):
                        f.write(f"-- {n} times\n{stack}")
                seen = []

    race.tick = ticking
    threading.Thread(target=look, daemon=True).start()


def write_down(name: str, kept: dict):
    if (d := os.environ.get("APEX_PROBE")) and kept:
        import numpy as np

        np.savez(pathlib.Path(d) / f"{name}.npz", **{k: np.array(v).reshape(-1, 2) for k, v in kept.items()})


# ---------------------------------------------------------------- one place, one process
def simulation(pipe, place: int):
    """The game's own simulation process, with the two additions."""
    from backend.simulation import worker

    kept, make = {}, worker.Race

    def race(order, send):
        if os.environ.get("APEX_PREPARE") == "builder":
            take_from_shelf(order["track"], order["direction"])
        return measured(make(order, send), kept)

    worker.Race = race
    first_steps()
    try:
        worker.main(pipe)
    finally:
        write_down(f"place-{place}", kept)


# ---------------------------------------------------------------- several places, one process: only to compare
def shared(pipe, places: int):
    """All races take turns in one process. Preparing one of them holds up all the others. Messages carry the number of the place in front."""
    import warnings

    warnings.filterwarnings("ignore")
    from backend.adapters.pilot.drivers import warm_up
    from backend.simulation import worker
    from backend.simulation.catalog import catalog

    warm_up()
    pipe.send((None, "ready", catalog()))
    races, kept = {}, [{} for _ in range(places)]
    tell = [lambda m, k=k: pipe.send((k, *m)) for k in range(places)]
    try:
        while True:
            dues = [r.due for r in races.values() if r.due is not None]
            wait = max(0.0, min(dues) - perf_counter()) if dues else None
            while pipe.poll(wait):
                m, wait = pipe.recv(), 0.0
                if m[0] == "quit":
                    return
                k, kind, *rest = m
                race = races.get(k)
                if kind == "leave" and race and race.base != rest[0]:
                    continue
                if kind in ("prepare", "leave") and race:
                    race.put_away()
                    del races[k]
                if kind == "prepare":
                    try:
                        if os.environ.get("APEX_PREPARE") == "builder":
                            take_from_shelf(rest[0]["track"], rest[0]["direction"])
                        races[k] = race = measured(worker.Race(rest[0], tell[k]), kept[k])
                        gc.collect()
                        gc.freeze()
                        tell[k](("prepared", dict(race.described(), guide=race.guide())))
                    except Exception as e:  # noqa: BLE001 - as in the game
                        traceback.print_exc()
                        tell[k](("failed", rest[0]["attempt"], str(e)))
                elif race is None or kind == "leave":
                    continue
                elif kind == "input":
                    with contextlib.suppress(ValueError, TypeError):
                        race.input(rest[0])
                elif kind == "start" and race.phase == "ready":
                    race.start(worker.COUNTDOWN_S)
                elif kind == "restart":
                    tell[k](("restarted", race.restart(rest[0]), rest[0]))
                elif kind == "suspend":
                    race.suspend(rest[0])
                elif kind == "resume":
                    race.resume()
            for r in list(races.values()):
                r.turn()
    except (EOFError, BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        for k, z in enumerate(kept):
            write_down(f"place-{k}", z)


# ---------------------------------------------------------------- packing a lap
def pack_aside():
    """json and NumPy hold the interpreter while they turn a lap into text, and with it everybody's states. In another process they hold up nobody."""
    from concurrent.futures import ProcessPoolExecutor

    from backend.race import recording
    from backend.service import app

    pool, pack = ProcessPoolExecutor(1, multiprocessing.get_context("spawn"), initializer=os.nice, initargs=(5,)), recording.pack
    pool.submit(int).result()  # it is there before the first lap
    recording.pack = lambda table, meta: pool.submit(_pack, table, meta).result()
    app.export = lambda data: pool.submit(_export, data).result()  # the same for the download of a lap, which takes even longer
    assert recording.pack is not pack


def _pack(table, meta):
    from backend.race.recording import pack

    return pack(table, meta)


def _export(data):
    from backend.records.export import export

    return export(data)


# ---------------------------------------------------------------- what may take its time
def builder(pipe):
    """Makes courses and ghosts, one after the other, and only with the time that no race needs. Two places that want the same get it once."""
    if hasattr(os, "SCHED_IDLE") and os.environ.get("APEX_BUILDER", "idle") == "idle":
        os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
    else:
        os.nice(int(os.environ.get("APEX_BUILDER_NICE", 19)))
    import warnings

    warnings.filterwarnings("ignore")
    from backend.adapters.pilot import lines
    from backend.adapters.pilot.drivers import DriverSpec, warm_up
    from backend.paths import write_atomically
    from backend.race import course, ghosts, levels
    from backend.race.event import Event
    from backend.simulation.worker import record_class

    warm_up()
    with contextlib.suppress(EOFError, BrokenPipeError, KeyboardInterrupt):
        while (m := pipe.recv())[0] != "quit":
            if m[0] == "class":
                pipe.send(("class", m[1], record_class(*m[1])))
                continue
            o = m[1]
            t0, busy = perf_counter(), sum(os.times()[:2])
            try:
                e = Event(o["track"], o["direction"], o["grip"])
                c = course.load(e.track, e.direction)
                c.picture, c.digest  # noqa: B018 - they are kept with the course
                f, grips = shelf() / f"{e.track}-{e.direction}.pickle", {1.0, e.grip}
                if f.is_file():
                    grips |= set(pickle.loads(f.read_bytes())[2])
                write_atomically(f, pickle.dumps((lines.track_of(e.track, e.direction), c, {g: lines.start_state(e.track, e.direction, g) for g in grips}), 5))
                z = o["opponent"]
                if "level" in z or "driver" in z:
                    ghosts.obtain(e, levels.driver_of(e.track, e.direction, e.grip, z["level"]) if "level" in z else DriverSpec(**z["driver"]))
                pipe.send(("built", o["attempt"], None, perf_counter() - t0, sum(os.times()[:2]) - busy))
            except Exception as err:  # noqa: BLE001 - the player gets to read it
                traceback.print_exc()
                pipe.send(("built", o["attempt"], str(err) or type(err).__name__, 0.0, 0.0))
