"""Checks every track in both directions: start, checkpoints, walls, surfaces, and one clean lap of the Phase I controller.

    python -m tools.check_tracks                    # all that are installed, about a minute
    python -m tools.check_tracks --tracks Spa --picture spa.png
"""

from __future__ import annotations

import argparse
import math
import multiprocessing
import os

import numpy as np
import shapely
from PIL import Image, ImageDraw

from backend.adapters.pilot import lines
from backend.race.course import Course, load
from backend.race.event import Event
from backend.race.timing import LapTimer
from backend.simulation.surfaces import ASPHALT, CURB, GRAVEL


def walk(c: Course, aside: float, backwards: bool = False) -> LapTimer:
    """A point that follows the road at 8 m/s, ``aside`` from its middle, for a little more than a lap."""
    k = c.center.kappa
    off = np.clip(aside, -0.7 / np.maximum(-k, 1e-6), 0.7 / np.maximum(k, 1e-6))  # not beyond the point around which the road turns
    xy = c.points + off[:, None] * c.normal
    n = len(xy)
    i0 = int(c.center.idx(c.s0 - 0.5))
    at = (i0 + (-1 if backwards else 1) * np.arange(n + 20)) % n
    timer = LapTimer(c)
    timer.reset(*c.points[int(c.center.idx(c.s0))])
    for t, (a, b) in enumerate(zip(at[:-1], at[1:])):
        timer.step(*xy[a], *xy[b], t * 0.0125, 0.0125, True)
        if timer.next == len(c.gates):
            break
    return timer


def problems(c: Course) -> list[str]:
    out = []
    say = lambda bad, text: out.append(text) if bad else None
    g, w = c.geometry, c.half_width
    # start and countdown
    x, y, _, v, yaw, *_ = lines.start_state(c.track, c.direction, 1.0).state
    i = int(c.center.idx(c.s0))
    say(sum(m in (ASPHALT, CURB) for m in c.under(x, y, math.cos(yaw), math.sin(yaw))) < 4, "the start is not on the road")
    say(math.cos(yaw - c.center.psi[i]) < 0.9, "the car at the start does not look along the road")
    say(not 2.0 < v < 8.5, f"start speed {v:.1f} m/s")
    way = lines.run_up(c.track, c.direction, 3.0, 0.05, v)
    say(np.linalg.norm(c.points[c.tree.query(way[:, :2])[1]] - way[:, :2], axis=1).max() > w, "the run-up leaves the road")
    # checkpoints
    s = [q.s for q in c.gates]
    say(any(b - a < 1.0 for a, b in zip(s, s[1:])), "two checkpoints are closer than 1 m")
    say(max(b - a for a, b in zip(s, s[1:])) > 25.0, "two checkpoints are farther apart than 25 m")
    middle = shapely.linestrings(np.r_[c.points, c.points[:1]])
    for k, q in enumerate(c.gates[:-1]):
        line = shapely.linestrings([(q.x + e * q.half * q.n, q.y - e * q.half * q.c) for e in (-1, 1)])
        met = shapely.intersection(line, middle)
        n = sum(math.cos(c.center.psi[c.tree.query(p.coords[0])[1]]) * q.c + math.sin(c.center.psi[c.tree.query(p.coords[0])[1]]) * q.n > 0 for p in getattr(met, "geoms", [met]))
        say(n != 1, f"checkpoint {k} meets the road {n} times in its direction")
        say(q.half < w, f"checkpoint {k} is narrower than the road")
    for aside in (0.0, w - 0.05, 0.05 - w):
        t = walk(c, aside)
        say(t.missed or t.next < len(c.gates), f"a car {aside:+.2f} m from the middle misses checkpoint {t.next}")
    say(len(walk(c, 0.0, backwards=True).times) > 1, "driving backwards passes checkpoints")
    sector = np.diff([0.0, *(s[k] for k in c.splits)]) / c.length
    say(len(sector) != 3 or sector.min() < 0.15, f"sectors: {np.round(sector, 2).tolist()} of the lap")
    # walls: what is seen and what is hit
    cells, drawn = shapely.points(g.wall_xy_kept), shapely.union_all(c.walls)
    say(shapely.distance(cells, drawn).max() > 0.1, f"a wall is not drawn, off by {shapely.distance(cells, drawn).max():.2f} m")
    edge = shapely.points(np.concatenate([np.asarray(shapely.segmentize(z.exterior, 0.2).coords) for z in c.walls]))
    far = shapely.distance(edge, shapely.union_all(g.wall_boxes)).max()
    say(far > 0.14, f"a wall is drawn {far:.2f} m from where it is hit")
    seen = g.legal.difference(shapely.union_all([drawn, *c.verges]).buffer(0.01))  # the road that is left to see
    lost = sorted((z for z in getattr(seen, "geoms", [seen]) if z.area > 0.01), key=lambda z: z.area)[:-1]
    say(bool(lost), f"road behind a wall: {len(lost)} pieces, {sum(z.area for z in lost):.2f} m2")
    # surfaces
    for a in np.linspace(-w + 0.12, w - 0.12, 9):
        ok = np.abs(c.center.kappa * a) < 0.6
        m = np.array([c.material(*p) for p in (c.points + a * c.normal)[ok]])
        say(((m != ASPHALT) & (m != CURB)).any(), f"{(m > CURB).sum()} points of the road are grass or gravel at {a:+.2f} m")
        if abs(a) < w - 0.3:
            say((m != ASPHALT).any(), f"a curb lies in the middle of the road at {a:+.2f} m")
    tight = np.abs(c.center.kappa).max() > c.options["curb_curvature"]
    say(tight and not c.curbs, "no curbs")
    say(any(p.intersection(g.legal).area > 0.01 for p in c.gravel), "gravel on the road")
    say(c.surface.count(GRAVEL) * 0.05**2 < 0.9 * sum(p.area for p in c.gravel), "gravel is missing in the surface map")
    return out


