"""What the keyboard settings change, and what they leave alone."""

import json
import math

import numpy as np
import pytest

from backend.simulation.controls import COAST, Controls, Intent, strongest
from backend.simulation.keyboard import PRESETS, STANDARD, Keyboard
from backend.simulation.vehicle import DT, STEER_MAX
from tools.measure_keys import FIXTURE, fixture, lock, ramp, timed

BOTH = pytest.mark.parametrize("handling", ["simcade", "simulation"])
SLOWEST = Keyboard("custom", 0.2, 0.5, 0.2, "progressive", True)
KEYS = [*PRESETS.values(), SLOWEST, Keyboard("custom", 2.0, 2.0, 2.0)]


def controls(handling="simcade", keyboard=STANDARD):
    return Controls(handling, 9.51, 1.0, 0.33, keyboard=keyboard)


def key(steer=0.0, throttle=0.0, brake=0.0, keys="stb"):
    return Intent(float(steer), float(throttle), float(brake), False, keys)


@BOTH
def test_standard_is_what_it_was(handling):
    """Without a word about keys, an input takes the way it always took: that is the way of sticks. Standard keys have to come out the same, to the last bit."""
    g = np.random.default_rng(1)
    new, old = controls(handling), controls(handling)
    for _ in range(400):
        want = [float(g.integers(-1, 2)), float(g.integers(0, 2)), float(g.random() < 0.2)]
        v, slip, r = float(g.uniform(0, 14)), float(g.normal(0, 0.1)), float(g.normal(0, 2))
        for _ in range(int(g.integers(1, 30))):
            assert new(Intent(*want, keys="stb"), v, slip, r) == old(Intent(*want), v, slip, r)


@BOTH
@pytest.mark.parametrize("keyboard", KEYS, ids=lambda k: f"{k.preset}-{k.steering:g}")
def test_every_setting_reaches_full_steering_and_full_power(handling, keyboard):
    for v in (2.0, 5.0, 8.0, 12.0):
        a = ramp(keyboard, v, handling, [1] * 400)
        assert a[-1] == pytest.approx(lock(keyboard, v, handling), abs=1e-5)
        assert (np.diff(a) >= -1e-9).all()
        assert ramp(keyboard, v, handling, [0] * 100, a[-1])[-1] == 0.0
    c = controls(handling, keyboard)
    power = [c(key(throttle=1), 5.0, 0.0)[1] for _ in range(200)]
    assert power[-1] == pytest.approx(c.accel_max, abs=1e-4)
    assert c(key(), 5.0, 0.0)[1] == -COAST  # and none of it after the key


def test_lower_is_finer_and_progressive_starts_gently_and_ends_faster():
    tap = {s: ramp(Keyboard("custom", s), 8.0, "simcade", [1] * 5)[-1] for s in (0.2, 0.5, 1.0, 2.0)}
    assert tap[0.5] == pytest.approx(tap[1.0] / 2, rel=1e-3) and tap[2.0] == pytest.approx(tap[1.0] * 2, rel=1e-3) and tap[0.2] < tap[0.5]
    even, curved = (ramp(Keyboard("custom", 0.5, progressive=p), 2.0, "simcade", [1] * 60) for p in (False, True))
    assert curved[4] < 0.5 * even[4] and curved[22] < even[22] and curved[30] > even[30]
    assert (np.diff(np.diff(curved[:25])) > -2e-6).all()  # no jump on the way


def test_return_and_countersteer_do_not_wait_for_a_low_sensitivity():
    for handling in ("simcade", "simulation"):
        top = lock(STANDARD, 8.0, handling)
        across = [int(np.argmax(ramp(k, 8.0, handling, [-1] * 100, top) < 0.0)) for k in (STANDARD, PRESETS["smooth"], PRESETS["beginner"], SLOWEST)]
        assert max(across) <= across[0] + 1
    slow, fast = (ramp(Keyboard("custom", release=r), 2.0, "simcade", [0] * 60, STEER_MAX) for r in (0.5, 2.0))
    assert np.argmax(slow == 0.0) == pytest.approx(4 * np.argmax(fast == 0.0), abs=4)


def test_the_limit_at_speed_does_not_wait_for_slow_keys():
    c = controls(keyboard=SLOWEST)
    for _ in range(300):
        c(key(1), 2.0, 0.0)
    for _ in range(20):
        steer = c(key(1), 12.0, 0.0)[0]
    assert steer == pytest.approx(lock(SLOWEST, 12.0, "simcade"), abs=1e-5)


