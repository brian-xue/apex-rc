"""What a race feels of everything else the game does, one thing at a time, from a cold start and after.

    uv run python -m tools.measure_load --out before.json                    # every operation, each against a service of its own
    uv run python -m tools.measure_load --only telemetry,save --look stalls  # two of them, and what the service did whenever it stood still

One bot drives. After the countdown the operation is done for the first time in the life of this service, and then again and again. The numbers are about the states
that reach the bot: a gap is the time between two of them, 10 ms when nothing disturbs. ``start``: the first race of a fresh game on a track without course and ghost.

--server-cpus, --client-cpus   Linux: which processors the game gets, and which the bot. As in 0,1 and 2,3
"""

from __future__ import annotations

import argparse
import array
import asyncio
import collections
import contextlib
import gc
import json
import multiprocessing
import os
import pathlib
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from time import perf_counter

import numpy as np

from .bot import Bot, http
from .complete import lap

LINUX = sys.platform == "linux"
FRESH = ("Hockenheim", "Melbourne", "Montreal", "Nuerburgring", "Sepang", "Shanghai", "Silverstone", "Sochi", "Spa", "YasMarina", "Zandvoort", "Oschersleben")
LEVEL = dict(level="normal")
READY_S = 120  # until the first simulation of a fresh service has come up
AROUND_S = 0.25  # a gap belongs to an operation when it begins between its start and this long after its end


# ---------------------------------------------------------------- inside the service
def simulation(*args):
    """The game's own simulation process. Leaves behind how late every tick was, how long it took, and when Python's garbage collector ran. In plain arrays, which that does not have to look through."""
    from backend.simulation import worker

    where = pathlib.Path(os.environ["APEX_TICKS"])
    make, kept, collected, began = worker.Race, [], array.array("d"), [0.0]

    class Log(collections.deque):
        def append(self, x):
            super().append(x)
            self.into.extend((self.race.n, self.race.k, x, perf_counter()))

    def race(*a, **k):
        r = make(*a, **k)
        for name in ("late", "work"):
            z = Log(maxlen=60_000)
            z.race, z.into = r, array.array("d")
            setattr(r, name, z)
        kept.append(r)
        return r

    def collecting(phase, info):
        if phase == "start":
            began[0] = perf_counter()
        elif (took := perf_counter() - began[0]) > 0.001:
            collected.extend((began[0], took, info["generation"]))

    worker.Race = race
    gc.callbacks.append(collecting)
    try:
        worker.main(*args)
    finally:
        if kept:  # a place that nobody has used says nothing
            rows = lambda z, n: np.array(z).reshape(-1, n).tolist()  # noqa: E731
            where.with_name(f"{where.stem}-{os.getpid()}.json").write_text(json.dumps(dict(races=[dict(late=rows(r.late.into, 4), work=rows(r.work.into, 4)) for r in kept], collected=rows(collected, 3))))


def inside(port: int):
    """The service with additions: ``/v1/measure/save`` saves a lap as if one had just ended, ``/v1/measure/build`` has the builder make a course and a ghost for nobody,
    ``/v1/measure/processes`` names the processes, and with APEX_LOOK it writes down what it does when it stands still."""
    import uvicorn

    from backend.paths import data_dir
    from backend.race.recording import unpack
    from backend.service import app as service
    from backend.service import link

    getattr(link, "worker", None) or sys.modules["backend.service.game"].worker  # both versions start their simulation by this name
    sys.modules["backend.simulation.worker"].main = simulation
    app = service.create()

    laps = []

    def find():
        for f in [] if laps else (data_dir() / "ghosts").glob("[!.]*"):
            if not lap((z := unpack(f.read_bytes()))[1]):  # only one that counts may be saved as one that counts
                laps.append(z)
                break

    find()  # now, if there is one: later it is a disturbance of its own

    @app.post("/v1/measure/save")
    async def save():
        find()
        table, meta = laps[0]
        g, name = app.state.game, f"made-{time.time_ns()}"
        g = g.places[0] if hasattr(g, "places") else g
        about = dict(mode="race", handling="simcade", record_class="made", event=dict(meta["event"], key="made"), outcome="finished", valid=True, reason=None, ranked=True, laps=[], lap_time=meta["lap_time"], splits=meta["splits"],
                     complete=True, ghost=None, ghost_meta=None)
        g.heard(("result", name, about, table.copy()))
        await asyncio.gather(*getattr(app.state.game, "saving", ()))
        return dict(saved=name)

    @app.post("/v1/measure/build")
    async def build(order: dict):
        g = app.state.game
        return dict(course=str(await g.builder.ask("build", dict(order, attempt="nobody"), g.shelf)))

    @app.get("/v1/measure/processes")
    async def processes():
        g = app.state.game
        pid = lambda x: x.link and x.link.process.pid  # noqa: E731
        return dict(places=[pid(p) for p in g.places], up=[p.up for p in g.places], builder=pid(g.builder), packer=pid(g.packer))

    if where := os.environ.get("APEX_LOOK"):
        watched(app, pathlib.Path(where))
    app.router.routes.sort(key=lambda r: not getattr(r, "path", "").startswith("/v1/measure/"))  # before the files of the page
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", ws_per_message_deflate=False)