def check(name: tuple[str, str]) -> dict:
    from backend.adapters.pilot.drivers import DriverSpec, PilotDriver
    from backend.race.ghosts import drive

    c = load(*name)
    bad = problems(c)
    d = PilotDriver(DriverSpec(), *name)
    a = drive(Event(*name), d, 2 * d.lap_time)
    if a.outcome != "finished" or not a.valid:
        bad.append(f"the Phase I controller: {a.outcome}, {a.invalid_reason}, after {a.t:.1f} s")
    return dict(name=c.name, length=c.length, gates=len(c.gates) - 1, splits=[round(c.gates[k].s) for k in c.splits], walls=len(c.walls), curbs=len(c.curbs),
                gravel=len(c.gravel), lap=a.lap_time, problems=bad)


def picture(track: str, size: int = 420) -> Image.Image:
    c, k = load(track, "forward"), 3
    lo, hi = c.points.min(0) - 4, c.points.max(0) + 4
    z = size * k / max(hi - lo)
    img = Image.new("RGB", (size * k, size * k), "#4f7f3f")
    d = ImageDraw.Draw(img)
    at = lambda p: [(float(a), float(size * k - b)) for a, b in (np.asarray(p)[:, :2] - lo) * z]
    for shapes, colour in ((c.gravel, "#d8c08a"), (getattr(c.geometry.legal, "geoms", [c.geometry.legal]), "#45474c")):
        for s in shapes:
            d.polygon(at(s.exterior.coords), fill=colour)
            for h in s.interiors:
                d.polygon(at(h.coords), fill="#4f7f3f")
    for g in c.gravel:
        d.polygon(at(g.exterior.coords), fill="#d8c08a")
    for shapes, colour in ((c.curbs, "#e03c2c"), (c.walls, "#ffffff")):
        for s in shapes:
            for p in getattr(s, "geoms", [s]):
                d.polygon(at(p.exterior.coords), fill=colour)
    for j, g in enumerate(c.gates[:-1]):
        d.line(at([(g.x + g.half * g.n, g.y - g.half * g.c), (g.x - g.half * g.n, g.y + g.half * g.c)]), fill="#ffe14a" if j and j not in c.splits else "#38d6ff", width=k * (1 if j and j not in c.splits else 3))
    d.text((20, 20), track, fill="white", font_size=26 * k)
    return img.resize((size, size), Image.LANCZOS)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tracks", nargs="+", default=[t for t in lines.tracks() if lines.installed(t)])
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) // 2))
    p.add_argument("--picture")
    a = p.parse_args()
    bad = 0
    with multiprocessing.get_context("spawn").Pool(a.jobs) as pool:
        for r in pool.imap(check, [(t, d) for t in a.tracks for d in lines.DIRECTIONS]):
            bad += bool(r["problems"])
            lap = f"{r['lap']:.2f} s" if r["lap"] else "no lap"
            print(f"{r['name']:22} {r['length']:5.0f} m  {r['gates']:3} checkpoints  sectors end at {r['splits']}  {r['walls']:3} walls {r['curbs']:3} curbs {r['gravel']:2} gravel  {lap}  "
                  f"{'; '.join(r['problems']) or 'ok'}", flush=True)
        if a.picture:
            tiles = pool.map(picture, a.tracks)
            n = min(6, len(tiles))
            sheet = Image.new("RGB", (420 * n, 420 * -(-len(tiles) // n)))
            for k, t in enumerate(tiles):
                sheet.paste(t, (420 * (k % n), 420 * (k // n)))
            sheet.save(a.picture)
    print(f"{2 * len(a.tracks)} layouts, {bad} with problems")
    raise SystemExit(bad > 0)


if __name__ == "__main__":
    main()
