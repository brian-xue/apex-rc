"""Are the first races less smooth than the later ones, and why? Reads recordings of web/e2e/cold.mjs.

    uv run python -m tools.cold a.json b.json [--from countdown|go] [--json]

One block for each round: the time from the first picture of the countdown (or from GO) to 1, 3, 5, 10 and 30 s, and what comes after 10 s as the steady state.
A round counts for a window if at most 1.5 s of it are missing.

``error``   [ms] how far the simulated time in each picture is from an even pace, against the times at which the display showed the pictures. 0 is smooth
``jumps``   pictures with an error above 5 ms, which is what one sees as a jerk
``out``     pictures beyond the newest state. Since the page goes on for 0.1 s, the car no longer stands in them; ``place`` tells what the eye gets
``clock``   [ms] by how much the page's estimate of the simulation's clock moved. The picture skips by as much
``place``   [px] how far the car in each picture is from where the simulation had it at the moment the picture is for
``twice``   times the display showed a picture for more than 20 ms
``draw``    [ms] of script for each picture. ``block``: longest time in which the page did nothing else
``apart``   [ms] between two states as the page received them. ``late``: share that came more than 15 ms after the best delivery of the last two seconds [%]
``trip``    [ms] round trip of a ping through the same connection
``input``   [ms] from sending an input to the first picture of a tick that knew it
"""

from __future__ import annotations

import argparse
import json

import numpy as np

COLS = "round ts began now draw0 draw1 tick newest offset x y yaw v slip camx camy angle scale driving end".split()
WINDOWS = (("0-1 s", 0, 1), ("0-3 s", 0, 3), ("0-5 s", 0, 5), ("0-10 s", 0, 10), ("0-30 s", 0, 30), ("steady", 10, 1e9))
BEHIND_MS = 15  # web/src/timeline.ts


def pct(a, *q):
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    return [round(float(z), 2) for z in np.percentile(a, q)] if len(a) else [None] * len(q)