def watched(app, where: pathlib.Path, more_than_s=0.012):
    """The event loop gives a sign of life every 5 ms. While there is none, a second thread writes down every stack, as soon and as often as it gets the interpreter."""
    inner, stalls, collected, began, seen, last, over = app.router.lifespan_context, [], [], [0.0], [], [perf_counter()], threading.Event()

    def collecting(phase, info):
        if phase == "start":
            began[0] = perf_counter()
        elif (took := perf_counter() - began[0]) > 0.002:
            collected.append((began[0], took, info["generation"]))

    def look():
        me = threading.get_ident()
        while not over.wait(0.004):
            if (now := perf_counter()) - last[0] > more_than_s:
                seen.append((last[0], now, {k: " < ".join(f"{pathlib.Path(z.filename).stem}.{z.name}:{z.lineno}" for z in reversed(traceback.extract_stack(f)[-5:])) for k, f in sys._current_frames().items() if k != me}))

    async def alive():
        used = time.process_time()
        while True:
            await asyncio.sleep(0.005)
            now, cpu = perf_counter(), time.process_time()
            if now - last[0] > more_than_s:
                stalls.append((last[0], now - last[0], cpu - used))  # little processor time: the computer did not let the process run
            last[0], used = now, cpu

    @contextlib.asynccontextmanager
    async def life(a):
        async with inner(a):
            gc.callbacks.append(collecting)
            t = asyncio.create_task(alive())
            threading.Thread(target=look, daemon=True).start()
            yield
            t.cancel()
            over.set()
            (where / "stalls.json").write_text(json.dumps(dict(stalls=stalls, collected=collected, seen=seen, main=threading.main_thread().ident)))

    app.router.lifespan_context = life


# ---------------------------------------------------------------- the player
def player(base, track, out, stop, cpus):
    if LINUX and cpus:
        os.sched_setaffinity(0, cpus)
    try:
        out.put(asyncio.run(drives(base, track, out, stop)))
    except Exception as e:  # noqa: BLE001 - told in the result
        out.put(dict(failed=f"{type(e).__name__}: {e}"))


async def drives(base, track, out, stop):
    import websockets

    t0 = perf_counter()
    a = http(base, "/v1/attempts", dict(track=track, handling="simcade", opponent=LEVEL))["attempt"]
    while (s := http(base, f"/v1/attempts/{a}"))["status"] == "preparing":
        await asyncio.sleep(0.05)
    if s["status"] != "ready":
        raise RuntimeError(s["text"])
    ready_s, bot = perf_counter() - t0, Bot(http(base, f"/v1/assets/courses/{s['course']}"))
    came, paused, attempt, seq, n = [], [], s["attempt"], 0, 0
    async with websockets.connect(f"{base.replace('http', 'ws')}/v1/live?attempt={attempt}", max_size=None, origin=base) as ws:
        await ws.send('{"type":"start"}')
        while not stop.is_set():
            m = json.loads(await asyncio.wait_for(ws.recv(), 10))
            now = perf_counter()
            if m["type"] == "state" and m["attempt"] == attempt:
                came.append((now, n, m["tick"]))
                if m["phase"] in ("countdown", "driving"):
                    seq += 1
                    await ws.send(json.dumps(dict(v=1, type="input", attempt=attempt, seq=seq, **bot(m))))
                if m["tick"] == 100:
                    out.put("drives")
            elif m["type"] == "restarted":
                attempt = m["attempt"]
            elif m.get("event") in ("suspended", "held", "end", "died"):
                if m["event"] != "end":
                    paused.append((now, m["event"], m["reason"]))
                n, seq = n + 1, 0
                await ws.send(json.dumps(dict(type="restart", key=f"r{n}")))
    return dict(came=came, paused=paused, ready_s=ready_s)


