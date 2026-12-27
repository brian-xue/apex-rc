"""What a good driver would do now, from the live state of the car. Every kind of help uses this one module.

Before the lap it knows a racing line of the research project, the friction of the road and the pace the player chose. After that it looks at
the car and its place on the track, twenty times a second. It has no clock and never looks at a ghost, so a car that is early, late, off the
line, sideways or turned round gets advice for where it is.

Speed: the braking envelope of the research speed plan, and a short look ahead from the speed the car really has. Steering: the curvature
ahead, plus feedback on the car's errors with gains for its speed (a linear quadratic regulator on the nominal car). The MPC of the research
project steers no better here, takes 2 to 40 ms instead of 0.1 ms, and has no answer for a car that stands across the road.
"""

from __future__ import annotations

import functools
import math
from bisect import bisect_right
from dataclasses import dataclass, field

import numpy as np
import shapely
from scipy.linalg import expm, solve_discrete_are

from ..adapters.pilot import lines, plant
from ..simulation.surfaces import mix
from ..simulation.vehicle import DT, STEER_MAX, G, slip_angles, wrap

VERSION = "1"  # part of the record class of every assisted lap: raise it when the help could drive differently
EVERY = 5  # ticks from one advice to the next: 20 Hz
LINE = "L2"  # 35 cm of room at every wall, on all tracks
FULL = dict(v_cap=12.0, a_acc=4.5, a_dec=4.5, a_lat_cap=5.6)  # 100 %: the plan of the "hard" opponent on a dry road
PACE = (0.5, 1.0)
ROAD = 1.2  # the slower the pace, the more the bends of the road itself count: a racing line cuts through quick ones, a careful driver cannot
GO, HOLD, COAST, BRAKE = "go", "hold", "coast", "brake"

STEP, AHEAD = 0.5, 30.0  # [m] between two points of the look ahead, and how far it goes
STAND = 6  # updates (0.3 s) before the advice for the pedals changes again, unless it is to brake
SHORT = 1.5  # [m] pieces of the look ahead shorter than this join their neighbour: nobody can drive them
ROLL = 0.8  # [m/s^2] a rolling car loses without the throttle
LAG = 0.25  # [s] in which the pedals bring the car to the speed it should have
SLIDE = (0.09, 0.22)  # [rad] slip angle of the rear tires: no full throttle above the first, coasting above the second
SPIN, WHIRL = (0.8, 0.5), (7.0, 3.0)  # [rad] sideslip and [rad/s] turning of a spin: beyond the first it begins, below the second it is over
LOST = (1.3, 0.9)  # [rad] heading error of a car that looks the wrong way, the same
CREEP = 1.8  # [m/s] for a car that left the road or comes too close to its edge; half of it when it points across the road
WALL = (0.05, 0.12)  # [m] around a slow car that must stay free to steer past a wall: less than the first is too little, more than the second is enough again
# While somebody else steers, the AI on the pedals leaves them time:
REACT, SEES = 0.6, 0.3  # [s] to steer away from an edge, and how far ahead the turn of the car is trusted
EDGE = 0.25  # [m] the middle of the car stays this far from the edge: walls stand there on the straights
CALM = 6.0  # [m/s^2] how fast the speed may rise again after such a moment
HINT = dict(late=0.15, ahead=0.45, least=1.0, smooth=0.12)  # [s, s, m, s] the wheel angle to hold, for people: calm rather than exact


@dataclass(frozen=True)
class Corner:
    s: float  # [m] along the racing line, where it begins
    end: float
    left: bool
    speed: float  # [m/s] at its slowest point
    radius: float  # [m] there
    turn: float  # [rad] change of direction

    @property
    def kind(self) -> str:
        return "hairpin" if self.turn > 2.3 and self.radius < 3.5 else "tight" if self.radius < 3.5 else "medium" if self.radius < 6.5 else "fast"


