"""The car, one physics tick (10 ms) at a time.

Ordinary driving is the research vehicle, to the last bit: the same equations, RK4 step, steering servo and two-tick steering delay.

That model stops working where a player goes and a controller never did. Its speed only follows the drive force, so a spinning car keeps its
speed for ever, and below 0.5 m/s it turns into a car on rails. There, a body-frame model takes over (``_body``): the same tire law, loads and
friction circle, but with the forces projected on both axes of the car, exact slip angles, and a car that can roll backwards. Between the two,
the accelerations are blended (``recovery_share``), so nothing jumps. Laps of the research controllers stay outside that region.

State: x, y, steering angle, speed, yaw, yaw rate, sideslip, as in the research code. Speed is never negative: a car that rolls backwards has a
sideslip near +-pi.
"""

from __future__ import annotations

import math

import numpy as np

from ..adapters.pilot import plant
from .clock import DT

VERSION = "1"  # part of every record: raise it when a lap could come out differently

assert DT == plant.DT
STEER_MAX = plant.STEER_MAX
REVERSE_SPEED_MAX = 2.0  # [m/s]
SLIP_BLEND = (0.40, 0.65)  # |sideslip| [rad] where the recovery model starts and where it is alone. Research laps stay below 0.40
SPEED_BLEND = (1.0, 2.0)  # [m/s] below the first it is alone, above the second it is off
_SOFT_SPEED = 0.3  # [m/s] keeps slip angles finite at a standstill
_REST_SPEED, _REST_YAW_RATE = 0.04, 0.15
G = 9.81


def _smooth(x: float, lo: float, hi: float) -> float:
    u = min(max((x - lo) / (hi - lo), 0.0), 1.0)
    return u * u * (3.0 - 2.0 * u)


def recovery_share(speed: float, slip: float) -> float:
    """0: research model. 1: body-frame model."""
    return max(_smooth(abs(slip), *SLIP_BLEND), 1.0 - _smooth(speed, *SPEED_BLEND))


def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


class Vehicle:
    """``grip``: true friction of the road / nominal friction. Surfaces scale it further, tick by tick."""

    def __init__(self, grip: float = 1.0, recovery: bool = True):
        self.grip, self.recovery = grip, recovery
        self._params: dict[float, dict] = {}
        p = self.params(1.0)
        self.length, self.width, self.accel_max = p["length"], p["width"], p["a_max"]

    def params(self, local_grip: float) -> dict:
        key = round(self.grip * local_grip, 3)
        if key not in self._params:
            self._params[key] = plant.vehicle_params(key)
        return self._params[key]

    def reset(self, state):
        self.state = np.array(state, dtype=float)
        self.servo = plant.new_servo()
        self.on_their_way: list[float] = []  # steering rates that have not reached the wheels
        self.accel = 0.0  # drive or brake acceleration after the limits of motor and tires

    # ------------------------------------------------------------------ one tick
    def step(self, steer: float, accel: float, reverse: bool = False, local_grip: float = 1.0, resistance: float = 0.0) -> np.ndarray:
        """``steer``: wanted wheel angle [rad]. ``accel`` [m/s^2]: negative brakes, in either direction of travel, down to a standstill.
        ``reverse``: a positive ``accel`` drives backwards. ``resistance`` [m/s^2]: slows the car down against its motion."""
        rate = self.servo.command(min(max(steer, -plant.STEER_MAX), plant.STEER_MAX), self.state[2])
        now = self.on_their_way.pop(0) if len(self.on_their_way) == 2 else 0.0
        self.on_their_way.append(rate)
        accel = min(max(accel, -self.accel_max), self.accel_max)
        p, x = self.params(local_grip), self.state
        if not self.recovery or (resistance == 0.0 and not (reverse and accel > 0) and recovery_share(x[3], x[6]) == 0.0):
            x = self._research_step(x, np.array([now, accel]), p)
        else:
            x = self._recovery_step(x, now, accel, reverse, p, resistance)
        self.accel = accel
        self.state = x
        return x

    @staticmethod
    def _research_step(x, u, p):
        f, dt = plant.forward_dynamics, DT
        k1 = f(x, u, p)
        k2 = f(x + dt * (k1 / 2), u, p)
        k3 = f(x + dt * (k2 / 2), u, p)
        k4 = f(x + dt * k3, u, p)
        x = x + dt * (1 / 6) * (k1 + 2 * k2 + 2 * k3 + k4)
        x[4] %= 2 * np.pi
        return x

    def _recovery_step(self, x, rate, accel, reverse, p, resistance):
        """Same tick in body-frame velocities. Short steps near a standstill, where the tires are stiff."""
        z = np.array([x[0], x[1], x[2], x[3] * math.cos(x[6]), x[3] * math.sin(x[6]), x[4], x[5]])
        n = 5 if x[3] < 2.5 else 1
        h = DT / n
        a = (rate, accel, reverse, p, resistance)
        for _ in range(n):
            k1 = self._rates(z, *a)
            k2 = self._rates(z + h / 2 * k1, *a)
            k3 = self._rates(z + h / 2 * k2, *a)
            k4 = self._rates(z + h * k3, *a)
            z = z + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        vx, vy = float(z[3]), float(z[4])
        v = math.hypot(vx, vy)
        if accel <= 0.0 and v < _REST_SPEED and abs(z[6]) < _REST_YAW_RATE and (accel < 0.0 or resistance > 0.0 or v < _REST_SPEED / 4):
            vx = vy = v = z[6] = 0.0  # static friction holds a car that nothing drives
        z[2] = min(max(z[2], p["s_min"]), p["s_max"])
        return np.array([z[0], z[1], z[2], v, z[5] % (2 * math.pi), z[6], math.atan2(vy, vx) if v > 1e-6 else 0.0])

    def _rates(self, z, rate, accel, reverse, p, resistance):
        vx, vy, yaw, r, delta = z[3], z[4], z[5], z[6], z[2]
        v = math.hypot(vx, vy)
        slip = math.atan2(vy, vx) if v > 1e-6 else 0.0
        w = recovery_share(v, slip)
        if reverse and accel > 0:
            w = 1.0
        ax = ay = rr = 0.0
        if w > 0.0:
            ax, ay, rr = _body(vx, vy, r, delta, _motor(vx, accel, reverse, p), p)
        if w < 1.0:
            d = plant.forward_dynamics(np.array([z[0], z[1], delta, v, yaw, r, slip]), np.array([0.0, accel]), p)
            c, s = math.cos(slip), math.sin(slip)
            ax = w * ax + (1 - w) * (d[3] * c - v * d[6] * s)
            ay = w * ay + (1 - w) * (d[3] * s + v * d[6] * c)
            rr = w * rr + (1 - w) * d[5]
        if resistance:
            soft = resistance / math.sqrt(v * v + 0.01)
            ax, ay = ax - soft * vx, ay - soft * vy
        if (delta <= p["s_min"] and rate <= 0) or (delta >= p["s_max"] and rate >= 0):
            rate = 0.0
        c, s = math.cos(yaw), math.sin(yaw)
        return np.array([vx * c - vy * s, vx * s + vy * c, rate, ax, ay, r, rr])