# ---------------------------------------------------------------- the operations. Each gets (base, k) and is done again and again, k = 0, 1, 2 ...
def laps(base):
    return [z["replay"] for z in http(base, "/v1/results?limit=1000")["results"] if z["replay"]]


def raw(base, path):
    import urllib.request

    with urllib.request.urlopen(urllib.request.Request(base + path), timeout=60) as f:
        return len(f.read())


OPERATIONS = dict(
    nothing=lambda base, k, known: None,
    history=lambda base, k, known: raw(base, "/v1/results"),
    bests=lambda base, k, known: raw(base, "/v1/results?bests=true"),
    best=lambda base, k, known: raw(base, f"/v1/best?track={FRESH[k % len(FRESH)]}&handling=simcade"),  # on a track that nobody has loaded yet
    preview=lambda base, k, known: raw(base, f"/v1/tracks/{FRESH[k % len(FRESH)]}/preview"),
    replay=lambda base, k, known: raw(base, f"/v1/assets/replays/{known[k]}"),
    telemetry=lambda base, k, known: raw(base, f"/v1/results/{known[k]}/telemetry"),
    save=lambda base, k, known: http(base, "/v1/measure/save", {}),
    menu=lambda base, k, known: [raw(base, p) for p in ("/v1/results", "/v1/results?bests=true", f"/v1/tracks/{FRESH[k % len(FRESH)]}/preview", f"/v1/results/{known[k]}/telemetry")],
)


def many_laps(home: pathlib.Path):
    """A history to look through: the lap of a ghost, 200 times."""
    os.environ["CAR_GAME_HOME"] = str(home)
    from backend.race.recording import unpack
    from backend.records.store import Store

    table, meta = unpack(next((home / "ghosts").glob("[!.]*")).read_bytes())
    s = Store()
    for k in range(200):
        s.add(f"made-{k}", dict(mode="race", handling="simcade", record_class="made", event=dict(meta["event"], key="made"), outcome="finished", valid=True, reason=None, ranked=True, laps=[], lap_time=meta["lap_time"],
                                splits=meta["splits"], complete=True, ghost=meta["id"], ghost_meta=meta), table)
    for track in FRESH:
        s.add(f"made-{track}", dict(mode="race", handling="simcade", record_class=f"made on {track}", event=dict(meta["event"], track=track, key="made"), outcome="finished", valid=True, reason=None, ranked=True, laps=[],
                                    lap_time=meta["lap_time"], splits=meta["splits"], complete=True, ghost=None, ghost_meta=None), table)
    s.close()


# ---------------------------------------------------------------- one operation against a service of its own
@contextlib.contextmanager
def served(home, a, ticks: pathlib.Path, look: pathlib.Path | None = None, port: int = 0):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        port = s.getsockname()[1]
    env = dict(os.environ, CAR_GAME_HOME=str(home), CAR_GAME_STALE_INPUT_MS="400", APEX_TICKS=str(ticks), **(dict(APEX_LOOK=str(look)) if look else {}))
    pin = ["taskset", "-c", a.server_cpus] if LINUX and a.server_cpus else []
    p = subprocess.Popen([*pin, sys.executable, "-c", f"from tools.measure_load import inside; inside({port})"], env=env)
    base = f"http://127.0.0.1:{port}"
    try:
        end = time.monotonic() + READY_S
        while True:
            with contextlib.suppress(OSError):
                if http(base, "/v1/ready")["ready"]:
                    break
            if p.poll() is not None:
                raise SystemExit("the service has ended")
            if time.monotonic() > end:
                raise SystemExit(f"the service was not ready after {READY_S} s")
            time.sleep(0.1)
        SERVICES[base] = p.pid
        yield base
        if p.poll() is not None:
            raise SystemExit("the service has ended")
    finally:
        p.terminate()
        try:
            p.wait(20)
        except subprocess.TimeoutExpired:
            p.kill()


SERVICES: dict[str, int] = {}