@dataclass
class Advice:
    s: float = 0.0  # [m] along the racing line
    offset: float = 0.0  # [m] left of it
    heading: float = 0.0  # [rad] yaw minus direction of the line
    speed: float = 0.0  # [m/s] right for this place and state
    accel: float = 0.0  # [m/s^2] that gets there, within what the tires have left
    steer: float = 0.0  # [rad] wheel angle, for the AI's hands
    hint: float = 0.0  # [rad] wheel angle to hold, for people
    action: str = GO  # for the pedals now: GO, HOLD (this speed), COAST or BRAKE
    zones: list = field(default_factory=list)  # [(from, to, GO, COAST or BRAKE)] in metres along the line, from the car on
    brake_in: float | None = None  # [m] to the next braking point, 0 while braking, None: not in sight
    corner: Corner | None = None  # the next one, or the one the car is in
    corner_in: float = 0.0  # [m], 0 inside
    state: str = "driving"  # driving, off (the road), spin, lost (looks the wrong way), blocked (a wall is in the way), backwards


class Plan:
    """What is known before the lap. Built once for a track, direction, road and pace; read-only."""

    def __init__(self, track: str, direction: str, grip: float, pace: float, pedals: float | None = None):
        """``pedals`` [m/s^2]: what a full pedal of the player does, if the player has them. The braking points are then right for these brakes."""
        if not PACE[0] <= pace <= PACE[1]:
            raise ValueError(f"pace must be between {PACE[0]:g} and {PACE[1]:g}, got {pace:g}")
        self.pace, self.grip = pace, grip
        t = lines.track_of(track, direction, LINE)
        self.ref, self.length, self.half_width, self.geometry = t.ref, float(t.ref.length), float(t.geo.half_width), t.geo
        acc, dec = (FULL["a_acc"] * grip * pace, FULL["a_dec"] * grip * pace) if pedals is None else (0.85 * pedals, 0.8 * pedals)
        limits = self.limits = dict(v_cap=FULL["v_cap"] * math.sqrt(grip) * pace, a_lat_cap=FULL["a_lat_cap"] * grip * pace**2, a_acc=acc, a_dec=dec)
        c = self.center = lines.center_line(track, direction)
        i = [c.project(x, y)[2] for x, y in zip(t.ref.x, t.ref.y)]
        bend = np.maximum(np.abs(t.ref.kappa), ROAD * (1 - pace) * np.abs(c.kappa[i]))
        # the fastest speed from which every corner ahead can still be reached: no limit on acceleration, that comes from the live speed
        self.envelope, _ = lines.speed_plan(t, dict(limits, a_acc=1e4), bend)
        n = self.n = round(self.length / STEP)
        self.step = self.length / n
        s = np.arange(n) * self.step
        at = lambda a: np.interp(s, np.r_[self.ref.s, self.length], np.r_[a, a[0]]).tolist()
        self.v, self.kappa = at(self.envelope), at(self.ref.kappa)
        self.corners = self._corners()
        self._ends = [c.end for c in self.corners]
        self.from_center = [self.ref.project(x, y)[2] for x, y in zip(c.x[::10], c.y[::10])]
        self.lap_time = float(np.sum(self.ref.ds / lines.speed_plan(t, limits, bend)[0]))

    def _corners(self) -> list[Corner]:
        k, ds, L = self.ref.kappa, self.ref.ds, self.length
        side = np.where(np.abs(k) > 0.09, np.sign(k), 0)
        start = int(np.argmin(np.abs(k)))
        runs, prev = [], 0
        for j in range(len(k)):
            q = side[(start + j) % len(k)]
            if q and q == prev:
                runs[-1][1] = j
            elif q and runs and runs[-1][2] == q and (j - runs[-1][1]) * ds < 1.5:  # one corner with a flat piece
                runs[-1][1] = j
            elif q:
                runs.append([j, j, q])
            prev = q
        out = []
        for a, b, q in runs:
            i = (start + np.arange(a, b + 1)) % len(k)
            turn = float(np.abs(k[i]).sum() * ds)
            if turn > 0.3:
                out.append(Corner(float((start + a) * ds % L), float((start + b) * ds % L), bool(q > 0), float(self.envelope[i].min()), float(1 / np.abs(k[i]).max()), turn))
        return sorted(out, key=lambda c: c.end)

    def next_corner(self, s: float) -> tuple[Corner | None, float]:
        """(corner, metres to its beginning): the one the car is in counts until its end."""
        if not self.corners:
            return None, 0.0
        c = self.corners[bisect_right(self._ends, s) % len(self.corners)]
        inside = (s - c.s) % self.length <= (c.end - c.s) % self.length
        return c, 0.0 if inside else (c.s - s) % self.length

    def points(self) -> dict:
        """The line for the client, one point per ``step``."""
        x, y = (np.interp(np.arange(self.n) * self.step, np.r_[self.ref.s, self.length], np.r_[z, z[0]]) for z in (self.ref.x, self.ref.y))
        return dict(points=np.round(np.c_[x, y], 3).ravel().tolist(), step=self.step, length=self.length)


