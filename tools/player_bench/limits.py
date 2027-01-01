"""Compare the signed numeric outputs, guard codes and real OSQP decisions across engines."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from pilot import riccati as rc
from pilot import tires
from pilot.control import SlipMPCController

from backend.adapters.pilot import plant


def report(name, cases):
    digest = hashlib.sha256()
    for case in cases:
        for item in case:
            arr = np.asarray(item, dtype="<f8")
            digest.update(arr.tobytes())
    print(json.dumps([name, [len(cases), digest.hexdigest()]]))


def near(*points):
    return [float(x) for v in points for x in (np.nextafter(v, -np.inf), v, np.nextafter(v, np.inf))]


def limits():
    p = plant.vehicle_params()
    s = [p[k] for k in ("s_min", "s_max", "sv_min", "sv_max")]
    a = [p[k] for k in ("v_switch", "a_max", "v_min", "v_max")]
    cases = []
    for angle in near(s[0], 0.0, s[1]):
        for rate in near(s[2], 0.0, s[3]):
            cases.append([tires.steering_constraint(angle, rate, *s)])
    for speed in near(a[2], -0.5, 0.0, 0.5, a[0], a[3]):
        bound = a[1] * (a[0] / speed) if speed > a[0] else a[1]
        for acceleration in near(-a[1], 0.0, bound, a[1]):
            cases.append([tires.accl_constraints(speed, acceleration, *a)])
            for tire in ("linear", "pacejka", "fiala"):
                x = np.array([4.1, 2.7, 0.06, speed, 0.12, 0.4, -0.04])
                dx = tires.vehicle_dynamics_st_tire(x, np.array([2.0, acceleration]), dict(p, tire_model=tire))
                assert np.isfinite(dx).all()
                cases.append([dx])
    report("actuators_and_st", cases)


def equality():
    driver = SlipMPCController(plant.CONFIG, mpc_backend="equality")
    driver.reset(None)
    m = driver.mpc

    def stages(offset=0.0):
        return m.stages(
            np.array([offset, 0, 0, 0, 4.0]),
            0,
            0,
            0,
            lambda s: np.full_like(s, 4.0, dtype=float),
            lambda s: np.zeros_like(s, dtype=float),
            lambda s: np.zeros_like(s, dtype=float),
            0.5,
        )

    qp = stages()
    cases, solves = [], []

    def attempt(problem, want):
        z, u, y = m.attempt(problem)
        assert m.code == want, (want, m.code, m.about)
        cases.append((m.code, z, u, y, m.about.copy()))
        return z

    z = attempt(qp, rc.ACCEPTED)
    for k in range(m.N):
        for spare in (-1e-6, 0.0, 0.5 * rc.MARGIN, 2 * rc.MARGIN):
            a = qp.a_up.copy()
            a[k] = z[k, 6] + spare
            attempt(qp._replace(a_up=a), rc.ACCEPTED if spare > rc.MARGIN else rc.LIMIT)
        for sign in (-1, 1):
            yaw = qp.rb.copy()
            yaw[k] = sign * 100
            speed = qp.vb.copy()
            speed[k] *= 0.5
            for side in ("front", "rear"):
                attempt(qp._replace(rb=yaw, vb=speed, **{side: 100.0}), rc.LIMIT)
    # The test is inclusive at the measured minimum, exclusive one ULP above.
    original = m._tol.copy()
    attempt(qp, rc.ACCEPTED)
    for boundary in near(m.about[2]):
        m._tol[2] = boundary
        attempt(qp, rc.LIMIT if boundary > m.about[2] else rc.ACCEPTED)
    for index, code in [(0, rc.DYNAMICS), (1, rc.GRADIENT)]:
        for bad in (-1.0, np.nan):
            m._tol = original.copy()
            m._tol[index] = bad
            attempt(qp, code)
    m._tol = original
    for field in ("a_up", "rb", "vb", "w", "z0", "Gam", "Phi", "v_ref", "a_ref"):
        bad = qp.copy()
        getattr(bad, field).flat[0] = np.nan
        m.attempt(bad)
        assert m.code != rc.ACCEPTED
        cases.append([m.code])

    report("riccati", cases)
    for offset in (0.0, 0.85, -0.85, 0.0):
        problem = stages(offset)
        result, _ = m.answer(problem)
        assert result is not None
        if offset:
            assert m.code == rc.LIMIT and m.iterations > 0 and len(result) == 2
        else:
            assert m.code == rc.ACCEPTED and m.iterations == 0 and len(result) == 3
        solves.append((m.code, m.iterations, m.polished, *result))
    # No accepted answer on explicit solver failure, even after a successful solve.
    failed = SimpleNamespace(x=None, info=SimpleNamespace(iter=4000, status_val=7, status_polish=0))
    with patch.object(m.solver, "solve", return_value=failed):
        result, _ = m.answer(stages(0.85))
        assert result is None and m.last is None and m.code == rc.LIMIT
        solves.append((m.code, m.iterations))
    report("solver", solves)


if __name__ == "__main__":
    limits()
    equality()