def family(base: str) -> set[int]:
    """Linux: the service and all processes that it has started."""
    if not LINUX:
        return set()
    parents = {}
    for f in pathlib.Path("/proc").glob("[0-9]*/stat"):
        with contextlib.suppress(OSError):
            parents[int(f.parent.name)] = int(f.read_text().rsplit(")", 1)[1].split()[1])
    mine = {SERVICES[base]}
    while more := {c for c, p in parents.items() if p in mine} - mine:
        mine |= more
    return mine


def takes(pid: int) -> list[float]:
    """[MB], with what it shares divided among those that share it. Nothing if it has just ended. The kernel needs about 5 ms on the server to add this up."""
    with contextlib.suppress(OSError):
        return [int(next(z for z in pathlib.Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines() if z.startswith("Pss:")).split()[1]) / 1024]
    return []


def memory(base: str) -> list[float]:
    """Linux: what the service and each of its processes take. [MB]"""
    return sorted((x for pid in family(base) for x in takes(pid)), reverse=True)


def spread(z, digits=1) -> dict:
    z = np.asarray(z, float) * 1e3
    return dict(p50=round(float(np.median(z)), digits), p99=round(float(np.percentile(z, 99)), digits), max=round(float(z.max()), digits), n=len(z)) if len(z) else {}


def one(name: str, home, a, cpus) -> dict:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="load-"))
    look = None
    if a.look:
        look = a.look / name
        look.mkdir(parents=True, exist_ok=True)
    ctx = multiprocessing.get_context("spawn")
    said, stop, calls, refused = ctx.Queue(), ctx.Event(), [], []
    with served(home, a, tmp / "ticks.json", look) as base:
        known = laps(base) if name in ("replay", "telemetry", "menu") else []  # only there: elsewhere the first question about laps is part of what is measured
        p = ctx.Process(target=player, args=(base, "Austin", said, stop, cpus))
        p.start()
        while (z := said.get(timeout=240)) != "drives":
            raise RuntimeError(z)
        for k in range(a.times):
            t0 = perf_counter()  # one clock for all processes of this computer
            try:
                OPERATIONS[name](base, k, known)
            except OSError as e:  # refused, as a question about a record while somebody drives
                refused.append(str(e))
            calls.append((t0, perf_counter()))
            if len(refused) > 1:
                break
            time.sleep(a.every)
        stop.set()
        while not isinstance(z := said.get(timeout=60), dict):
            pass
        p.join(10)
        used = [round(x) for x in memory(base)]
    if "failed" in z:
        return dict(failed=z["failed"])
    out = felt(z, calls)
    out.update(refused=refused, memory_mb=used, ticks=first_ticks(tmp / "ticks.json"))
    shutil.rmtree(tmp, ignore_errors=True)
    if look and (f := look / "stalls.json").is_file():
        out["inside"] = seen(json.loads(f.read_text()), calls)
    return out


def felt(z, calls) -> dict:
    c = np.array(z["came"])
    t, run = c[:, 0], c[:, 1]
    gaps = np.where(np.diff(run) == 0, np.diff(t), 0.0)
    late = np.concatenate([(d := t[run == r] - c[run == r, 2] * 0.01) - [d[max(0, i - 199): i + 1].min() for i in range(len(d))] for r in np.unique(run)])
    of = [float(gaps[(t[:-1] >= t0 - 0.02) & (t[:-1] <= t1 + AROUND_S)].max(initial=0.0)) for t0, t1 in calls]
    took = [t1 - t0 for t0, t1 in calls]
    driving = (t >= calls[0][0]) & (t <= calls[-1][1] + AROUND_S)
    return dict(gap_ms=dict(first=round(of[0] * 1e3, 1), later=spread(of[1:])), took_ms=dict(first=round(took[0] * 1e3, 1), later=spread(took[1:])), late_states_percent=round(float((late[driving] > 0.015).mean() * 100), 3),
                longest_gap_ms=round(float(gaps.max() * 1e3), 1), paused=z["paused"], ready_s=round(z["ready_s"], 2))


