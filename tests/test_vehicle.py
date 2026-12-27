"""The car: identical to the research vehicle in ordinary driving, believable outside it."""

import math

import numpy as np
import pytest

from backend.adapters.pilot import reference
from backend.simulation import vehicle
from backend.simulation.vehicle import DT, Vehicle


def drive(car, seconds, steer=0.0, accel=0.0, **k):
    out = []
    for _ in range(round(seconds / DT)):
        out.append(car.step(steer, accel, **k).copy())
    return np.array(out)


def car_at(speed=0.0, slip=0.0, yaw_rate=0.0, grip=1.0, **k):
    c = Vehicle(grip, **k)
    c.reset([0, 0, 0, speed, 0, yaw_rate, slip])
    return c


@pytest.mark.parametrize("grip, recovery", [(1.0, False), (1.0, True), (0.6, True)])
def test_same_lap_as_the_research_simulator(grip, recovery):
    """The commands of a Phase III run, given to this car: the same positions at every tick, for as long as that run lasts."""
    ref = reference.session("Austin", grip, seconds=20)
    c = Vehicle(grip, recovery)
    c.reset(ref.states[0])
    for k, (steer, accel) in enumerate(ref.commands):
        x = c.step(steer, accel)
        assert np.abs(x[:2] - ref.states[k + 1][:2]).max() <= 1e-5, f"position at tick {k + 1}"
        assert abs(vehicle.wrap(x[4] - ref.states[k + 1][4])) <= 1e-5, f"yaw at tick {k + 1}"
        assert c.on_their_way[-1] == pytest.approx(ref.rates[k], abs=1e-9), f"steering rate at tick {k}"


def test_steering_acts_after_two_ticks():
    c = car_at(6.0)
    angles = drive(c, 0.05, steer=0.4)[:, 2]
    assert list(angles[:2]) == [0.0, 0.0]
    assert angles[2] == pytest.approx(0.032)


def test_a_spin_loses_its_speed():
    c = car_at(8.0)
    x = drive(c, 3.0, steer=0.4189)
    assert np.abs(x[:, 6]).max() > 1.0  # it does spin
    assert x[-1, 3] < 3.0
    assert np.diff(x[:, 3]).max() < 0.02  # and never gains any


def test_the_unchanged_research_car_does_not():
    assert drive(car_at(8.0, recovery=False), 2.0, steer=0.4189)[-1, 3] == pytest.approx(8.0)


@pytest.mark.parametrize("steer", [0.0, 0.4189, -0.4189])
def test_stop_reverse_and_drive_off(steer):
    c = car_at(5.0)
    for _ in range(20):
        x = drive(c, 2.0, steer, -8.0)
        assert x[-1, 3] == 0.0 and x[-1, 5] == 0.0  # at rest, and braking does not push it backwards
        back = drive(c, 1.5, steer, 3.0, reverse=True)
        vx = back[:, 3] * np.cos(back[:, 6])
        assert -2.01 <= vx[-1] < -1.5
        assert drive(c, 2.0, steer, -8.0)[-1, 3] == 0.0
        forward = drive(c, 1.0, steer, 4.0)
        assert forward[-1, 3] > 1.5
        for part in (x, back, forward):
            assert np.isfinite(part).all()
            assert np.abs(np.diff(part[:, 5])).max() < 1.5  # yaw rate has no jumps


def test_twenty_spins_can_be_caught():
    rng = np.random.default_rng(1)
    for _ in range(20):
        c = car_at(rng.uniform(4, 10), rng.uniform(-2.5, 2.5), rng.uniform(-8, 8), rng.choice([0.6, 1.0]))
        x = drive(c, 3.0, 0.0, -6.0)
        assert np.isfinite(x).all() and x[-1, 3] < 0.05
        assert np.hypot(*np.diff(x[:, :2], axis=0).T).max() < 0.12  # no jumps
        assert drive(c, 2.0, 0.1, 4.0)[-1, 3] > 3.0


def test_surfaces_slow_the_car_in_order():
    end = [drive(car_at(8.0), 1.0, local_grip=g, resistance=r)[-1, 3] for g, r in ((1, 0), (0.6, 2.0), (0.5, 4.5))]
    assert end[0] > end[1] > end[2] >= 0
    assert drive(car_at(1.0), 3.0, resistance=2.0)[-1, 3] == 0.0  # resistance stops the car and does not push it back


def test_blend_is_continuous():
    p = Vehicle().params(1.0)
    for slip in np.linspace(0, math.pi, 50):
        for speed in (0.3, 1.0, 1.5, 2.0, 5.0):
            a, b = vehicle.recovery_share(speed, slip), vehicle.recovery_share(speed + 1e-4, slip + 1e-4)
            assert abs(a - b) < 1e-3
    assert p["mu"] == pytest.approx(1.0489)
