"""Several races at the same time against a server of its own, and what each of them feels of the others.

    uv run python -m prototypes.sessions.bench --races 2 --seconds 60 --also ghosts --out two.json

--races     how many people race. Each is a process with its own connection, and drives lap after lap on a track of its own
--also      what happens beside the races: nothing, ghosts (one more person keeps asking for races whose course and ghost do not exist yet), menus (somebody
            looks through 200 laps, previews and exports), saves (every second a lap of Austin ends somewhere and is saved), build (another program keeps one processor busy, like an update that is being built)
--server-cpus, --client-cpus   Linux: which processors the server and everything beside it get, and which the people. As in 0,1 and 2,3
--proxy     the port of an HTTPS proxy in front of the server, as when it is deployed

Late state: a state that comes more than 15 ms after the best of the last 200, so its picture is drawn without it (web/src/timeline.ts, tools/measure_remote.py).
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import multiprocessing
import os
import pathlib
import shutil
import signal
import ssl
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import numpy as np

TRACKS = ("Austin", "Spielberg", "Monza", "Budapest", "Sakhir", "Catalunya")  # one for each race
FRESH = ("Hockenheim", "Melbourne", "MexicoCity", "Montreal", "MoscowRaceway", "Nuerburgring", "Oschersleben", "SaoPaulo", "Sepang", "Shanghai", "Silverstone", "Sochi", "Spa", "YasMarina", "Zandvoort")
BEHIND_MS = 15
LINUX = sys.platform == "linux"


def untrusting():
    c = ssl.create_default_context()  # the proxy of a measurement has a certificate of its own
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    return c


def ask(base, path, body=None, window="bench", method=None):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", "X-Window": window}, method=method)
    with urllib.request.urlopen(r, timeout=120, context=untrusting() if base.startswith("https") else None) as f:
        d = f.read()
        if f.headers.get("Content-Encoding") == "gzip":
            d = gzip.decompress(d)
        return json.loads(d) if "json" in f.headers.get("Content-Type", "") else d


def prepared(base, order, window) -> dict:
    a = ask(base, "/v1/attempts", order, window)["attempt"]
    while (s := ask(base, f"/v1/attempts/{a}", None, window))["status"] == "preparing":
        time.sleep(0.1)
    if s["status"] != "ready":
        raise RuntimeError(s["text"])
    return s


# ---------------------------------------------------------------- one person
def person(k: int, base: str, track: str, begin: float, until: float, out, cpus):
    if LINUX and cpus:
        os.sched_setaffinity(0, cpus)
    try:
        out.put((k, asyncio.run(drives(k, base, track, begin, until))))
    except Exception as e:  # noqa: BLE001 - told in the result
        out.put((k, dict(failed=f"{type(e).__name__}: {e}")))


async def drives(k, base, track, begin, until):
    import websockets

    from tools.bot import Bot

    s = await asyncio.to_thread(prepared, base, dict(track=track, handling="simcade", opponent=dict(level="normal")), f"person-{k}")
    bot = Bot(await asyncio.to_thread(ask, base, f"/v1/assets/courses/{s['course']}"))
    await asyncio.sleep(max(0.0, begin - time.time()) + 0.0137 * k)  # the ticks of two races do not fall together by design, nor apart
    came, acks, waits, ends, paused, saves = [], [], [], [], [], []
    attempt, seq, runs, n = s["attempt"], 0, 0, 0
    more = dict(ssl=untrusting()) if base.startswith("https") else {}
    async with websockets.connect(f"{base.replace('http', 'ws')}/v1/live?attempt={attempt}", max_size=None, origin=base, **more) as ws:
        await ws.send('{"type":"start"}')
        while time.time() < until:
            try:
                text = await asyncio.wait_for(ws.recv(), 3)
            except TimeoutError:
                paused.append(("silence", time.perf_counter()))
                break
            now, m = time.perf_counter(), json.loads(text)
            if m["type"] == "state" and m["attempt"] == attempt:
                came.append((now, runs, m["tick"]))
                while waits and waits[0][0] <= m["ack"]:
                    acks.append((now, now - waits.pop(0)[1]))
                if m["phase"] in ("countdown", "driving"):
                    seq += 1
                    i = bot(m)
                    if m["phase"] == "driving":
                        waits.append((seq, time.perf_counter()))
                    await ws.send(json.dumps(dict(v=1, type="input", attempt=attempt, seq=seq, **i)))
            elif m["type"] == "restarted":
                attempt, runs, waits, seq = m["attempt"], runs + 1, [], 0
            elif m.get("event") in ("suspended", "held"):
                paused.append((m["reason"], now))
                n += 1
                await ws.send(json.dumps(dict(type="restart", key=f"p{n}")))
            elif m.get("event") == "end":
                ends.append((m["outcome"], m["time"]))
            elif m["type"] == "saved":
                saves.append((now, m["saved"]))
                n += 1
                await ws.send(json.dumps(dict(type="restart", key=f"r{n}")))
            elif m.get("event") == "died":
                paused.append(("died", now))
                break
    return dict(track=track, came=came, acks=acks, ends=ends, paused=paused, saves=saves)


# ---------------------------------------------------------------- what else goes on
def asks_for_ghosts(base, until, told):
    """One more person, who always wants something new: every second time another track, else another driver on the same one."""
    k = 0
    while time.time() < until:
        t0 = time.perf_counter()
        order = dict(track=FRESH[(k // 2) % len(FRESH)], direction=("forward", "reverse")[k // 2 // len(FRESH) % 2], opponent=dict(driver=dict(controller="slip-rl", seed=1, v_cap=8.0 + 0.013 * k)))
        try:
            s = prepared(base, order, "somebody-else")
            told.append((time.perf_counter() - t0, s["ghost_meta"]["ticks"]))
        except (RuntimeError, OSError) as e:
            told.append((time.perf_counter() - t0, str(e)))
        k += 1
        time.sleep(1.0)


def looks_around(base, until, told):
    k = 0
    while time.time() < until:
        t0 = time.perf_counter()
        r = ask(base, "/v1/results")["results"]
        ask(base, "/v1/results?bests=true")
        ask(base, f"/v1/tracks/{FRESH[k % len(FRESH)]}/preview")
        if laps := [z["replay"] for z in r if z["replay"]]:
            ask(base, f"/v1/results/{laps[k % len(laps)]}/telemetry")
        told.append((time.perf_counter() - t0, len(r)))
        k += 1
        time.sleep(0.7)


def saves(base, until, told):
    while time.time() < until:
        t0 = time.perf_counter()
        ask(base, "/v1/bench/save", {})
        told.append((time.perf_counter() - t0, 1))
        time.sleep(1.0)


def many_laps(home: pathlib.Path):
    """A history to look through: the lap of a ghost, 200 times."""
    os.environ["CAR_GAME_HOME"] = str(home)
    from backend.race.recording import unpack
    from backend.records.store import Store

    table, meta = unpack(next((home / "ghosts").glob("[!.]*")).read_bytes())
    s = Store()
    for k in range(200):
        s.add(f"made-{k}", dict(mode="race", handling="simcade", record_class="made", event=dict(meta["event"], key="made"), outcome="finished", valid=True, reason=None, ranked=True, laps=[], lap_time=meta["lap_time"],
                                splits=meta["splits"], complete=True, ghost=None, ghost_meta=None), table)
    s.close()


# ---------------------------------------------------------------- the computer
def family(pid: int) -> list[int]:
    out = [pid]
    for p in out:
        for f in pathlib.Path(f"/proc/{p}/task").glob("*/children"):
            out += [int(c) for c in f.read_text().split()]
    return out


def used(pids) -> dict[str, float]:
    """Processor seconds so far, by name."""
    out = {}
    for p in pids:
        try:
            z = pathlib.Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
            out[p] = (int(z[11]) + int(z[12])) / os.sysconf("SC_CLK_TCK")
        except OSError:
            pass
    return out


def memory(pids) -> dict:
    """MB: a page that n processes share counts 1/n for each (PSS), so the sum is what is really in use."""
    out = {}
    for p in pids:
        try:
            z = dict(line.split(":")[:2] for line in pathlib.Path(f"/proc/{p}/smaps_rollup").read_text().splitlines()[1:])
            out[p] = {k: int(z[k].split()[0]) / 1e3 for k in ("Rss", "Pss", "Private_Dirty")}
        except (OSError, KeyError):
            pass
    return out


def processors(which) -> np.ndarray:
    rows = [line.split() for line in pathlib.Path("/proc/stat").read_text().splitlines() if line.startswith("cpu") and line[3] != " "]
    return np.array([[float(v) for v in r[1:9]] for r in rows if int(r[0][3:]) in which]).sum(0)


# ---------------------------------------------------------------- results
def spread(z, digits=2, unit=1e3) -> dict:
    z = np.asarray(z, float) * unit
    return dict(zip(("p50", "p95", "p99", "p999", "max"), np.round(np.percentile(z, (50, 95, 99, 99.9, 100)), digits).tolist()), n=len(z)) if len(z) else {}


def felt(p: dict, t0: float, t1: float) -> dict:
    """As the page sees it."""
    c = np.array([z for z in p["came"] if t0 <= z[0] <= t1]).reshape(-1, 3)
    late, silent, lost = [], [], 0
    for r in np.unique(c[:, 1]):
        t, k = c[c[:, 1] == r][:, 0], c[c[:, 1] == r][:, 2]
        if len(t) < 50:
            continue
        d = t - k * 0.01
        late += [d[i] - d[max(0, i - 199): i + 1].min() for i in range(len(d))]
        silent += np.diff(t).tolist()
        lost += int(k[-1] - k[0] + 1 - len(k))
    late = np.array(late)
    return dict(track=p["track"], states=len(late), late_states_percent=round(float((late * 1e3 > BEHIND_MS).mean() * 100), 3) if len(late) else None, later_than_best_ms=spread(late), silence_ms=spread(silent),
                lost=lost, input_to_state_ms=spread([d for t, d in p["acks"] if t0 <= t <= t1]), ends=p["ends"], paused=[w for w, t in p["paused"] if t0 <= t <= t1], saved=len(p["saves"]))


def main():
    q = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    q.add_argument("--races", type=int, default=2)
    q.add_argument("--seconds", type=float, default=55)
    q.add_argument("--also", choices=("nothing", "ghosts", "menus", "saves", "build"), default="nothing")
    q.add_argument("--layout", choices=("own", "shared"), default="own")
    q.add_argument("--prepare", choices=("builder", "worker"), default="builder")
    q.add_argument("--start", choices=("spawn", "forkserver"), default="spawn")
    q.add_argument("--save", choices=("service", "aside"), default="service", help="where a lap is packed: in the service as today, or in a process of its own")
    q.add_argument("--burn", type=float, default=1.0, help="every tick takes so many times longer")
    q.add_argument("--server-cpus", default="")
    q.add_argument("--client-cpus", default="")
    q.add_argument("--port", type=int, default=8027)
    q.add_argument("--proxy", type=int)
    q.add_argument("--home", type=pathlib.Path, help="data folder. Without it: a new one, so every course and ghost is made anew")
    q.add_argument("--out", type=pathlib.Path)
    a = q.parse_args()
    server, clients = ({int(c) for c in z.split(",") if c} for z in (a.server_cpus, a.client_cpus))
    home = a.home or pathlib.Path(tempfile.mkdtemp(prefix="bench-"))
    probe = pathlib.Path(tempfile.mkdtemp(prefix="probe-"))
    env = dict(os.environ, CAR_GAME_HOME=str(home), APEX_PROBE=str(probe), APEX_PLACES=str(a.races + (a.also == "ghosts")), APEX_LAYOUT=a.layout, APEX_PREPARE=a.prepare, APEX_START=a.start, APEX_SAVE=a.save, APEX_BURN=str(a.burn), CAR_GAME_STALE_INPUT_MS="400")
    pin = ["taskset", "-c", a.server_cpus] if LINUX and server else []
    if LINUX and clients:
        os.sched_setaffinity(0, clients)
    t0 = time.perf_counter()
    service = subprocess.Popen([*pin, sys.executable, "-m", "prototypes.sessions.server", "--port", str(a.port)], env=env)
    near, base = f"http://127.0.0.1:{a.port}", f"https://localhost:{a.proxy}" if a.proxy else f"http://127.0.0.1:{a.port}"
    noise = None
    try:
        while True:
            try:
                r = ask(near, "/v1/ready")
                if r["ready"] and all(p["up"] for p in r["places"]):
                    break
            except OSError:
                if service.poll() is not None:
                    raise SystemExit("the server has ended") from None
            time.sleep(0.1)
        out = dict(races=a.races, also=a.also, layout=a.layout, prepare=a.prepare, start=a.start, save=a.save, burn=a.burn, proxy=bool(a.proxy), up_s=round(time.perf_counter() - t0, 1), platform=sys.platform)
        if LINUX:
            out["memory_idle_MB"] = round(sum(m["Pss"] for m in memory(family(service.pid)).values()))
        first = []  # what the first person on an empty server waits for: a course and a ghost, with nothing else going on
        for k in range(a.races):
            t = time.perf_counter()
            prepared(near, dict(track=TRACKS[k], handling="simcade", opponent=dict(level="normal")), f"person-{k}")
            first.append(round(time.perf_counter() - t, 2))
        out["prepare_alone_s"] = first
        if a.also == "menus":
            many_laps(home)
        begin = time.time() + 3.0
        until = begin + a.seconds + 5
        ctx = multiprocessing.get_context("spawn")
        said = ctx.Queue()
        people = [ctx.Process(target=person, args=(k, base, TRACKS[k], begin, until, said, clients)) for k in range(a.races)]
        for p in people:
            p.start()
        time.sleep(max(0.0, begin + 4 - time.time()))  # the countdown is over
        w0, cpu0, idle0 = time.perf_counter(), used(family(service.pid)) if LINUX else {}, processors(server) if LINUX and server else None
        told = []
        if a.also == "build":
            noise = subprocess.Popen([*pin, sys.executable, "-c", "while True: sum(i * i for i in range(10000))"])
        elif a.also != "nothing":
            import threading

            threading.Thread(target=dict(ghosts=asks_for_ghosts, menus=looks_around, saves=saves)[a.also], args=(near, until - 2, told), daemon=True).start()
        time.sleep(max(0.0, until - 1 - time.time()))
        w1 = time.perf_counter()
        if LINUX:
            pids = family(service.pid)
            cpu1, mem = used(pids), memory(pids)
            names = {p: pathlib.Path(f"/proc/{p}/cmdline").read_text().replace("\0", " ")[-60:] for p in pids}
            out["cpu_percent_of_one"] = {f"{names[p]} {p}": round((cpu1[p] - cpu0.get(p, 0)) / (w1 - w0) * 100, 1) for p in cpu1}
            out["cpu_percent_of_one_sum"] = round(sum(out["cpu_percent_of_one"].values()), 1)
            out["memory_racing_MB"] = dict(sum=round(sum(m["Pss"] for m in mem.values())), each=[{k: round(v) for k, v in m.items()} for m in mem.values()])
            if server:
                d = processors(server) - idle0
                out["processors"] = dict(busy_percent=round(float(100 * (1 - (d[3] + d[4]) / d.sum())), 1), stolen_percent=round(float(100 * d[7] / d.sum()), 3))
        if noise:
            noise.kill()
        heard = dict(said.get(timeout=30) for _ in people)
        for p in people:
            p.join(5)
        out["people"] = [felt(heard[k], w0, w1) if "came" in heard[k] else heard[k] for k in sorted(heard)]
        out["beside"] = dict(times_s=spread([t for t, _ in told], unit=1), n=len(told), failed=[w for _, w in told if isinstance(w, str)][:5])
    finally:
        if noise:
            noise.kill()
        service.send_signal(signal.SIGTERM)
        try:
            service.wait(15)
        except subprocess.TimeoutExpired:
            service.kill()
    ticks = []
    for k in range(a.races):
        if (f := probe / f"place-{k}.npz").is_file():
            z = np.load(f)
            w, late = (v[(v[:, 0] >= w0) & (v[:, 0] <= w1), 1] for v in (z["work"], z["late"]))
            ticks.append(dict(work_ms=spread(w, 3), late_ms=spread(late, 3), later_than_5_ms=int((late > 0.005).sum()), later_than_10_ms=int((late > 0.010).sum())))
    out["ticks"] = ticks
    if (f := probe / "service.npz").is_file():
        z = np.load(f)["late"]
        out["service_holds_up_ms"] = spread(z[(z[:, 0] >= w0) & (z[:, 0] <= w1), 1])
    people = [p for p in out["people"] if "states" in p]
    out["worst"] = dict(
        late_states_percent=max((p["late_states_percent"] or 0 for p in people), default=None), silence_max_ms=max((p["silence_ms"]["max"] for p in people if p["silence_ms"]), default=None),
        later_p99_ms=max((p["later_than_best_ms"]["p99"] for p in people if p["later_than_best_ms"]), default=None), input_to_state_p99_ms=max((p["input_to_state_ms"]["p99"] for p in people if p["input_to_state_ms"]), default=None),
        tick_late_p99_ms=max((t["late_ms"]["p99"] for t in ticks if t["late_ms"]), default=None), tick_late_max_ms=max((t["late_ms"]["max"] for t in ticks if t["late_ms"]), default=None),
        tick_work_p50_ms=statistics.median(t["work_ms"]["p50"] for t in ticks if t["work_ms"]) if any(t["work_ms"] for t in ticks) else None, tick_work_p99_ms=max((t["work_ms"]["p99"] for t in ticks if t["work_ms"]), default=None),
        service_max_ms=out.get("service_holds_up_ms", {}).get("max"), never_drove=len(out["people"]) - sum(bool(p.get("states")) for p in out["people"]), paused=sum(len(p["paused"]) for p in people), lost=sum(p["lost"] for p in people))
    text = json.dumps(out, indent=1)
    if a.out:
        a.out.write_text(text)
    print(text if not a.out else json.dumps(dict({k: out[k] for k in ("races", "also", "layout", "prepare", "start")}, **out["worst"])))
    if not a.home:
        shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(probe, ignore_errors=True)


if __name__ == "__main__":
    main()
