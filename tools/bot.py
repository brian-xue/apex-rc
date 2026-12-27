"""A stand-in for a player: drives over the same WebSocket as the browser, with stick and pedals, by looking at the road ahead.

    python -m tools.bot --laps 1                   # start the game first: car-game play --no-browser
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import time
import urllib.request

import numpy as np
import websockets


def http(base, path, body=None):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=120) as f:
        d = f.read()
        if f.headers.get("Content-Encoding") == "gzip":
            import gzip

            d = gzip.decompress(d)
        return json.loads(d)


class Bot:
    """Aims at a point on the middle of the road, brakes for the curvature ahead."""

    def __init__(self, course: dict, a_lat=4.0, v_max=8.0):
        self.p = np.array(course["center"]).reshape(-1, 2)
        self.ds, n = course["ds"], len(self.p)
        t = np.unwrap(np.arctan2(*np.diff(np.r_[self.p, self.p[:1]], axis=0).T[::-1]))
        k = np.abs(np.convolve(np.r_[t[-6:], t, t[:6]], [1] + [0] * 9 + [-1], "same")[6:-6][:n]) / (10 * self.ds)
        k[[0, 1, 2, 3, 4, 5, -1, -2, -3, -4, -5, -6]] = 0
        v = np.minimum(v_max, np.sqrt(a_lat / np.maximum(k, 1e-3)))
        for _ in range(2):
            for i in range(n - 1, -1, -1):
                v[i] = min(v[i], math.sqrt(v[(i + 1) % n] ** 2 + 2 * 3.5 * self.ds))
        self.v = v

    def __call__(self, s: dict) -> dict:
        i = int(np.argmin(np.hypot(*(self.p - (s["x"], s["y"])).T)))
        ahead = 0.5 + 0.22 * s["v_mps"]
        q = self.p[(i + round(ahead / self.ds)) % len(self.p)]
        a = math.remainder(math.atan2(q[1] - s["y"], q[0] - s["x"]) - s["yaw"], 2 * math.pi)
        steer = math.atan(2 * 0.33 * math.sin(a) / ahead) / 0.4189
        e = self.v[(i + 1) % len(self.v)] - s["v_mps"]
        return dict(steer=max(-1, min(1, steer)), throttle=max(0.0, min(1.0, 0.4 * e)), brake=max(0.0, min(1.0, -0.4 * e - 0.05)), gear="F")


async def race(base: str, order: dict, laps: int = 1, drive=None, on_state=None, timeout=200.0) -> dict:
    """Prepares, starts, drives. -> {prepared, results, events, states, prepare_s, gaps}"""
    t0 = time.perf_counter()
    a = await asyncio.to_thread(http, base, "/v1/attempts", order)
    while (s := await asyncio.to_thread(http, base, f"/v1/attempts/{a['attempt']}"))["status"] == "preparing":
        await asyncio.sleep(0.05)
    if s["status"] != "ready":
        raise RuntimeError(s["text"])
    out = dict(prepared=s, prepare_s=time.perf_counter() - t0, results=[], events=[], states=0, arrivals=[])
    course = await asyncio.to_thread(http, base, f"/v1/assets/courses/{s['course']}")
    drive = drive or Bot(course)
    attempt, seq = s["attempt"], 0
    async with websockets.connect(base.replace("http", "ws") + "/v1/live", max_size=None, origin=base) as ws:
        await ws.send(json.dumps(dict(type="start")))
        async with asyncio.timeout(timeout):
            async for text in ws:
                m = json.loads(text)
                if m["type"] == "state" and m["attempt"] == attempt:
                    out["states"] += 1
                    out["arrivals"].append((m["tick"], time.perf_counter()))
                    if on_state:
                        on_state(m)
                    if m["phase"] in ("countdown", "driving"):
                        seq += 1
                        await ws.send(json.dumps(dict(v=1, type="input", attempt=attempt, seq=seq, **drive(m))))
                elif m["type"] == "restarted":
                    attempt = m["attempt"]
                elif m["type"] in ("event", "saved"):
                    out["events"].append(m)
                    if m["type"] == "saved":
                        out["results"].append(m)
                        if len(out["results"]) == laps:
                            return out
                        await ws.send(json.dumps(dict(type="restart", key=f"r{len(out['results'])}")))
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:8017")
    p.add_argument("--track", default="Austin")
    p.add_argument("--laps", type=int, default=1)
    a = p.parse_args()
    r = asyncio.run(race(a.url, dict(track=a.track, opponent=dict(level="normal")), a.laps, timeout=200 * a.laps))
    for e in r["events"]:
        if e.get("event") in ("end", "invalid", "suspended") or e["type"] == "saved":
            print({k: v for k, v in e.items() if k not in ("v", "type", "ghost_splits")})
    print("prepared in", round(r["prepare_s"], 2), "s;", r["states"], "states")
