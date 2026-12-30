"""A track as the game sees it: road, walls, surfaces, timing gates and the start, for one direction of travel.

Everything a rule depends on is measured along the middle of the road, never along somebody's racing line. The road edge and the walls are
those of the research project, including the walls it takes away in corners. What the picture shows is made from the same shapes.
"""

from __future__ import annotations

import functools
import gzip
import hashlib
import json
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter1d, grey_closing
from scipy.spatial import cKDTree
from shapely.geometry import Polygon
from shapely.ops import unary_union

from ..adapters.pilot import lines
from ..paths import TRACKS, asset, write_atomically
from ..remember import remembered
from ..simulation.surfaces import ASPHALT, CURB, GRASS, GRAVEL

VERSION = "1"  # raise it when a gate, an edge or a surface could move
CELL = 0.05  # [m] of the surface map
GATE_EVERY = 12.0  # [m] between checkpoints
DEFAULTS = dict(
    curb_curvature=0.10,  # [1/m] corners tighter than this have curbs
    curb_inside=0.10, curb_outside=0.16,  # [m] a curb reaches from inside the road edge to outside it
    gravel_curvature=0.14, gravel_from=0.55, gravel_to=2.60,  # [m] from the road edge, on the outside of tight corners
    gravel_ahead=1.0, gravel_after=7.0,  # [m] along the road: a car that misses a corner lands behind it
    splits=None,  # [m] from the start, along the middle of the road
)


@dataclass(frozen=True)
class Gate:
    s: float  # [m] from the start, along the middle of the road
    x: float
    y: float
    c: float  # direction of travel
    n: float
    half: float  # [m] to either end

    def ahead(self, x: float, y: float) -> float:
        """Distance past the gate, negative before it."""
        return (x - self.x) * self.c + (y - self.y) * self.n

    def aside(self, x: float, y: float) -> float:
        return (y - self.y) * self.c - (x - self.x) * self.n


def _runs(mask: np.ndarray) -> list[np.ndarray]:
    """Index runs of a closed loop where ``mask`` holds."""
    n = len(mask)
    if mask.all() or not mask.any():
        return [np.arange(n)] if mask.all() else []
    k0 = int(np.argmin(mask))
    m = np.r_[np.roll(mask, -k0), False].astype(int)
    d = np.flatnonzero(np.diff(m))
    return [(np.arange(a + 1, b + 1) + k0) % n for a, b in zip(d[::2], d[1::2])]


