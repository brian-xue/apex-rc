"""What a key press does to the wheels and to the car, for every keyboard preset. Nobody has to press anything.

    uv run python -m tools.measure_keys                      # the tables of docs/keyboard.md, in seconds
    uv run python -m tools.measure_keys --plots docs/images  # and the pictures
    uv run python -m tools.measure_keys --austin 10          # made-up players on Austin, 10 laps of each kind, about a minute

The car is the real one, on an endless even road, held at its speed by the throttle. With --austin it is on the track.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from backend.simulation.controls import Controls, Intent, strongest
from backend.simulation.keyboard import PRESETS, Keyboard
from backend.simulation.vehicle import DT, STEER_MAX, Vehicle

SPEEDS = (2.0, 5.0, 8.0, 12.0)
TAPS = (3, 5, 10, 20)  # [ticks]
CONSTANT = {f"{k}, even": Keyboard("custom", z.steering, z.release, z.throttle) for k, z in PRESETS.items() if z.progressive}  # the same without the progressive curve


def drive(keys, keyboard: Keyboard, speed: float, handling="simcade", start=0.0, seconds=None) -> np.ndarray:
    """``keys``: -1, 0 or 1 for every tick. -> per tick: command [rad], wheel [rad], yaw, lateral place, speed, yaw rate"""
    car = Vehicle()
    p = car.params(1.0)
    car.reset((0.0, 0.0, start, speed, 0.0, 0.0, 0.0))
    c = Controls(handling, p["a_max"], 1.0, p["lf"] + p["lr"], keyboard=keyboard)
    c.reset(start)
    out = []
    for k in list(keys) + [0] * (round((seconds or 0) / DT) - len(keys)):
        v, r, slip = (float(car.state[i]) for i in (3, 5, 6))
        steer, _, _ = c(Intent(float(k), keys="stb"), v, slip, r)
        car.step(steer, min(max(4.0 * (speed - v), -3.0), 5.0))
        x = car.state
        out.append((steer, x[2], math.remainder(x[4], 2 * math.pi), x[1], x[3], x[5]))
    return np.array(out)


SCRIPT = [(1, 0, 0)] * 3 + [(0, 1, 0)] * 12 + [(1, 1, 0)] * 45 + [(-1, 1, 0)] * 40 + [(0, 0, 1)] * 25 + [(-1, 0, 1)] * 8 + [(1, 0, 0)] * 12 + [(0, 0, 0)] * 20  # steering, throttle, brake
FIXTURE = Path(__file__).parents[1] / "web/src/keyboard.fixture.json"


def fixture() -> list[dict]:
    """The same keys for every kind of setting, and what the simulation makes of them. The preview in the browser has to come out the same."""
    from backend.adapters.pilot.plant import new_servo

    out = []
    for k in [*PRESETS.values(), Keyboard("custom", 0.2, 0.5, 0.2, "progressive", True), Keyboard("custom", 0.5, 2.0, 0.9, "progressive", False), Keyboard("custom", 2.0, 0.5, 2.0, "immediate", True)]:
        for handling in ("simcade", "simulation"):
            for speed in (2.0, 5.0, 12.0):
                c, servo, wheel, under, rows = Controls(handling, 9.51, 1.0, 0.33, keyboard=k), new_servo(), 0.0, [0.0, 0.0], []
                for s, t, b in SCRIPT:
                    steer, accel, _ = c(Intent(float(s), float(t), float(b), keys="stb"), speed, 0.0)
                    under.append(servo.command(steer, wheel))
                    wheel += under.pop(0) * DT
                    rows.append([round(steer, 5), round(wheel, 5), round(c.throttle, 5), round(-accel / c.accel_max if b else 0.0, 5)])
                out.append(dict(keyboard=k.described(), handling=handling, speed=speed, rows=rows[::3]))  # every third tick says enough
    return out


CORRECTIONS = [(0, 20), (1, 5), (0, 25), (-1, 5), (0, 25), (1, 10), (0, 30), (-1, 10), (0, 30)]  # (key, ticks): two short taps, two longer ones


def austin(keyboard: Keyboard, speed=8.0) -> np.ndarray:
    """The same keys on the start straight of Austin. -> per tick: time, place across the road [m], wheel [rad]"""
    from backend.race.attempt import Attempt
    from backend.race.course import load
    from backend.race.event import Event

    a = Attempt(load("Austin"), Event("Austin", "forward", 1.0))
    a.vehicle.state[3] = speed
    x0, y0, yaw = (float(a.vehicle.state[i]) for i in (0, 1, 4))
    p = a.vehicle.params(1.0)
    c, out = Controls("simcade", p["a_max"], 1.0, p["lf"] + p["lr"], keyboard=keyboard), []
    for key in [k for k, n in CORRECTIONS for _ in range(n)]:
        v, slip, r = (float(a.vehicle.state[i]) for i in (3, 6, 5))
        a.tick(*c(Intent(float(key), float(v < speed), keys="stb"), v, slip, r))
        x, y = float(a.vehicle.state[0]) - x0, float(a.vehicle.state[1]) - y0
        out.append((a.t, y * math.cos(yaw) - x * math.sin(yaw), float(a.vehicle.state[2])))
        if a.outcome:
            break
    return np.array(out)


def _lap(job) -> tuple:
    from backend.assist.advisor import Plan
    from backend.race.event import Event

    from .players import KINDS, OwnFeet, Steerer, ride

    name, keyboard, kind, pace, seed, handling = job
    plan, log = Plan("Austin", "forward", 1.0, 1.0), []
    who = Steerer(plan.ref, seed, **KINDS[kind])
    a, _ = ride(Event("Austin", "forward", 1.0), None, handling, who, OwnFeet(plan, pace, seed), keyboard=keyboard, watch=lambda a, _: log.append((who.keys.key, a.vehicle.state[2])))
    z = np.array(log)
    return name, kind, handling, a.outcome == "finished", a.t, np.count_nonzero(np.diff(z[:, 0])) / 2 / a.t, float(np.abs(np.diff(z[:, 1])).mean() / DT)


def laps(seeds: int, keyboards: dict, handlings):
    """Drivers who are not perfect, with nothing but keys and no help, at 60 and 70 % of the plan."""
    from concurrent.futures import ProcessPoolExecutor

    jobs = [(n, k, kind, pace, s, h) for h in handlings for kind in ("quick", "normal") for n, k in keyboards.items() for pace in (0.6, 0.7) for s in range(seeds)]
    with ProcessPoolExecutor(6) as pool:
        done = list(pool.map(_lap, jobs, chunksize=2))
    print("| Handling | Player | Preset | Finished | Lap | Key presses | The wheels move |\n|" + " --- |" * 7)
    for h, kind, n in dict.fromkeys((j[5], j[2], j[0]) for j in jobs):
        r = [z for z in done if z[:3] == (n, kind, h)]
        times = [z[4] for z in r if z[3]]
        print(f"| {h} | {kind} | {n} | {len(times)} of {len(r)} | {f'{np.mean(times):.1f} s' if times else ''} | {np.mean([z[5] for z in r]):.1f} per s | {np.degrees(np.mean([z[6] for z in r])):.0f}°/s |")


COLORS = dict(zip(PRESETS, ("#257de0", "#f47230", "#00b894", "#f2a600")))


def plots(folder: Path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": "#e6e6e6", "axes.edgecolor": "#999999", "text.color": "#191919",
                         "axes.labelcolor": "#666666", "xtick.color": "#666666", "ytick.color": "#666666", "axes.titlelocation": "left", "axes.titlesize": 11, "lines.linewidth": 2})
    folder.mkdir(parents=True, exist_ok=True)

    def finish(fig, name, title):
        fig.suptitle(title, x=0.01, ha="left", fontsize=13, fontweight="bold")
        h, n = fig.axes[0].get_legend_handles_labels()
        fig.legend(h, n, loc="upper right", ncols=4, frameon=False)
        fig.tight_layout(rect=(0, 0, 1, 0.94))
        fig.savefig(folder / name, dpi=150)
        plt.close(fig)

    fig, axes = plt.subplots(2, 3, figsize=(12, 6.4), sharey="row")
    for row, handling in zip(axes, ("simcade", "simulation")):
        for ax, (title, keys) in zip(row, (("Tap of 50 ms", [0] * 5 + [1] * 5 + [0] * 30), ("Hold, then let go", [0] * 5 + [1] * 40 + [0] * 25), ("Left, then right at once", [0] * 5 + [1] * 30 + [-1] * 40))):
            for n, k in PRESETS.items():
                ax.plot(np.arange(len(keys)) * 10 - 50, np.degrees(drive(keys, k, 8.0, handling)[:, 1]), color=COLORS[n], label=n.capitalize())
            ax.set_title(f"{handling.capitalize()}: {title.lower()}")
            ax.set_xlabel("ms after the key goes down")
        row[0].set_ylabel("front wheels [°]")
    finish(fig, "keyboard-response.png", "What the front wheels do at 8 m/s")

    fig, axes = plt.subplots(1, 4, figsize=(12, 3.5), sharey=True)
    ms = np.arange(1, 41)
    for ax, v in zip(axes, SPEEDS):
        for n, k in PRESETS.items():
            ax.plot(ms * 10, np.degrees(ramp(k, v, "simcade", [1] * 40)), color=COLORS[n], label=n.capitalize())
        ax.set_title(f"{v:g} m/s")
        ax.set_xlabel("key held [ms]")
    axes[0].set_ylabel("steering [°]")
    finish(fig, "keyboard-taps.png", "How far a press steers, by its length (Simcade)")

    fig, axes = plt.subplots(2, 1, figsize=(12, 5.4), sharex=True)
    for n, k in PRESETS.items():
        z = austin(k)
        axes[0].plot(z[:, 0], z[:, 1], color=COLORS[n], label=n.capitalize())
        axes[1].plot(z[:, 0], np.degrees(z[:, 2]), color=COLORS[n])
    axes[0].set_ylabel("place across the road [m]")
    axes[1].set_ylabel("front wheels [°]")
    axes[1].set_xlabel("s")
    finish(fig, "keyboard-austin.png", "The same four taps on the start straight of Austin, 8 m/s")


def timed() -> list[dict]:
    """Keys going down and up at odd moments, some within one tick, and the steering that the simulation makes of them, tick by tick."""
    g, out = np.random.default_rng(5), []
    for k in (*PRESETS.values(), Keyboard("custom", 0.2, 2.0)):
        t, events, down = 20.0, [], set()
        for _ in range(40):
            t += float(g.choice([1.3, 3.1, 7.9, 12.7, 31.3, 53.9, 104.9])) + round(float(g.random()), 2)
            code = str(g.choice(["KeyA", "KeyD", "KeyW", "KeyS"]))
            events.append([round(t, 2), code, int(code not in down)])
            down ^= {code}
        c, held, down, rows, waiting = Controls("simcade", 9.51, 1.0, 0.33, keyboard=k), Intent(), set(), [], list(events)
        for n in range(1, round(t / 10) + 30):
            new = []
            while waiting and waiting[0][0] < n * 10:
                down ^= {waiting.pop(0)[1]}
                new.append(Intent(float("KeyA" in down) - float("KeyD" in down), float("KeyW" in down), float("KeyS" in down), keys="stb"))
            now, held = (strongest(new, held), new[-1]) if new else (held, held)
            steer, *_ = c(now, 8.0, 0.0)
            rows.append([round(steer, 5), round(c.throttle, 5), now.steer])
        out.append(dict(keyboard=k.described(), speed=8.0, events=events, rows=rows))
    return out


def when(hit: np.ndarray) -> float:
    """[ms] until the first tick of these is over"""
    return float(np.argmax(hit) + 1) * DT * 1000 if hit.any() else math.nan


def lock(keyboard, speed, handling) -> float:
    """The most a key gives at this speed [rad], without what the stability help adds or takes away."""
    if handling == "simulation" or speed <= 2.0:
        return STEER_MAX
    return min(STEER_MAX, math.atan(0.33 * 1.0489 * 9.81 / speed**2) + 0.15)


def ramp(keyboard, speed, handling, keys, start=0.0) -> np.ndarray:
    """The key response alone, for a car that keeps its speed and does not turn: commands [rad]"""
    c = Controls(handling, 9.51, 1.0, 0.33, keyboard=keyboard)
    c.reset(start)
    return np.array([c(Intent(float(k), keys="stb"), speed, 0.0)[0] for k in keys])


def measure(keyboard, speed, handling="simcade") -> dict:
    top, out = lock(keyboard, speed, handling), {}
    for n in TAPS:
        t = drive([1] * n, keyboard, speed, handling, seconds=1.0)
        out[f"tap{n * 10}"] = (np.degrees(t[:, 0].max()), np.degrees(t[:, 1].max()), np.degrees(t[-1, 2]), t[-1, 3] * 100)
    held = ramp(keyboard, speed, handling, [1] * 200)
    out["lock"] = when(held >= top - 1e-4)
    out["half"] = when(held >= top / 2)
    out["center"] = when(ramp(keyboard, speed, handling, [0] * 100, top) <= 1e-6)
    turn = ramp(keyboard, speed, handling, [-1] * 200, top)
    out["counter"], out["across"] = when(turn < 0.0), when(turn <= -top / 2)
    wheel = drive([1] * 20, keyboard, speed, handling)[:, 1]
    out["first"] = when(wheel > 1e-4)
    t = drive(([1] * 5 + [0] * 15 + [-1] * 5 + [0] * 15) * 4, keyboard, speed, handling)
    out["weave"] = np.degrees(np.abs(t[80:, 1]).max())
    left = drive(([1] * 25 + [-1] * 25) * 3, keyboard, speed, handling)
    out["swing"] = np.degrees(np.abs(left[50:, 1]).max())
    return out


def table(handling, keyboards):
    print(f"\n## {handling}\n")
    print("| v | Preset | 30 ms | 50 ms | 100 ms | 200 ms | turned by 50 ms | half lock | full lock | back | other side | half the other way | first move | weave | swing |")
    print("|" + " --- |" * 15)
    for v in SPEEDS:
        for name, k in keyboards.items():
            m = measure(k, v, handling)
            taps = [f"{m[f'tap{n * 10}'][0]:.1f} / {m[f'tap{n * 10}'][1]:.1f}°" for n in TAPS]
            print(f"| {v:g} | {name} | " + " | ".join(taps) + f" | {m['tap50'][2]:.1f}° | " + " | ".join(f"{m[k]:.0f} ms" for k in ("half", "lock", "center", "counter", "across", "first")) + f" | {m['weave']:.1f}° | {m['swing']:.1f}° |")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--handling", nargs="+", default=["simcade", "simulation"])
    p.add_argument("--even", action="store_true", help="also the progressive presets without their curve")
    p.add_argument("--plots", type=Path)
    p.add_argument("--austin", type=int, metavar="LAPS")
    p.add_argument("--fixture", action="store_true", help="only write the numbers that the tests of the page compare with")
    a = p.parse_args()
    if a.fixture:
        FIXTURE.write_text(json.dumps(dict(script=SCRIPT, every=3, cases=fixture(), timed=timed()), separators=(",", ":")) + "\n")
        return
    keyboards = {**PRESETS, **(CONSTANT if a.even else {})}
    if a.austin:
        for n, k in keyboards.items():
            z = austin(k)
            print(f"{n}: the same four taps move the car up to {np.abs(z[:, 1]).max() * 100:.0f} cm across the road, {z[-1, 1] * 100:.0f} cm at the end after {z[-1, 0]:.1f} s")
        return laps(a.austin, keyboards, a.handling)
    for h in a.handling:
        table(h, keyboards)
    if a.plots:
        plots(a.plots)


if __name__ == "__main__":
    main()