# ---------------------------------------------------------------------- steering
@functools.lru_cache(maxsize=1)
def _gains():
    """Feedback for one speed after the other: lateral error, its rate, heading error, its rate, and the wheel angle in force."""
    p = plant.vehicle_params(1.0)
    m, inertia, lf, lr, L = p["m"], p["I"], p["lf"], p["lr"], p["lf"] + p["lr"]
    cf, cr = p["mu"] * p["C_Sf"] * m * G * lr / L, p["mu"] * p["C_Sr"] * m * G * lf / L
    speeds = np.arange(1.0, 16.01, 0.5)
    late, rest = 0.03, EVERY * DT - 0.03  # the wheels still follow the last command for the first part of every interval
    out = []
    for v in speeds:
        a = np.array([[0, 1, 0, 0], [0, -(cf + cr) / (m * v), (cf + cr) / m, (lr * cr - lf * cf) / (m * v)], [0, 0, 0, 1],
                      [0, (lr * cr - lf * cf) / (inertia * v), (lf * cf - lr * cr) / inertia, -(lf * lf * cf + lr * lr * cr) / (inertia * v)]])
        b = np.array([[0], [cf / m], [0], [lf * cf / inertia]])

        def held(t, a=a, b=b):
            z = expm(np.block([[a, b], [np.zeros((1, 5))]]) * t)
            return z[:4, :4], z[:4, 4:]

        (p1, g1), (p2, g2) = held(late), held(rest)
        ad = np.block([[p2 @ p1, p2 @ g1], [np.zeros((1, 5))]])
        bd = np.r_[g2, [[1.0]]]
        q, r = np.diag([1.0, 0, 1.0, 0, 0]) + 1e-9 * np.eye(5), np.array([[1.5]])
        x = solve_discrete_are(ad, bd, q, r)
        out.append(np.linalg.solve(r + bd.T @ x @ bd, bd.T @ x @ ad)[0])
    return speeds, np.array(out), dict(L=L, lr=lr, bend=0.97 * math.tan(STEER_MAX) / L, rear=p["mu"] * p["C_Sr"] * G, under=1 / (p["mu"] * p["C_Sf"] * G) - 1 / (p["mu"] * p["C_Sr"] * G))


