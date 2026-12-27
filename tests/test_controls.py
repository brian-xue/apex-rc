"""From pedals and keys to the car, and whether a person could drive it."""

import math

import pytest

from backend.race.attempt import Attempt
from backend.race.course import load
from backend.race.event import Event
from backend.simulation.controls import COAST, POWER, Controls, Intent, strongest
from tools.bot import Bot, Keys, lap

G_TIRES = 1.0489 * 9.81


def controls(handling="simulation", grip=1.0, **k):
    return Controls(handling, 9.51, grip, 0.33, **k)


def test_pedals_ask_for_a_share_of_the_grip():
    for grip in (1.0, 0.8, 0.6):
        c = controls(grip=grip)
        assert c(Intent(throttle=1.0), 5.0, 0.0)[1] == pytest.approx(POWER * grip * G_TIRES)
        assert c(Intent(brake=1.0), 5.0, 0.0)[1] == pytest.approx(-POWER * grip * G_TIRES)
    assert controls(power=0.9)(Intent(brake=1.0), 5.0, 0.0)[1] == pytest.approx(-0.9 * G_TIRES)
    assert controls(grip=1.2, power=0.9)(Intent(brake=1.0), 5.0, 0.0)[1] == -9.51  # never more than the motor can
    assert controls()(Intent(), 5.0, 0.0)[1] == -COAST
    assert controls()(Intent(throttle=1.0, brake=0.5), 5.0, 0.0)[1] < 0  # the brake wins


def test_reverse_only_goes_in_almost_at_rest():
    c = controls()
    assert c(Intent(throttle=1.0, reverse=True), 3.0, 0.0)[2] is False
    assert c(Intent(throttle=1.0, reverse=True), 0.3, 0.0)[2] is True
    assert c(Intent(throttle=1.0), 1.0, math.pi)[2] is True  # still rolling backwards
    assert c(Intent(throttle=1.0), 0.2, math.pi)[2] is False


def test_simulation_passes_the_wheel_through_and_simcade_does_not():
    assert controls()(Intent(steer=1.0), 8.0, 0.0)[0] == pytest.approx(0.4189)
    c = controls("simcade")
    a = [c(Intent(steer=1.0), 8.0, 0.0)[0] for _ in range(60)]
    assert a[0] < 0.02 and max(a) == pytest.approx(math.atan(0.33 * G_TIRES / 64) + 0.15, abs=1e-3)
    assert c(Intent(steer=1.0), 8.0, 0.4)[0] > a[-1]  # the car slides to the left of its nose: the wheels follow


def test_a_short_key_press_is_not_lost():
    i = strongest([Intent(steer=1.0), Intent(steer=0.0)])
    assert i.steer == 1.0


@pytest.mark.parametrize("grip", [1.0, 0.8, 0.6])
def test_austin_can_be_driven_with_keys_alone(grip):
    c = load("Austin")
    a = lap(Keys(Bot(c.drawing(), 4 * grip, 7 * grip**0.5, 3.4 * grip)), Attempt(c, Event("Austin", "forward", grip)), "simcade")
    assert (a.outcome, a.valid) == ("finished", True)
    assert a.lap_time < 80 / grip**0.5