@BOTH
def test_sticks_mouse_and_the_ai_know_nothing_of_it(handling):
    g = np.random.default_rng(2)
    a, b = controls(handling), controls(handling, SLOWEST)
    for _ in range(3000):
        want, v = Intent(float(g.uniform(-1, 1)), float(g.random()), float(g.random() < 0.2) * float(g.random())), float(g.uniform(0, 12))
        assert a(want, v, 0.02, 0.5) == b(want, v, 0.02, 0.5)
        wheel = float(g.uniform(-0.4, 0.4))
        assert a(want, v, 0.02, 0.5, wheel) == b(want, v, 0.02, 0.5, wheel)
        assert b(key(1), v, 0.02, 0.5, wheel)[0] == pytest.approx(wheel, abs=1e-6)  # the AI steers, whatever is pressed
        assert a(key(1), v, 0.02, 0.5, wheel)[0] == pytest.approx(wheel, abs=1e-6)
        a.reset(), b.reset()


def test_the_brake_is_immediate_unless_asked_and_always_strong():
    assert controls("simulation")(key(brake=1), 8.0, 0.0)[1] == pytest.approx(-controls().accel_max, abs=1e-4)
    c = controls("simulation", Keyboard("custom", brake="progressive"))
    a = [-c(key(brake=1), 8.0, 0.0)[1] / c.accel_max for _ in range(16)]
    assert a[0] == pytest.approx(0.5, abs=1e-4) and a[-1] == pytest.approx(1.0, abs=1e-4)
    assert (np.diff(a) >= 0).all()
    assert c(key(throttle=1), 8.0, 0.0)[1] > 0
    assert -c(key(brake=1), 8.0, 0.0)[1] / c.accel_max == pytest.approx(0.5, abs=1e-4)  # every press anew


def test_quick_and_conflicting_presses():
    c = controls(keyboard=PRESETS["smooth"])
    a = [c(key(k), 5.0, 0.0)[0] for k in ([1] * 4 + [-1] * 4) * 20]
    assert max(map(abs, a)) < math.radians(2)  # drumming does not add up
    one = strongest([key(1), key(0)])
    assert (one.steer, one.keys) == (1.0, "stb")  # a tap within one tick is still a key
    assert "s" not in strongest([Intent(0.4), key(0)]).keys  # and a stick is still a stick
    assert Intent.of(dict(steer=1, keys="sxt")).keys == "st" and Intent.of(dict(steer=1)).keys == ""


def test_a_key_held_through_a_pause_or_a_restart_starts_anew():
    c, fresh = controls(keyboard=PRESETS["smooth"]), controls(keyboard=PRESETS["smooth"])
    for _ in range(40):
        c(key(1, 1, 1), 5.0, 0.0)
    c.let_go()
    before = c.steer
    c(key(1), 2.0, 0.0)
    assert c.steer - before == pytest.approx(fresh.keyboard.steer_rate(0.0, 1.0, 0, True) * DT)
    c.reset()
    assert [c(key(1, 1), 5.0, 0.0) for _ in range(30)] == [fresh(key(1, 1), 5.0, 0.0) for _ in range(30)]


@pytest.mark.parametrize("wrong", [dict(steering=0.1), dict(steering=2.1), dict(release=0.4), dict(throttle=float("nan")), dict(brake="never")])
def test_values_out_of_range_are_refused(wrong):
    with pytest.raises(ValueError):
        Keyboard("custom", **wrong)


def test_the_page_has_todays_numbers():
    """If this fails after a change on purpose: python -m tools.measure_keys --fixture, then npm test."""
    known = json.loads(FIXTURE.read_text())
    assert known["cases"] == fixture() and known["timed"] == timed()


def test_the_assistance_with_other_keys():
    """Coach is still Off, the AI's steering and pedals do not know the setting, and the brake still counts."""
    from backend.assist.assistant import COACH, SPEED, STEERING, Help
    from backend.race.event import Event
    from tools.players import ride

    e, smooth = Event("Austin", "forward", 1.0), PRESETS["smooth"]

    def path(mode, keyboard, steer, pedals, seconds=3.0):
        out = []
        ride(e, Help(mode, 0.6) if mode else None, "simcade", steer, pedals, keyboard=keyboard, limit_s=seconds, watch=lambda a, _: out.append(a.vehicle.state.copy()))
        return np.array(out)

    taps = lambda a, _: float((round(a.t * 100) % 60 < 6) - (30 <= round(a.t * 100) % 60 < 36))
    feet = lambda a, _: (float(a.t < 1.5), float(a.t > 2.0))
    assert (path(None, smooth, taps, feet) == path(COACH, smooth, taps, feet)).all()
    assert (path(STEERING, STANDARD, taps, None) == path(STEERING, SLOWEST, taps, None)).all()
    free, braked = (path(SPEED, SLOWEST, taps, lambda a, _, b=b: (0.0, float(a.t > 1.0) * b)) for b in (0.0, 1.0))
    assert (path(SPEED, STANDARD, None, None) == path(SPEED, SLOWEST, None, None)).all()
    assert braked[150, 3] < free[150, 3] - 1.0