def first_ticks(f: pathlib.Path) -> dict:
    """The first ten after GO of the first race in this process, and all that were driven."""
    if not (all_ := sorted(f.parent.glob(f"{f.stem}-*.json"))):
        return {}
    r = json.loads(all_[0].read_text())["races"]
    if not r or not r[0]["late"]:
        return {}
    late, work = r[0]["late"], [w for z in r for w in z["work"] if w[1] >= 0]
    name = late[0][0]
    go = [x for i, k, x, _ in late if i == name and 0 <= k < 10]
    return dict(first_ten_late_ms=[round(x * 1e3, 2) for x in go], late_ms=spread([x for z in r for _, _, x, _ in z["late"]], 2), work_ms=spread([w[2] for w in work], 2))


def seen(z, calls) -> dict:
    """Of the stalls that belong to the operation: how long, how much of it was the garbage collector, and what the threads were doing."""
    out = []
    for t, took, cpu in z["stalls"]:
        k = next((k for k, (t0, t1) in enumerate(calls) if t0 - 0.02 <= t + took and t <= t1 + AROUND_S), None)
        if k is None:
            continue
        gc_ms = sum(d for s, d, _ in z["collected"] if t - 0.001 <= s <= t + took) * 1e3
        what = collections.Counter(("loop: " if int(i) == z["main"] else "thread: ") + stack for s, _, all_ in z["seen"] if s == t for i, stack in all_.items() if not stack.startswith(("threading.wait", "thread._worker", "connection._recv", "connection.recv", "runners.run")))
        out.append(dict(call=k, ms=round(took * 1e3, 1), processor_ms=round(cpu * 1e3, 1), collector_ms=round(gc_ms, 1), stacks=[(n, w) for w, n in what.most_common(3)]))
    return dict(stalls=out, collector=[dict(ms=round(d * 1e3, 1), generation=g) for _, d, g in z["collected"]][:40])


def start(home, a, cpus) -> dict:
    """The first race of all: nothing has been prepared, and the process is new."""
    fresh = pathlib.Path(tempfile.mkdtemp(prefix="load-fresh-"))
    try:
        return one("nothing", fresh, argparse.Namespace(**dict(vars(a), times=2, look=None)), cpus)
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


def main():
    q = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    q.add_argument("--only", default=",".join(("start", *OPERATIONS)))
    q.add_argument("--times", type=int, default=12)
    q.add_argument("--every", type=float, default=0.7, help="[s] between two of them")
    q.add_argument("--rounds", type=int, default=1, help="each round is a service of its own")
    q.add_argument("--look", type=pathlib.Path, help="a folder for what the service did while it stood still")
    q.add_argument("--server-cpus", default="")
    q.add_argument("--client-cpus", default="")
    q.add_argument("--home", type=pathlib.Path)
    q.add_argument("--out", type=pathlib.Path)
    a = q.parse_args()
    cpus = {int(c) for c in a.client_cpus.split(",") if c}
    if LINUX and cpus:
        os.sched_setaffinity(0, cpus)
    home = a.home or pathlib.Path(tempfile.mkdtemp(prefix="load-home-"))
    if not (home / "records.sqlite").is_file():
        with served(home, a, home / "ticks.json") as base:
            s = http(base, "/v1/attempts", dict(track="Austin", handling="simcade", opponent=LEVEL))["attempt"]
            while http(base, f"/v1/attempts/{s}")["status"] == "preparing":
                time.sleep(0.1)
        many_laps(home)
    out = {}
    for name in a.only.split(","):
        for _ in range(a.rounds):
            r = start(home, a, cpus) if name == "start" else one(name, home, a, cpus)
            out.setdefault(name, []).append(r)
            line = r.get("failed") or f"gap: first {r['gap_ms']['first']}, later {r['gap_ms']['later'].get('p50')} / {r['gap_ms']['later'].get('max')} ms; took first {r['took_ms']['first']}, later {r['took_ms']['later'].get('p50')}; {len(r['paused'])} pauses; first ten ticks {max(r['ticks'].get('first_ten_late_ms') or [-1])} ms late; ready in {r['ready_s']} s"
            print(f"{name:10} {line}", flush=True)
    if a.out:
        a.out.write_text(json.dumps(out, indent=1))
    if not a.home:
        shutil.rmtree(home, ignore_errors=True)
    print(json.dumps({n: dict(first=statistics.median(r["gap_ms"]["first"] for r in z if "gap_ms" in r), worst=max(max(r["gap_ms"]["first"], r["gap_ms"]["later"].get("max", 0)) for r in z if "gap_ms" in r)) for n, z in out.items() if any("gap_ms" in r for r in z)}))


if __name__ == "__main__":
    main()
