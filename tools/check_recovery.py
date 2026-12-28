"""Puts cars down beside the road, anywhere on every track, and watches how driving assistance gets them back.

    python -m tools.check_recovery      # Auto Speed and Auto Steering, 24 cars on each of 22 tracks, about half a minute

They stand up to 4 m from the middle, roll with up to 4 m/s and are turned by up to 86 degrees. The made-up player does what the display says, but never
backs up: a car that has to ends the trial, and so does one that has to be turned round first.
"""

from __future__ import annotations

import argparse
import collections
import math
import multiprocessing

import numpy as np
import shapely

from backend.adapters.pilot import lines
from tools.players import Feet, Follower

ENDS = dict(back="back on the road", blocked="stands in front of a wall, the player has to back up", lost="looks the wrong way, the player has to turn it round",
            wall="touched a wall", slow="none of this within 15 s")


def one(job):
    from backend.assist.assistant import SPEED, Assistant, Help
    from backend.race.attempt import Attempt
    from backend.race.course import load
    from backend.race.event import Event
    from backend.simulation.controls import Controls, Intent

    track, mode, cars = job
    e = Event(track)
    a, controls, g = Attempt(load(track), e), Controls("simcade", 9.51, 1.0, 0.33), np.random.default_rng(3)
    h, c, out = Assistant.at(e, Help(mode, 0.6), controls), a.course, []
    while len(out) < cars:
        i, off, turned = int(g.integers(len(c.points))), g.choice([-1, 1]) * g.uniform(1.6, 4.0), g.uniform(-1.5, 1.5)
        x, y = map(float, c.points[i] + off * c.normal[i])
        yaw, v = float(c.center.psi[i]) + turned, g.uniform(0.5, 4.0)
        a.reset()
        a.vehicle.reset((x, y, 0.0, v, yaw, 0.0, 0.0))
        a.timer.reset(x, y)
        a.under, a.tires_in = c.under(x, y, math.cos(yaw), math.sin(yaw)), int(c.geometry.check(x, y, yaw, 0.0)[2].sum())
        way = shapely.linestrings([c.points[i], (x + 0.3 * math.cos(yaw), y + 0.3 * math.sin(yaw))])
        if a.tires_in or c.geometry.wall_tree.query(way, predicate="intersects").size:
            continue  # not beside the road, or behind a wall, where no car gets to
        controls.reset(0.0)
        h.reset(a)
        steer, feet, end, stands = Follower(), Feet(), "slow", 0
        for _ in range(1500):
            a.tick(*h.drive(Intent(steer(a, h), 0.0, 0.0) if mode == SPEED else Intent(0.0, *feet(a, h)), a))
            z, v = h.advisor.advice, a.vehicle.state[3]
            stands = stands + 1 if z.state in ("blocked", "lost") and v < 0.05 else 0
            if a.outcome or stands > 100:
                end = a.outcome or z.state
                break
            if a.tires_in == 4 and abs(z.heading) < 0.4 and v > 1.0:
                end = "back"
                break
        out.append(end)
    return mode, out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modes", nargs="*", default=("speed", "steering"), choices=("speed", "steering"))
    p.add_argument("--cars", type=int, default=24)
    p.add_argument("--workers", type=int, default=6)
    o = p.parse_args()
    count = collections.defaultdict(collections.Counter)
    with multiprocessing.get_context("spawn").Pool(o.workers) as pool:
        for mode, ends in pool.imap_unordered(one, [(t, m, o.cars) for m in o.modes for t in lines.tracks()]):
            count[mode].update(ends)
    for mode in o.modes:
        for end, words in ENDS.items():
            print(f"{mode:9s} {count[mode][end]:4d} of {count[mode].total()}  {words}")


if __name__ == "__main__":
    main()
