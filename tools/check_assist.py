"""Every kind of driving help on every track: do players who can only do their part get round?

    python -m tools.check_assist                        # all tracks, both directions, dry, damp and wet, at the standard pace
    python -m tools.check_assist --tracks Austin --pace 0.5 0.6 0.7 0.8 0.9 1.0 --handling simulation

    speed      a made-up player knows the way and steers, with keys in Simcade and with a stick in Simulation, the AI has the pedals
    steering   the AI steers, a made-up player follows the advice for the pedals with two keys
    coach      a made-up player with a stick and two keys does what the hints say and knows nothing about the track
"""

from __future__ import annotations

import argparse
import multiprocessing
import time

from backend.adapters.pilot import lines
from backend.race.event import GRIPS

MODES = ("speed", "steering", "coach")


def one(job):
    track, direction, grip, mode, pace, handling, kind, seed = job
    from backend.assist.assistant import Help
    from backend.race.event import Event

    from .players import KINDS, Feet, Follower, Steerer, ride

    e, h = Event(track, direction, grip), Help(mode, pace)
    if mode == "speed":
        steer, pedals = Steerer(lines.track_of(track, direction, "L2").ref, seed, keys=handling == "simcade", **KINDS[kind]), None
    elif mode == "steering":
        steer, pedals = None, Feet()
    else:
        steer, pedals = Follower(keys=False), Feet(late=15)
    a, h = ride(e, h, handling, steer, pedals, limit_s=400.0)
    return job, a.outcome or "slow", a.valid, a.lap_time, a.timer.progress / a.course.length, h.advisor.plan.lap_time, h.failed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tracks", nargs="*")
    p.add_argument("--modes", nargs="*", default=MODES, choices=MODES)
    p.add_argument("--pace", nargs="*", type=float, default=[0.6])
    p.add_argument("--handling", nargs="*", default=["simcade"])
    p.add_argument("--grips", nargs="*", type=float, default=list(GRIPS.values()))
    p.add_argument("--player", default="normal", help="who steers beside Auto Speed: quick, normal, slow or clumsy")
    p.add_argument("--seeds", type=int, default=1)
    p.add_argument("--workers", type=int, default=6)
    o = p.parse_args()
    t0 = time.time()
    tracks = o.tracks or [t for t in lines.tracks() if lines.installed(t)]
    jobs = [(t, d, g, m, q, h, o.player, s) for t in tracks for d in lines.DIRECTIONS for g in o.grips for m in o.modes for q in o.pace for h in o.handling
            for s in range(o.seeds if m == "speed" else 1)]
    with multiprocessing.get_context("spawn").Pool(o.workers) as pool:
        done = pool.map(one, jobs, chunksize=2)
    for job, outcome, valid, _, way, _, failed in done:
        if outcome != "finished" or not valid or failed:
            print(f"{job[0]:18s} {job[1]:8s} grip {job[2]:.1f}  {job[3]:9s} pace {job[4]:.2f} {job[5]:10s} {outcome:9s} after {way:4.0%}{'' if valid else ', left the road'}{f', {failed}' if failed else ''}")
    print(f"\n{'':32s}finished   clean   time / plan")
    for m in o.modes:
        for h in o.handling:
            for q in o.pace:
                r = [z for z in done if (z[0][3], z[0][5], z[0][4]) == (m, h, q)]
                ok = [z for z in r if z[1] == "finished"]
                ratio = sorted(z[3] / z[5] for z in ok)
                print(f"{m:9s} {h:10s} pace {q:.2f}  {len(ok):4d} of {len(r):<4d} {sum(z[2] for z in ok):4d}   {f'{ratio[len(ratio) // 2]:.2f}' if ratio else '-':>5s}")
    print(f"\n{len(jobs)} laps in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