def rounds(path: str, start: str = "countdown"):
    """-> one dict for each round: its name, and for each window what is in the table above"""
    d = json.load(open(path))
    for part in d["parts"]:
        rows = [r for r in part["frames"] if len(r) == len(COLS)]
        if not rows:
            continue
        a, states = np.array(rows, float), part["states"]
        shown = np.array(part["shown"])
        for k in np.unique(a[:, 0]).astype(int):
            f = dict(zip(COLS, a[a[:, 0] == k].T, strict=True))
            mine = [s for s in states if s[0] == k]
            attempt = mine[-1][5]  # the last one: before a retry, a few states of the old attempt still come
            s = np.array([z[1:5] for z in mine if z[5] == attempt], float)  # tick, arrival, ack, size
            f = {n: v[f["now"] > s[0, 1]] for n, v in f.items()}
            zero = s[0, 1] if start == "countdown" else s[np.searchsorted(s[:, 0], 0), 1]
            pings, sent = (np.array([z[1:] for z in part[n] if z[0] == k], float).reshape(-1, 2) for n in ("pings", "sent"))
            at = np.searchsorted(shown, f["ts"] + 2)
            f["shown"] = np.where(at < len(shown), shown[np.minimum(at, len(shown) - 1)], np.nan) if len(shown) else f["ts"]
            each = np.diff(f["shown"])
            error = np.diff(f["tick"]) * 10 - each
            late = s[:, 1] - s[:, 0] * 10
            late = late - [late[max(0, i - 199) : i + 1].min() for i in range(len(late))]
            shift = np.diff(f["offset"])
            place = np.full(len(f["now"]), np.nan)
            if len(mine[0]) > 6:
                xy = np.array([z[6:8] for z in mine if z[5] == attempt], float)
                meant = (f["now"] - f["offset"] - BEHIND_MS) / 10
                known = (meant >= s[0, 0]) & (meant <= s[-1, 0])
                place[known] = (f["scale"] * np.hypot(np.interp(meant, s[:, 0], xy[:, 0]) - f["x"], np.interp(meant, s[:, 0], xy[:, 1]) - f["y"]))[known]
            seen = []
            for seq, t in sent:  # the first tick that knew this input, and the first picture that shows it
                i = np.searchsorted(s[:, 2], seq)
                j = np.searchsorted(f["tick"], s[i, 0]) if i < len(s) else len(f["tick"])
                if j < len(f["tick"]):
                    seen.append((t, f["shown"][j] - t))
            seen = np.array(seen).reshape(-1, 2)
            out = {}
            for name, lo, hi in WINDOWS:
                lo_, hi_ = zero + lo * 1e3, zero + hi * 1e3
                w = lambda t, lo=lo_, hi=hi_: (t >= lo) & (t < hi)  # noqa: E731
                p, q, m = w(f["now"]), w(f["now"][1:]), w(s[:, 1])
                if hi < 1e9 and f["now"][-1] < hi_ - 1500 or p.sum() < 20:
                    continue
                e, gaps = np.abs(error[q]), np.diff(s[:, 1])[m[1:]]
                out[name] = dict(pictures=int(p.sum()), error=pct(e, 50, 95, 99, 100), jumps=int(np.sum(e > 5)), out=int(np.sum(f["tick"][p] >= f["newest"][p] - 1e-9)), clock=round(float(np.abs(shift[q]).sum()), 1), place=pct(place[p], 50, 95, 99, 100),
                                 twice=int(np.sum(each[q] > 20)), draw=pct((f["draw1"] - f["draw0"])[p], 50, 99, 100), block=max([z[1] for z in part["long"] if lo_ <= z[0] < hi_] + pct((f["end"] - f["began"])[p], 100)),
                                 apart=pct(gaps, 50, 99, 100), late=round(float(np.mean(late[m] > BEHIND_MS) * 100), 2), trip=pct((pings[:, 1] - pings[:, 0])[w(pings[:, 0])], 50, 95, 100), input=pct(seen[w(seen[:, 0]), 1], 50, 95))
            yield dict(round=int(k), **d["rounds"][k], windows=out, gl=[(n, round(float(t - zero) / 1e3, 2), round(took, 1)) for n, t, took in part["gl"] if zero - 3000 < t < zero + 40000 and took > 1])


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("paths", nargs="+", metavar="recording.json")
    a.add_argument("--from", dest="start", choices=("countdown", "go"), default="countdown")
    a.add_argument("--json", action="store_true")
    o = a.parse_args()
    for path in o.paths:
        found = list(rounds(path, o.start))
        if o.json:
            print(json.dumps(dict(path=path, rounds=found)))
            continue
        print(f"\n{path}")
        show = lambda z: "/".join("-" if v is None else f"{v:.1f}" for v in z)  # noqa: E731
        for r in found:
            print(f" {r['round']} {r['name']} ({r['track']}){'  ended: ' + r['over'] if r['over'] else ''}" + (f"  slow graphics calls: {r['gl'][:6]}" if r["gl"] else ""))
            print(f"   {'':7s} {'n':>5s} {'error 50/95/99/max':>22s} jumps  out clock {'place 50/95/99/max':>20s} twice {'draw 50/99/max':>15s} block {'apart 50/99/max':>16s}  late {'trip 50/95/max':>16s} {'input 50/95':>11s}")
            for name, w in r["windows"].items():
                print(f"   {name:7s} {w['pictures']:5d} {show(w['error']):>22s} {w['jumps']:5d} {w['out']:4d} {w['clock']:5.1f} {show(w['place']):>20s} {w['twice']:5d} {show(w['draw']):>15s} {w['block']:5.0f} {show(w['apart']):>16s} {w['late']:5.1f} {show(w['trip']):>16s} {show(w['input']):>11s}")


if __name__ == "__main__":
    main()