def _motor(vx: float, accel: float, reverse: bool, p: dict) -> float:
    """Drive or brake acceleration along the car, within the limits of the motor."""
    if accel < 0.0:
        return accel * math.tanh(vx / 0.1)  # brakes act against the rolling direction and never push the car
    if reverse:
        return -accel * min(max((vx + REVERSE_SPEED_MAX) / 0.2, 0.0), 1.0)
    if vx >= p["v_max"]:
        return 0.0
    return min(accel, p["a_max"] * p["v_switch"] / vx) if vx > p["v_switch"] else accel


def slip_angles(vx: float, vy: float, r: float, delta: float, p: dict) -> tuple[float, float]:
    """Slip angles of front and rear axle [rad], also for a car that slides sideways or rolls backwards."""
    yf, yr = vy + p["lf"] * r, vy - p["lr"] * r
    c, s = math.cos(delta), math.sin(delta)
    along, across = vx * c + yf * s, yf * c - vx * s
    return -math.atan(across / math.sqrt(along**2 + _SOFT_SPEED**2)), -math.atan(yr / math.sqrt(vx**2 + _SOFT_SPEED**2))


def _body(vx, vy, r, delta, a_cmd, p):
    """Accelerations (along the car, across it, yaw) from the research tire law, with all forces on both axes."""
    m, lf, lr, h, mu = p["m"], p["lf"], p["lr"], p["h"], p["mu"]
    L = lf + lr
    front, rear = slip_angles(vx, vy, r, delta, p)
    fzf, fzr = plant.axle_loads(a_cmd, m, lf, lr, h, L)
    fxf, fxr = plant.axle_drive_forces(a_cmd, fzf, fzr, mu, m, None)
    a = (fxf + fxr) / m
    if a != a_cmd:
        fzf, fzr = plant.axle_loads(a, m, lf, lr, h, L)
        fxf, fxr = plant.axle_drive_forces(a_cmd, fzf, fzr, mu, m, None)
    left_f = math.sqrt(max(1.0 - (fxf / (mu * fzf)) ** 2, 0.0)) if fzf > 0 else 0.0  # share of the grip left for side force
    left_r = math.sqrt(max(1.0 - (fxr / (mu * fzr)) ** 2, 0.0)) if fzr > 0 else 0.0
    shape, mu0 = p["tire_shape_C"], p["mu0"]
    fyf = plant.side_force(front, mu0 * p["C_Sf"] * fzf, left_f * mu * fzf, shape)
    fyr = plant.side_force(rear, mu0 * p["C_Sr"] * fzr, left_r * mu * fzr, shape)
    c, s = math.cos(delta), math.sin(delta)
    ax = (fxr + fxf * c - fyf * s) / m
    ay = (fyr + fyf * c + fxf * s) / m
    return ax + r * vy, ay - r * vx, (lf * (fyf * c + fxf * s) - lr * fyr) / p["I"]