class Course:
    """Built once per track and direction. Read-only."""

    def __init__(self, track: str, direction: str):
        self.track, self.direction = track, direction
        self.name = f"{track}-{direction}"
        f = TRACKS / f"{track}.json"
        own = json.loads(f.read_text()) if f.is_file() else {}
        self.options = {**DEFAULTS, **own.get("both", {}), **own.get(direction, {})}
        self.geometry = lines.track_of(track, direction).geo  # legal region, walls and the contact checks
        self.half_width = self.geometry.half_width
        self.center = lines.center_line(track, direction)
        self.length = self.center.length
        x, y = lines.start_state(track, direction, 1.0).state[:2]
        self.s0 = float(self.center.project(x, y)[0])
        self.normal = np.c_[-np.sin(self.center.psi), np.cos(self.center.psi)]
        self.points = np.c_[self.center.x, self.center.y]
        self.tree = cKDTree(self.points)
        self.room = self._room()
        self._make_gates((x, y))
        self._make_surfaces()

    # ------------------------------------------------------------------ gates
    def _room(self) -> np.ndarray:
        """Free width beyond the road edge at every point, before another part of the track begins."""
        p, L, ds = self.points[::5], self.length, self.center.ds * 5
        near = cKDTree(p).query_ball_point(p, 2 * (self.half_width + 3.0))
        out = np.full(len(p), 3.0)
        for i, js in enumerate(near):
            j = np.array(js)
            gap = np.abs(j - i) * ds
            j = j[np.minimum(gap, L - gap) > 4 * self.half_width + 4]
            if len(j):
                out[i] = min(3.0, np.hypot(*(p[j] - p[i]).T).min() / 2 - self.half_width)
        return np.repeat(np.maximum(out, 0.0), 5)[: len(self.points)]

    def gate_at(self, s: float, on=None) -> Gate:
        """``on``: a point the gate must pass through. The start line passes through the start."""
        i = int(self.center.idx(self.s0 + s))
        c, n = float(np.cos(self.center.psi[i])), float(np.sin(self.center.psi[i]))
        x, y = map(float, self.points[i])
        if on is not None:
            d = (on[0] - x) * c + (on[1] - y) * n
            x, y = x + d * c, y + d * n
        return Gate(float(s), x, y, c, n, float(self.half_width + min(1.5, self.room[i])))

    def _make_gates(self, start):
        """Checkpoints in driving order. The start line comes first and also last, one lap later. ``splits``: which gates end a sector."""
        splits = self.options["splits"] or self._corner_ends()
        n = int(self.length // GATE_EVERY)
        splits = sorted(self._straighter(s) for s in splits)
        between = sorted({self._straighter(self.length * k / n) for k in range(1, n)})
        between = [s for k, s in enumerate(between) if k == 0 or s - between[k - 1] > GATE_EVERY / 4]
        between = [s for s in between if min(abs(s - z) for z in splits) > GATE_EVERY / 3]
        self.gates = [self.gate_at(0.0, start), *(self.gate_at(s) for s in sorted([*between, *splits]))]
        self.gates.append(Gate(self.length, *[getattr(self.gates[0], k) for k in ("x", "y", "c", "n", "half")]))
        self.splits = [next(i for i, g in enumerate(self.gates) if g.s == s) for s in splits] + [len(self.gates) - 1]

    def _straighter(self, s: float) -> float:
        """The nearest place where a gate cuts the road cleanly. In the middle of a hairpin, all its lines meet at one point."""
        d = np.arange(-60, 61)
        k = np.abs(self.center.kappa[(int(self.center.idx(self.s0 + s)) + d) % len(self.points)])
        ok = np.flatnonzero(k < 0.2)
        j = ok[np.argmin(np.abs(d[ok]))] if len(ok) else int(np.argmin(k))
        return float(min(max(s + d[j] * self.center.ds, GATE_EVERY / 4), self.length - GATE_EVERY / 4))

    def _corner_ends(self) -> list[float]:
        """Two sector ends near 1/3 and 2/3 of the lap, each at the end of a corner where there is one within 12 % of a lap."""
        k = np.abs(self.center.kappa) > 0.08
        ends = [((r[-1] * self.center.ds - self.s0) % self.length) for r in _runs(k)]
        out = []
        for f in (1 / 3, 2 / 3):
            want = f * self.length
            best = min(ends, key=lambda s: abs(s - want), default=want)
            out.append(float(best if abs(best - want) < 0.12 * self.length else want))
        return sorted(out)

    # ------------------------------------------------------------------ surfaces
    def _strip(self, idx: np.ndarray, a: float, b: float) -> Polygon | None:
        """The band between offsets ``a`` and ``b`` to the left of the middle of the road, along ``idx``."""
        if len(idx) < 4:
            return None
        p, n = self.points[idx], self.normal[idx]
        # on the inside of a hairpin, the band ends before the point around which the road turns: beyond it, it would fold over itself
        turn = 1.0 / np.maximum(np.sign(a) * gaussian_filter1d(self.center.kappa, 4, mode="wrap")[idx], 1e-3)
        a, b = (np.sign(z) * np.minimum(abs(z), most * turn)[:, None] for z, most in ((a, 0.80), (b, 0.96)))
        z = Polygon(np.r_[p + a * n, (p + b * n)[::-1]])
        z = z if z.is_valid else z.buffer(0)
        return None if z.is_empty else z

    def _make_surfaces(self):
        o, k, w, ds = self.options, self.center.kappa, self.half_width, self.center.ds
        curbs, gravel = [], []
        for side in (1, -1):  # corner to the left, to the right. The inside of a left corner is on the left
            for r in _runs(side * k > o["curb_curvature"]):
                if len(r) * ds < 1.0:
                    continue
                curbs.append(self._strip(self._longer(r, 0.6, 0.6), side * (w - o["curb_inside"]), side * (w + o["curb_outside"])))
                out = self._longer(r[len(r) * 2 // 3:], 0.0, 2.5)  # the exit, where the car drifts to the outside
                curbs.append(self._strip(out, -side * (w - o["curb_inside"]), -side * (w + o["curb_outside"])))
            for r in _runs(side * k > o["gravel_curvature"]):
                if len(r) * ds < 1.5:
                    continue
                gravel.append(self._strip(self._longer(r, -o["gravel_ahead"], o["gravel_after"]), -side * (w + o["gravel_from"]),
                                          -side * (w + o["gravel_to"])))
        legal = self.geometry.legal
        self.walls, self.verges = self._barriers()
        self.curbs = [z for z in curbs if z is not None]
        self.curbs = [z for z in self.curbs if z.difference(legal).area > 0.02]
        inner = legal.buffer(-o["curb_inside"] - 0.05)  # where two parts of the track touch, the curb of one must not lie across the other
        self.curbs = [z if z.intersection(inner).area < 0.05 else z.difference(inner) for z in self.curbs]
        # no gravel on the road, in front of a wall, or on another part of the track
        z = unary_union([g for g in gravel if g is not None]) if gravel else Polygon()
        z = z.difference(unary_union([legal.buffer(0.45), *(z.buffer(0.25) for z in self.walls)])).buffer(-0.5).buffer(0.5)
        self.gravel = [g for g in getattr(z, "geoms", [z]) if g.area > 1.5]
        self._paint()

    def _barriers(self, thick: float = 0.13) -> tuple[list[Polygon], list[Polygon]]:
        """The walls as smooth barriers, for the picture. The contact check keeps the 5 cm cells of the research project; the face of a
        barrier follows their mean, so what is drawn and what is hit differ by less than a cell. On some maps, most of all Montreal, walls stand
        closer to the middle than the nominal road edge. There the road ends at the wall, and the second result is the ground behind it."""
        xy, res, ds = self.geometry.wall_xy_kept, self.geometry.res, self.center.ds
        i = self.tree.query(xy)[1]
        d = ((xy - self.points[i]) * self.normal[i]).sum(1)
        out, behind = [], []
        for side in (1, -1):
            on = d * side > 0
            total, count = (np.bincount(i[on], z, len(self.points)) for z in (d[on], np.ones(on.sum())))
            there = grey_closing(count > 0, 2 * round(0.15 / ds) + 1, mode="wrap")  # no longer than the cells: only gaps between them close
            soft = gaussian_filter1d(total, 0.35 / ds, mode="wrap") / np.maximum(gaussian_filter1d(count, 0.35 / ds, mode="wrap"), 1e-9)
            for r in _runs(there):
                if len(r) * ds < 0.3:
                    continue
                if len(r) == len(self.points):
                    r = np.r_[r, r[0]]
                p, n, face = self.points[r], self.normal[r], (soft[r] - side * res / 2)[:, None]
                if (side * face < self.half_width).any():
                    back = side * np.maximum(side * face + thick / 2, self.half_width + 0.04)
                    z = Polygon(np.r_[p + (face + side * thick / 2) * n, (p + back * n)[::-1]]).buffer(0)
                    behind += [g.simplify(0.004) for g in getattr(z, "geoms", [z]) if g.area > 0.005]
                z = Polygon(np.r_[p + face * n, (p + (face + side * thick) * n)[::-1]])
                z = z if z.is_valid else z.buffer(0)
                out += [g.simplify(0.004) for g in getattr(z, "geoms", [z]) if g.area > 0.01]
        return out, behind

    def _longer(self, r, before, after):
        a, b = round(before / self.center.ds), round(after / self.center.ds)
        return np.arange(r[0] - a, r[0] + len(r) + b) % len(self.points)

    def _paint(self):
        """The surface map: one byte per cell. Beyond its edge there is grass."""
        lo, hi = self.points.min(0) - 5, self.points.max(0) + 5
        self.origin = lo
        nx, ny = np.ceil((hi - lo) / CELL).astype(int)
        img = Image.new("L", (int(nx), int(ny)), GRASS)
        d = ImageDraw.Draw(img)
        px = lambda ring: [tuple(q) for q in (np.asarray(ring.coords) - lo) / CELL - 0.5]
        for shapes, m in ((self.gravel, GRAVEL), ([self.geometry.legal], ASPHALT), (self.curbs, CURB)):
            for g in shapes:
                for part in getattr(g, "geoms", [g]):
                    d.polygon(px(part.exterior), fill=m)
                    if m == ASPHALT:
                        for hole in part.interiors:
                            d.polygon(px(hole), fill=GRASS)
            if m == ASPHALT:  # the hole of the ring also holds gravel
                for g in self.gravel:
                    d.polygon(px(g.exterior), fill=GRAVEL)
        self.surface = np.asarray(img).tobytes()
        self._nx, self._ny = int(nx), int(ny)

    def material(self, x: float, y: float) -> int:
        i, j = int((x - self.origin[0]) / CELL), int((y - self.origin[1]) / CELL)
        return self.surface[j * self._nx + i] if 0 <= i < self._nx and 0 <= j < self._ny else GRASS

    def under(self, x: float, y: float, c: float, s: float) -> list[int]:
        """Materials under the four tires (front left, front right, rear left, rear right). ``c``, ``s``: cosine and sine of the yaw."""
        return [self.material(x + c * ox - s * oy, y + s * ox + c * oy) for ox, oy in self.geometry.tire_offsets.tolist()]

    # ------------------------------------------------------------------ for records and for the client
    @functools.cached_property
    def digest(self) -> str:
        """Changes when an edge, a wall, a gate or a surface moves."""
        h = hashlib.sha256(self.surface)
        h.update(np.round([[g.s, g.x, g.y, g.c, g.n, g.half] for g in self.gates], 4).tobytes())
        h.update(np.round(self.geometry.wall_xy_kept, 3).tobytes())
        h.update(repr((round(self.length, 4), self.half_width, self.splits)).encode())
        return h.hexdigest()[:16]

    @functools.cached_property
    def picture(self) -> str:
        """Names the drawing. It also changes when only the picture does, which leaves records and ghosts alone."""
        return hashlib.sha256(json.dumps(self.drawing(), sort_keys=True).encode()).hexdigest()[:16]

    def drawing(self) -> dict:
        """Shapes for the client, in map metres."""
        ring = lambda q: np.round(np.asarray(q.coords)[:-1], 3).ravel().tolist()
        parts = lambda g: [p for p in getattr(g, "geoms", [g]) if not p.is_empty]
        walls = [dict(outer=ring(p.exterior), holes=[ring(h) for h in p.interiors]) for p in self.walls]
        every = 2
        return dict(
            v=1, name=self.name, track=self.track, direction=self.direction, digest=self.digest, length=self.length, half_width=self.half_width,
            center=np.round(self.points[::every], 3).ravel().tolist(), s0=self.s0, ds=self.center.ds * every, walls=walls,
            verges=[ring(z.exterior) for z in self.verges],
            curbs=[ring(p) for z in self.curbs for p in map(lambda q: q.exterior, parts(z))], gravel=[ring(p.exterior) for p in self.gravel],
            gates=[[round(v, 4) for v in (g.s, g.x, g.y, g.c, g.n, g.half)] for g in self.gates], splits=self.splits,
            bounds=[*map(float, self.points.min(0)), *map(float, self.points.max(0))])


@remembered(6)
def load(track: str, direction: str = "forward") -> Course:
    if track not in lines.tracks():
        raise ValueError(f"unknown track {track!r}")
    if direction not in lines.DIRECTIONS:
        raise ValueError(f"direction must be forward or reverse, got {direction!r}")
    return Course(track, direction)


def draw(c: Course):
    """The picture for the client, once."""
    f = asset("courses", c.picture)
    if not f.is_file():
        write_atomically(f, gzip.compress(json.dumps(c.drawing()).encode()))
