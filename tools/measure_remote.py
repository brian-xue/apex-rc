"""How well the connection to a game carries a race, and how evenly its simulation runs. Drives for a while and measures; draws nothing.

    uv run python -m tools.measure_remote https://game.example.com --session session.txt      # what `car-game session` printed on the server
    uv run python -m tools.measure_remote http://127.0.0.1:8017                               # the same for a local game, to compare

The page draws 15 ms behind the best delivery, so a state that comes later than that is missing when its picture is drawn (``late states``). After 150 ms
without an input a local game pauses, a deployed one after 400 ms (``car-game serve --patience``). What the player sees is measured in Chrome: web/e2e/drive.mjs and web/e2e/jitter.mjs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import time

import numpy as np

from .bot import Paused, http, race

BEHIND_MS = 15  # web/src/timeline.ts


def spread(z, digits=2) -> dict:
    return dict(zip(("p50", "p95", "p99", "max"), np.round(np.percentile(z, (50, 95, 99, 100)), digits).tolist())) if len(z) else {}


async def measure(base: str, session: str | None, track: str, seconds: float) -> dict:
    trips, came, ticks, size, asked = [], [], {}, 0, 0.0

    async def hear(ws, text):
        nonlocal size, asked
        now, size = time.perf_counter(), size + len(text)
        came.append(now)
        m = json.loads(text)
        if m["type"] == "pong":
            trips.append((now - m["t"]) * 1e3)
        elif m["type"] == "state":
            ticks[m["tick"]] = now
        if now - asked > 0.2:
            asked = now
            await ws.send(json.dumps(dict(type="ping", t=now)))

    out = {}
    try:
        r = await race(base, dict(track=track, handling="simcade", opponent=dict(level="normal")), timeout=seconds, session=session, on_text=hear)
        about = (await asyncio.to_thread(http, base, f"/v1/assets/replays/{r['results'][0]['replay']}", None, session))["meta"]
        out = dict(end=about["outcome"], prepared_s=round(r["prepare_s"], 2), **{name: dict(zip(("p50", "p99", "max"), about[key])) for name, key in (("work_per_tick_ms", "tick_ms"), ("tick_later_than_planned_ms", "late_ms"))})
    except TimeoutError:
        out = dict(end="time was up")
    except Paused as e:
        out = dict(end=f"the game paused: {e}")
    k, t = np.array(sorted(ticks.items())).T
    late = (t - k * 0.01) * 1e3
    late -= [late[max(0, i - 199) : i + 1].min() for i in range(len(late))]  # as the page does it: against the best of the last 200
    took = came[-1] - came[0]
    return dict(out, seconds=round(took, 1), states=len(k), states_missing=int(k[-1] - k[0] + 1 - len(k)), round_trip_ms=spread(trips), state_later_than_best_ms=spread(late),
                late_states_percent=round(float((late > BEHIND_MS).mean() * 100), 3), longest_silence_ms=round(float(np.diff(came).max() * 1e3), 1), text_KB_per_s=round(size / took / 1e3, 1))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("url")
    p.add_argument("--session", type=pathlib.Path, help="a file with the session of a deployed game")
    p.add_argument("--track", default="Montreal")
    p.add_argument("--seconds", type=float, default=100)
    a = p.parse_args()
    print(json.dumps(asyncio.run(measure(a.url.rstrip("/"), a.session and a.session.read_text().strip(), a.track, a.seconds)), indent=1))
