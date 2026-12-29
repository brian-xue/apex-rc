"""From a key going down to the ticks it counts for. The page sends every change at once and repeats what is held; the repeats must not count."""

import json
import math

import numpy as np
import pytest

from backend.assist.assistant import COACH, OFF, SPEED, STEERING
from backend.simulation import worker
from backend.simulation.controls import Controls, Intent, strongest
from backend.simulation.keyboard import PRESETS, STANDARD, Keyboard
from backend.simulation.worker import Race

DT_MS, FPS, PRESSES = 10.0, (30, 60, 90, 120, 144, 240), (10, 30, 50, 80, 100, 200)
OFFSETS = (0.3, 1.7, 3.1, 4.9, 6.2, 7.7, 9.6)  # [ms] of the press after a tick


def race(keyboard=STANDARD, handling="simcade", mode=OFF):
    r = Race(dict(attempt="p", mode="practice", track="Austin", direction="forward", grip=1.0, handling=handling, power=0.5, keyboard=keyboard.described(), assist=dict(mode=mode, pace=0.6)), lambda m: None)
    r.start(0.0)
    return r


def test_the_page_hears_as_early_in_the_countdown_as_after_go(monkeypatch):
    """Else its clock is set anew at GO, and the picture skips."""
    r, clock, told = race(), [0.0], []
    monkeypatch.setattr(worker, "perf_counter", lambda: clock[0])
    r.send = lambda m: told.append((clock[0], json.loads(m[1]))) if m[0] == "state" else None
    r.start(0.2)
    while r.due is not None and len(told) < 40:
        clock[0] = r.due
        r.heard = clock[0]
        r.turn()
    assert [s["tick"] for _, s in told] == list(range(-19, 21))
    assert [s["phase"] for _, s in told] == ["countdown"] * 20 + ["driving"] * 20
    assert [t - s["tick"] * 0.01 for t, s in told] == pytest.approx([told[0][0] + 0.19] * 40)


def page(changes, fps, until, phase=0.0):
    """What the page sends: (time [ms], (steer, throttle, brake)). ``changes``: the same, for the keys alone. Like Game.send."""
    now, last, out = (0.0, 0.0, 0.0), -1e9, []
    looks = [(t, 1, None) for t in np.arange(phase, until, 1000 / fps)] + [(t, 1, None) for t in np.arange(3.0, until, 8.0)]
    for t, _, new in sorted([(t, 0, k) for t, k in changes] + looks, key=lambda e: e[:2]):
        if new is not None:
            now = new
        if new is not None or t - last >= 18.0:
            out.append((t, now))
            last = t
    return out


def played(messages, ticks, monkeypatch, latency=lambda: 0.0, **about):
    """Those messages through the race itself, on a clock of our own -> the inputs that the ticks got, the wheel commands [deg]"""
    r, clock, got, steer = race(**about), [0.0], [], []
    monkeypatch.setattr(worker, "perf_counter", lambda: clock[0])
    r.phase, r.k, r.go, r.heard = "driving", 0, 0.0, 0.0
    inner = r.controls

    def seen(want, *a, **k):
        got.append((want.steer, want.throttle, want.brake))
        z = inner(want, *a, **k)
        steer.append(math.degrees(z[0]))
        return z

    r.controls = seen
    seen.reverse = False
    arrive, there = [], -1.0
    for n, (t, i) in enumerate(messages):
        there = max(there, t + latency())  # a connection keeps the order
        arrive.append((there, dict(attempt=r.id, seq=n + 1, steer=i[0], throttle=i[1], brake=i[2], gear="F", keys="stb")))
    for k in range(ticks):
        while arrive and arrive[0][0] <= k * DT_MS:
            t, m = arrive.pop(0)
            clock[0] = t / 1000
            r.input(m)
        clock[0] = k * DT_MS / 1000
        r.tick()
    return got, steer


@pytest.mark.parametrize("ms", PRESSES)
def test_a_press_lasts_as_long_at_every_frame_rate(ms, monkeypatch):
    commands = []
    for fps in FPS:
        for offset in OFFSETS:
            for phase in (0.0, 3.7):
                down = 100 + offset
                got, steer = played(page([(down, (1.0, 0.0, 0.0)), (down + ms, (0.0, 0.0, 0.0))], fps, 500, phase), 45, monkeypatch, lambda: 3.0, keyboard=PRESETS["smooth"])
                assert sum(g[0] == 1.0 for g in got) == ms // 10, (fps, offset, phase)
                commands.append(max(steer))
    assert max(commands) - min(commands) < 0.05  # [deg] the car has rolled on a little: that is all


def test_a_late_connection_moves_a_press_and_adds_nothing(monkeypatch):
    g = np.random.default_rng(4)
    for n in range(40):
        down, up = 100 + 10 * g.random(), 150 + 40 * g.random()
        messages, delays = page([(down, (1.0, 0.0, 0.0)), (up, (0.0, 0.0, 0.0))], FPS[n % 6], 400), []
        there = -1.0
        arrivals = []
        for t, _ in messages:
            delays.append(float(g.exponential(12)))
            there = max(there, t + delays[-1])
            arrivals.append(there)
        a = arrivals[next(i for i, m in enumerate(messages) if m[1][0] == 1.0)]
        b = arrivals[next(i for i, m in enumerate(messages) if m[0] == up)]
        waiting = iter(delays)
        got, _ = played(messages, 60, monkeypatch, lambda waiting=waiting: next(waiting))
        ticks = math.floor(b / 10) - math.floor(a / 10)
        assert sum(x[0] == 1.0 for x in got) == max(1, ticks)  # both in one tick: a tap