class Advisor:
    """One car's adviser. ``update`` once every ``EVERY`` ticks."""

    def __init__(self, plan: Plan, pedals: bool = False):
        """``pedals``: the AI has them, so it must also make up for the errors of whoever steers."""
        self.plan, self.pedals = plan, pedals
        speeds, k, self.car = _gains()
        self._k = [[float(np.interp(v, speeds, c)) for c in k.T] for v in np.arange(0.0, 16.01, 0.1)]
        self.params = plant.vehicle_params(1.0)
        self.reset()

    def reset(self):
        self.labels: dict[int, str] = {}  # what the last look ahead said about each point: it only changes for a reason
        self.action, self.since, self.k = GO, 0, 0
        self.state, self.blocked, self.calm, self.hint = "driving", False, math.inf, 0.0
        self.advice = Advice()

    # ------------------------------------------------------------------
    def update(self, state, under: list[int], tires_in: int, center: tuple[int, float], wheel: float | None = None) -> Advice:
        """``center``: index and offset [m] on the middle of the road, from the lap timer: it knows on which part of the track the car is.
        ``wheel``: the last steering command [rad] if the adviser steers; without it, the wheel angle the car has."""
        p, (x, y, delta, v, yaw, r, slip) = self.plan, state
        i0, across = center
        s, e, i = p.ref.project(x, y, p.from_center[min(i0 // 10, len(p.from_center) - 1)])
        kappa = float(p.ref.kappa[i])
        a = self.advice = Advice(s=float(s), offset=float(e), heading=wrap(yaw - float(p.ref.psi[i])))
        vx, vy = v * math.cos(slip), v * math.sin(slip)
        _, rear = slip_angles(vx, vy, r, delta, self.params)
        grip = mix(under, v)[0]
        a.state = self.state = self._state(a.heading, v, vx, slip, r, tires_in)
        self.blocked = a.state not in ("spin", "lost") and v < 3.0 and abs(a.heading) > 0.3 and self._blocked(x, y, yaw, max(vx, 0.0), delta, a.heading)
        if self.blocked:
            a.state = "blocked"
        a.steer = self._steer(a, v, vx, slip, r, kappa, delta if wheel is None else wheel)
        a.hint = self._hint(a, x, y, yaw, v, slip, r)
        a.speed = self._speed(a, v, slip, r, across, kappa, grip, tires_in)
        a.accel = self._accel(a, v, r, delta, rear, grip)
        a.corner, a.corner_in = p.next_corner(a.s)
        self._look_ahead(a, v)
        self.k += 1
        return a

    def _state(self, heading, v, vx, slip, yaw_rate, tires_in) -> str:
        was = self.state
        over = was == "spin"
        if abs(yaw_rate) > WHIRL[over] or (abs(slip) > SPIN[over] and v > 1.0 and not (abs(slip) > 2.6 and v < 3.0)):
            return "spin"
        if abs(heading) > LOST[was == "lost"]:
            return "lost"
        if vx < -0.05:
            return "backwards"
        return "off" if tires_in == 0 else "driving"

    def _blocked(self, x, y, yaw, v, delta, heading) -> bool:
        """The car points at a wall. Would it still get past, if it went on like this for as long as it needs to stop, and then turned away at full lock?"""
        lock, go = -math.copysign(STEER_MAX, heading), v * 0.15 + v * v / 8.0
        on, off = max(math.ceil(go / 0.2), 1), math.ceil(abs(heading) / self.car["bend"] / 0.1) + 1
        wheel, ds = np.r_[np.full(on, delta), np.full(off, lock)], np.r_[np.full(on, go / on), np.full(off, 0.1)]
        beta = np.arctan(self.car["lr"] / self.car["L"] * np.tan(wheel))  # how a slow car rolls
        turned = yaw + np.cumsum(np.cos(beta) * np.tan(wheel) / self.car["L"] * ds)
        px, py = x + np.cumsum(np.cos(turned + beta) * ds), y + np.cumsum(np.sin(turned + beta) * ds)
        g, free = self.plan.geometry, WALL[self.blocked]
        dx, dy = np.array([1, 1, -1, -1]) * (g.length / 2 + free), np.array([1, -1, -1, 1]) * (g.width / 2 + free)
        c, n = np.cos(turned)[:, None], np.sin(turned)[:, None]
        bodies = shapely.polygons(np.stack([px[:, None] + c * dx - n * dy, py[:, None] + n * dx + c * dy], axis=-1))
        return g.wall_tree.query(bodies, predicate="intersects").size > 0

    # ------------------------------------------------------------------ steering
    def _steer(self, a: Advice, v, vx, slip, r, kappa, wheel) -> float:
        e, psi = a.offset, a.heading
        if a.state == "spin":  # against the turn if the car turns on the spot, else the wheels point where the car goes
            return -math.copysign(STEER_MAX, r) if abs(r) > WHIRL[0] else _within(slip) if abs(slip) < 1.6 else 0.0
        if vx < -0.05 and (v < 3.0 or abs(slip) > 2.4):  # backwards everything is mirrored
            return _within(1.5 * (psi - _within(0.8 * e, 0.5)))
        if a.state == "lost":  # the shorter way round; from the middle of it, the way that leads back to the line
            return math.copysign(STEER_MAX, e if abs(psi) > 2.6 and abs(r) < 1.0 else -psi)
        c, ahead = self.car, self.plan.ref.kappa_at(a.s + v * 0.05)
        k = self._k[min(max(round(v * 10), 10), len(self._k) - 1)]
        most = 0.6 * k[2] / k[0]  # far from the line it is approached at 35 degrees, not faster
        right = math.atan(c["L"] * ahead) + c["under"] * v * v * ahead  # steady cornering
        drift = c["lr"] * kappa - v * v * kappa / c["rear"]
        return _within(right - k[0] * _within(e, most) - k[1] * v * math.sin(psi + slip) - k[2] * (psi + drift) - k[3] * (r - v * kappa) - k[4] * (wheel - right))

    def _hint(self, a: Advice, x, y, yaw, v, slip, r) -> float:
        """Aims at the line a little ahead, from where the car will be when somebody has seen it and moved."""
        if a.state in ("driving", "off"):
            late, course = HINT["late"], yaw + slip + 0.5 * r * HINT["late"]
            x, y, yaw = x + v * late * math.cos(course), y + v * late * math.sin(course), yaw + r * late
            px, py, _ = self.plan.ref.pose_at(a.s + v * late + max(HINT["least"], HINT["ahead"] * v))
            angle, far = wrap(math.atan2(py - y, px - x) - yaw), max(math.hypot(px - x, py - y), 0.3)
            bend = 2.0 * math.sin(angle) / far
            want = _within(math.atan(self.car["L"] * bend) + self.car["under"] * v * v * bend) if abs(angle) < 1.5 else math.copysign(STEER_MAX, angle)
        else:
            want = a.steer
        self.hint += (want - self.hint) * (1.0 - math.exp(-EVERY * DT / HINT["smooth"]))
        return self.hint

    # ------------------------------------------------------------------ speed
    def _envelope(self, s: float) -> float:
        p = self.plan
        q = s / p.step
        j = int(q)
        f = q - j
        return p.v[j % p.n] * (1 - f) + p.v[(j + 1) % p.n] * f

    def _speed(self, a: Advice, v, slip, r, across, kappa, grip, tires_in) -> float:
        """Right for this place, less what the car's own state takes away."""
        best = min(self._envelope(a.s), self._envelope(a.s + v * LAG / 2))
        if a.state == "blocked":
            return 0.0
        if a.state in ("spin", "lost", "backwards"):
            return 0.0 if self.pedals else min(best, CREEP)
        if grip < 1.0:
            best *= math.sqrt(grip)
        if tires_in == 0:
            best = min(best, 1.5 * CREEP if (a.heading + slip) * across < 0 else CREEP)
        if not self.pedals:
            return best
        best = min(best, self._leeway(a, v, slip, r, across, kappa, grip))
        self.calm = min(best, max(self.calm, v) + CALM * EVERY * DT)  # down at once, up again without haste
        return min(best, self.calm)

    def _leeway(self, a: Advice, v, slip, r, across, kappa, grip) -> float:
        """A car that drifts towards an edge has to turn away before it gets there, and whoever steers needs time to see it."""
        p = self.plan
        course = a.heading + slip + _within(r - v * kappa, 2.0) * SEES
        if abs(course) < 0.02:
            return math.inf
        room = max(p.half_width - EDGE - math.copysign(across, course * across), 0.08)
        side = 0.6 * max(FULL["a_lat_cap"] * p.grip * grip + math.copysign(v * v * kappa, course * kappa), 1.5)  # [m/s^2] left to turn away with
        drift = side * (math.sqrt(REACT**2 + 2 * room / side) - REACT)  # [m/s] across the road that can still be stopped
        return max(drift / abs(math.sin(_within(course, 1.5))), CREEP * (1.0 - 0.5 * min(abs(a.heading) / LOST[1], 1.0)))

    def _accel(self, a: Advice, v, r, delta, rear, grip) -> float:
        p = self.plan
        if a.state in ("spin", "lost", "blocked", "backwards") and (self.pedals or a.state == "spin"):  # stop, as firmly as the player could
            return -1.15 * FULL["a_dec"] * p.grip
        reach = max(v * LAG, 0.35)
        want = min(a.speed, self._envelope(a.s + reach) * math.sqrt(grip))
        accel = (want * want - v * v) / (2 * reach)
        g = p.grip * grip
        # what cornering leaves for the pedals: the turn the car makes, and the one the front wheels ask for
        cornering = min(max(abs(v * r), v * v * abs(math.tan(delta)) / self.car["L"]) / (9.0 * g), 1.0)
        spare = math.sqrt(1.0 - 0.95 * cornering**2)
        steady = 1.0 - min(max((abs(rear) - SLIDE[0]) / (SLIDE[1] - SLIDE[0]), 0.0), 1.0)
        if accel > 0.0:
            return min(accel, p.limits["a_acc"] * grip * spare * steady)
        return max(accel, -1.15 * FULL["a_dec"] * g * max(spare, 0.3) * max(steady, 0.15))

    # ------------------------------------------------------------------ what comes
    def _look_ahead(self, a: Advice, v0: float):
        """Drives on in thought from the speed the car has, and notes where to accelerate, coast and brake."""
        p, n, ds, was, labels = self.plan, self.plan.n, self.plan.step, self.labels, {}
        acc, dec, lat = p.limits["a_acc"], 1.15 * p.limits["a_dec"], p.limits["a_lat_cap"]
        cap = 0.97 * p.limits["v_cap"] ** 2
        j0, v2 = math.ceil(a.s / ds), v0 * v0
        top = p.v[j0 % n] ** 2
        if v2 < top * (1.17 if top > cap else 1.06):  # up to 8 % too fast is right enough for a straight, 3 % elsewhere
            v2 = min(v2, top)
        for j in range(j0, j0 + int(AHEAD / ds)):
            j %= n
            top, before = p.v[j] ** 2, was.get(j)
            if v2 > top * 1.02 + 0.05:  # nobody has to brake for a straight
                after = max(v2 - 2 * (ROLL if top > cap else dec) * ds, top)
            else:
                after = min(v2 + 2 * acc * math.sqrt(max(1.0 - (v2 * p.kappa[j] / lat) ** 2, 0.04)) * ds, top)
            straight = v2 * abs(p.kappa[j]) < 0.4 * lat
            x, v2 = (after - v2) / (2 * ds), after
            if x < (-0.7 if before == BRAKE else -1.2):
                labels[j] = BRAKE
            elif straight:  # keeping the speed needs the throttle, too
                labels[j] = GO if x > (-0.3 if before == GO else -0.05) else COAST
            else:  # through a corner the car may roll
                labels[j] = GO if x > (0.2 if before == GO else 0.7) else COAST
        self.labels = labels
        a.zones = self._zones(j0 * ds, list(labels.values()))
        a.brake_in = next((max(z[0] - a.s - ds, 0.0) for z in a.zones if z[2] == BRAKE), None)
        now = a.zones[0][2]
        if a.state != "driving":
            now = BRAKE if a.state == "spin" or v0 > a.speed + (0.2 if a.state == "blocked" else 0.5) else GO if v0 < a.speed - 0.3 else COAST
        elif now == GO and v0 > a.speed * (0.9 if self.action == HOLD else 0.97):
            now = HOLD if v0 < a.speed * (1.1 if self.action == HOLD else 1.05) + 0.1 else COAST
        if now != self.action and (self.k - self.since >= STAND or now == BRAKE):
            self.action, self.since = now, self.k
        a.action = self.action

    def _zones(self, start: float, labels: list[str]) -> list[tuple[float, float, str]]:
        ds, runs = self.plan.step, []
        for k, z in enumerate(labels):
            if runs and runs[-1][2] == z:
                runs[-1][1] = k + 1
            else:
                runs.append([k, k + 1, z])
        out: list[list] = []
        for a, b, z in runs:
            short = (b - a) * ds < SHORT
            if short and z == BRAKE:
                z = COAST
            if out and (out[-1][2] == z or short):
                out[-1][1] = b
            else:
                out.append([a, b, z])
        return [(start + a * ds, start + b * ds, z) for a, b, z in out]


def _within(x: float, most: float = STEER_MAX) -> float:
    return min(max(x, -most), most)
