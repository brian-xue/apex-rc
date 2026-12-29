"""Why does the picture shake? Reads recordings of web/e2e/jitter.mjs.

    uv run python -m tools.jitter a.json b.json [--together] [--max-slip 0.6]

Motion looks smooth when the simulated time in the picture moves on by exactly the time until the display shows the next one. ``time error`` is how far
each picture is from that. The rows below it say what that does on screen: by how many CSS pixels the step of the road (at the car, and 7 m ahead of it) and
of the car differs from the step before. A car that speeds up or turns gives a little of its own.

These rows leave out two kinds of pictures, and say how many: those next to a picture that was shown twice, and those with a sideslip of ``--max-slip`` [rad]
or more. Above 0.8 rad the camera turns to where the car points: the picture swings, whatever the clock does. ``--max-slip 9`` leaves none of them out.
"""

from __future__ import annotations

import argparse
import json

import numpy as np

COLS = "ts now end tick newest x y yaw v slip yaw_rate delta camx camy angle scale width height".split()
SPEEDS = ((0, 6), (6, 11), (11, 16), (16, 25))
MAX_SLIP = 0.6  # [rad]


def load(path: str) -> tuple[dict, dict, np.ndarray, np.ndarray]:
    d = json.load(open(path))
    f, shown = dict(zip(COLS, np.array(d["frames"], float).T, strict=True)), np.array(d["shown"])
    # When the display showed each picture: the first one after its frame time that is not too soon for it
    f = {k: v[5:] for k, v in f.items()}  # Chrome's trace needs a moment to begin
    at = np.searchsorted(shown, f["ts"] + 2)
    f["shown"] = np.where(at < len(shown), shown[np.minimum(at, len(shown) - 1)], np.nan)
    return d["about"], f, np.array(d["states"], float), shown


def on_screen(f: dict, x, y) -> np.ndarray:
    """Where the camera of each frame puts a place on the map [px], as the renderer does."""
    a, dx, dy = f["angle"] - np.pi / 2, x - f["camx"], y - f["camy"]
    return np.stack([f["scale"] * (dx * np.cos(a) + dy * np.sin(a)), -f["scale"] * (-dx * np.sin(a) + dy * np.cos(a))])


def steps(f: dict) -> dict[str, np.ndarray]:
    """[px] how far things move on screen from each frame to the next: the road below the car, the road 7 m ahead of it, and the car."""
    later = {k: np.r_[v[1:], v[-1]] for k, v in f.items()}
    out = {}
    for name, d in (("road", 0.0), ("ahead", 7.0)):
        x, y = f["x"] + d * np.cos(f["yaw"]), f["y"] + d * np.sin(f["yaw"])
        out[name] = (on_screen(later, x, y) - on_screen(f, x, y))[:, :-1]
    out["car"] = np.diff(on_screen(f, f["x"], f["y"]), axis=1)
    return out


def rough(step: np.ndarray) -> np.ndarray:
    return np.hypot(*np.diff(step, axis=1))


def q(a) -> str:
    a = np.abs(a[np.isfinite(a)])
    return " /".join(f"{z:5.2f}" for z in np.percentile(a, (50, 95, 99, 100))) if len(a) else "-"


def report(path: str) -> tuple[np.ndarray, dict]:
    """-> the time error of each picture [ms], and what the rows need to know of it"""
    about, f, s, shown = load(path)
    each = np.diff(f["shown"])
    error = np.diff(f["tick"]) * 10 - each
    held = f["tick"] >= f["newest"] - 1e-9
    late = s[:, 1] - s[:, 0] * 10
    best = np.array([late[max(0, i - 199) : i + 1].min() for i in range(len(late))])
    print(f"\n{path}: {about['view']} camera, up to {about['v']} m/s, assistance {about['assist']}")
    print(f"  {len(f['ts'])} frames, {len(s)} states                       50 /  95 /  99 / 100 % of the sizes")
    print(f"  display: between pictures       {q(np.diff(shown))} ms; {np.sum(np.diff(shown) > 20)} shown twice or longer")
    print(f"  browser: between frame times    {q(np.diff(f['ts']))} ms, off the display's even step by {q(np.diff(f['ts']) - each)}")
    print(f"  game: clock behind frame time   {q(f['now'] - f['ts'])} ms, picture ready after {q(f['end'] - f['ts'])}")
    print(f"  states: apart                   {q(np.diff(s[:, 1]))} ms, later than the best {q(late - best)}, lost {int(np.sum(np.diff(s[:, 0]) - 1))}")
    print(f"  estimate of the clock, change   {q(np.diff(best))} ms; frames that ran out of states: {held.sum()}")
    size = np.hypot(*steps(f)["road"])[1:]
    return error, dict({k: rough(z) for k, z in steps(f).items()}, size=size, v=f["v"][1:-1], turning=np.abs(f["yaw_rate"][1:-1]) > 0.5, slip=np.abs(f["slip"][1:-1]),
                       even=(each[1:] < 20) & (each[:-1] < 20), waits=f["tick"][2:] < 0, back=np.diff(f["tick"])[1:] < 0)


def table(error: np.ndarray, p: dict, max_slip: float):
    print(f"  TIME ERROR of the picture       {q(error)} ms, above 5 ms: {np.sum(np.abs(error) > 5)}; pictures that went back in time: {p['back'].sum()}")
    steady = p["slip"] < max_slip
    print(f"  the rows leave out {np.sum(~steady)} of {len(steady)} pictures for |sideslip| >= {max_slip:g} rad, and {np.sum(steady & ~p['even'])} next to one shown twice")
    parts = [("countdown         ", p["waits"])]
    for lo, hi in SPEEDS:
        for name, where in (("straight", ~p["turning"]), ("corner", p["turning"])):
            parts.append((f"{lo:2d}-{hi:2d} m/s {name:8s}", (p["v"] >= lo) & (p["v"] < hi) & where & ~p["waits"]))
    for name, where in parts:
        m = where & p["even"] & steady
        if m.sum() > 20:
            print(f"  {name} n{m.sum():5d} step {np.median(p['size'][m]):5.1f} px, uneven by:" + "".join(f"  {k} {q(p[k][m])}" for k in ("road", "ahead", "car")))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("paths", nargs="+", metavar="recording.json")
    a.add_argument("--max-slip", type=float, default=MAX_SLIP, help="[rad] pictures with this much sideslip or more are not in the rows by speed (%(default)s)")
    a.add_argument("--together", action="store_true", help="one table for all recordings, as in docs/jitter.md, not one for each")
    o = a.parse_args()
    found = []
    for path in o.paths:
        found.append(report(path))
        if not o.together:
            table(*found[-1], o.max_slip)
    if o.together:
        print(f"\nAll {len(found)} together:")
        table(np.concatenate([e for e, _ in found]), {k: np.concatenate([p[k] for _, p in found]) for k in found[0][1]}, o.max_slip)


if __name__ == "__main__":
    main()