def key(steer=0.0, throttle=0.0, brake=0.0):
    return Intent(float(steer), float(throttle), float(brake), False, "stb")


def test_what_counts_within_one_tick():
    def steer(held, *then):
        return strongest([key(s) for s in then], key(held)).steer

    assert steer(1, 1, 1, 0) == 0  # repeats of a held key, then its release
    assert steer(1, 0) == 0
    assert steer(0, 1, 0) == 1  # a tap
    assert steer(0, 1, 1, 0) == 1
    assert steer(1, 1, 0, 1, 0) == 1  # let go, tapped again
    assert steer(1, 0, -1) == -1  # to the other side
    assert steer(1, 1, 0, -1, 0) == -1  # a tap to the other side
    assert steer(1, 0, 1) == 1
    assert steer(-1, -1, -1) == -1
    z = strongest([key(1, 1, 0), key(1, 0, 0), key(0, 0, 1)], key(1, 1, 0))
    assert (z.steer, z.throttle, z.brake) == (0, 0, 1)  # each for itself
    assert strongest([Intent(1.0)], key(1)).keys == ""  # the stick has taken over, at the same angle


def test_drumming_left_and_right(monkeypatch):
    for fps in FPS:
        changes, t = [], 103.0
        for n in range(12):
            changes.append((t, ((-1.0) ** n, 1.0, 0.0)))
            t += 30
        changes.append((t, (0.0, 1.0, 0.0)))
        got, _ = played(page(changes, fps, 600), 55, monkeypatch)
        assert [g[0] for g in got[11:49]] == [(-1.0) ** (k // 3) for k in range(36)] + [0.0, 0.0]


# ---------------------------------------------------------------- the other side
def ramped(keyboard, keys, v=8.0, handling="simcade"):
    c = Controls(handling, 9.51, 1.0, 0.33, keyboard=keyboard)
    return np.array([c(key(k), v, 0.0)[0] for k in keys])


@pytest.mark.parametrize("handling", ["simcade", "simulation"])
@pytest.mark.parametrize("progressive", [False, True])
def test_a_press_after_the_other_side_is_never_more_than_one_from_rest(handling, progressive):
    for s in (0.2, 0.6, 1.0, 1.5, 2.0):
        for r in (0.5, 1.0, 1.4, 2.0):
            if handling == "simcade" and s == r == 1.0 and not progressive:
                continue  # Standard keeps what it did
            k = Keyboard("custom", s, r, progressive=progressive)
            for v in (2.0, 8.0, 12.0):
                for before in (1, 3, 5, 9, 40):
                    for ms in (3, 5, 10):
                        alone, after = ramped(k, [-1] * ms, v, handling).min(), ramped(k, [1] * before + [-1] * ms, v, handling).min()
                        assert after >= alone - 1e-5, (s, r, v, before, ms)


def test_the_way_back_to_the_middle_is_as_quick_as_ever():
    for progressive in (False, True):
        k = Keyboard("custom", 0.2, 2.0, progressive=progressive)
        turned = ramped(k, [1] * 200 + [-1] * 20, 8.0)[200:]
        there = ramped(STANDARD, [1] * 200 + [-1] * 20, 8.0)[200:]
        assert np.argmax(turned <= 0) <= np.argmax(there <= 0)


# ---------------------------------------------------------------- pause
@pytest.mark.parametrize("mode", [OFF, COACH, STEERING])
@pytest.mark.parametrize("why", ["asked", "focus", "device"])
def test_a_held_throttle_builds_up_again_after_a_pause(mode, why):
    r = race(PRESETS["smooth"], mode=mode)

    def go(want, n=1):
        out = []
        for _ in range(n):
            r.held = want
            r.tick()
            out.append(r.controls.throttle)
        return out

    fresh = go(key(0, 1), 60)
    assert fresh[0] == pytest.approx(0.032) and fresh[-1] > 0.5
    state, gear, steer = r.attempt.vehicle.state.copy(), r.controls.reverse, r.controls.steer
    r.suspend(why)
    r.resume()
    assert (r.attempt.vehicle.state == state).all() and (r.controls.reverse, r.controls.steer) == (gear, steer)
    assert go(key(0, 1), 5) == pytest.approx(fresh[:5])
    r.suspend(why)
    r.resume()
    assert go(key(), 3) == [0, 0, 0]  # let go during the pause


def test_a_restart_begins_with_nothing_and_a_trigger_is_where_it_is():
    r = race(PRESETS["smooth"])
    for _ in range(60):
        r.held = key(1, 1)
        r.tick()
    r.restart("again")
    r.phase = "driving"
    assert (r.controls.throttle, r.controls.held, r.held) == (0, 0, None)
    trigger, c = Intent(0.0, 0.7), r.controls
    for _ in range(60):
        c(trigger, 5.0, 0.0)
    c.let_go()
    c(trigger, 5.0, 0.0)
    assert c.throttle == pytest.approx(0.7)
    pressed = race(PRESETS["smooth"], mode=SPEED)
    pressed.held = key(0, 1)
    pressed.tick()
    assert pressed.controls.throttle == 0  # the pedals are the AI's
