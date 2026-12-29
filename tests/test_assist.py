"""Driving help: who holds what, what happens when things go wrong, and that Off and the Coach change nothing."""

import json
import math
import statistics
import time

import numpy as np
import pytest

from backend.adapters.pilot import lines
from backend.assist import advisor
from backend.assist.advisor import BRAKE, EVERY, Advisor, Plan
from backend.assist.assistant import AI, COACH, FINE, MODES, OFF, SPEED, STEERING, YOU, Assistant, Help
from backend.race.attempt import Attempt
from backend.race.course import load
from backend.race.event import Event, key
from backend.race.recording import COLUMNS
from backend.simulation import controls as controls_module
from backend.simulation.controls import Controls, Intent
from backend.simulation.surfaces import GRASS, GRAVEL
from backend.simulation.worker import Race
from tools.players import KINDS, Feet, Follower, Steerer, ride

STEER, ACCEL = COLUMNS.index("cmd_steer"), COLUMNS.index("cmd_accel")
HANDLING = ("simcade", "simulation")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CAR_GAME_HOME", str(tmp_path))


def race(mode=OFF, handling="simcade", pace=0.6, sent=None, **order):
    """A race as the worker makes it, at GO, without its clock: ``step`` runs one tick with these controls."""
    r = Race(dict(dict(attempt="p", mode="practice", track="Austin", direction="forward", grip=1.0, handling=handling, power=0.5, assist=dict(mode=mode, pace=pace)), **order),
             (sent if sent is not None else []).append)
    r.start(0.0)
    return r


def step(r, want: Intent, n=1):
    for _ in range(n):
        if r.phase in ("ended", "suspended"):
            return
        r.held = want
        r.tick()


def put(r, *, speed=0.0, turned=0.0, offset=0.0, slip=0.0, yaw_rate=0.0, s=180.0):
    """The car somewhere else: ``s`` metres after the start, ``offset`` left of the middle, ``turned`` against the road. From 172 to 190 m there are walls on both sides."""
    a, c = r.attempt, r.attempt.course
    i = int(c.center.idx(c.s0 + s))
    x, y = c.points[i] + offset * c.normal[i]
    yaw = float(c.center.psi[i]) + turned
    a.vehicle.reset((float(x), float(y), 0.0, speed, yaw, yaw_rate, slip))
    a.timer.i, a.timer.offset = i, offset
    a.under = a.course.under(x, y, math.cos(yaw), math.sin(yaw))
    a.tires_in = int(a.course.geometry.check(float(x), float(y), yaw, 0.0)[2].sum())
    r.assistant.advisor.reset()


def table(r):
    return r.attempt.recording.table


def somebody(seed, ticks=1500):
    """Inputs of a player who does all kinds of things, but stays slow enough to last a while."""
    g, out = np.random.default_rng(seed), []
    while len(out) < ticks:
        i = Intent(float(g.choice([-1, 0, 0, 1])) * g.choice([1.0, g.random()]), float(g.random() < 0.4) * g.choice([1.0, g.random()]), float(g.random() < 0.25), bool(g.random() < 0.05))
        out += [i] * int(g.integers(3, 40))
    return out[:ticks]


# ---------------------------------------------------------------- nothing changes
def test_off_is_the_game_as_it_was():
    sent = []
    r = race(OFF, sent=sent)
    assert r.assistant is None and r.guide() is None and r.described()["assist"] is None
    # the record class of every lap driven before there was any help
    assert r.described()["record_class"] == key(dict(event=r.event.key, handling="simcade", controls=controls_module.VERSION))
    step(r, Intent(throttle=1.0), 5)
    states = [m[1] for m in sent if m[0] == "state"]
    assert len(states) == 5 and not any("assist" in s for s in states)  # tick 0 is told in the countdown, and here is none


@pytest.mark.parametrize("handling", HANDLING)
@pytest.mark.parametrize("seed", range(4))
def test_the_coach_changes_nothing(handling, seed):
    """The same inputs, tick by tick: the same car, to the last bit, as without help."""
    off, coach = race(OFF, handling), race(COACH, handling)
    for want in somebody(seed):
        step(off, want)
        step(coach, want)
        assert np.array_equal(off.attempt.vehicle.state, coach.attempt.vehicle.state)
        if off.phase == "ended":
            break
    assert off.attempt.outcome == coach.attempt.outcome and off.attempt.k == coach.attempt.k
    assert np.array_equal(table(off), table(coach))
    assert off.attempt.k > 30 and coach.assistant.advisor.k > 5 and not coach.assistant.failed


@pytest.mark.parametrize("handling", HANDLING)
@pytest.mark.parametrize("seed", range(3))
def test_the_coach_changes_nothing_in_reverse(handling, seed):
    """Stop, back up, stop, go on: with another wheel angle and other pedals every time."""
    g, off, coach = np.random.default_rng(seed), race(OFF, handling), race(COACH, handling)
    gears, steer = set(), float(g.uniform(-0.15, 0.15))  # the same on the way back undoes the turn
    for n, throttle, brake, reverse in ((250, 0.0, 1.0, False), (80, 0.8, 0.0, True), (60, 0.0, 1.0, True), (80, 0.8, 0.0, False), (60, 0.0, 1.0, True), (60, 0.8, 0.0, True)):
        want = Intent(steer if throttle else 0.0, throttle * float(g.uniform(0.5, 1.0)), brake, reverse)
        for _ in range(n):
            step(off, want)
            step(coach, want)
            assert np.array_equal(off.attempt.vehicle.state, coach.attempt.vehicle.state)
            gears.add(coach.assistant.view()["gear"])
    assert np.array_equal(table(off), table(coach)) and off.phase == coach.phase == "driving" and gears == {"F", "R"}


@pytest.mark.parametrize("handling", HANDLING)
def test_the_coach_changes_nothing_in_a_whole_lap(handling):
    """A lap by the hints, driven again without the coach from the player's inputs alone."""
    e, inputs = Event("Austin"), []

    class Keep(Follower):
        def __call__(self, a, h):
            inputs.append(super().__call__(a, h))
            return inputs[-1]

    feet, pressed = Feet(late=15), []
    a, _ = ride(e, Help(COACH, 0.6), handling, Keep(keys=False), lambda a, h: pressed.append(feet(a, h)) or pressed[-1])
    b, _ = ride(e, None, handling, lambda a, h: inputs[a.k], lambda a, h: pressed[a.k])
    assert (a.outcome, a.valid) == ("finished", True) and a.lap_time < 100
    assert np.array_equal(a.recording.table, b.recording.table)


# ---------------------------------------------------------------- who holds what
@pytest.mark.parametrize("handling", HANDLING)
def test_auto_speed_has_the_pedals_and_the_player_the_wheel(handling):
    keys = somebody(5, 400)
    runs = [race(SPEED, handling) for _ in range(2)]
    own = Controls(handling, runs[0].attempt.vehicle.params(1.0)["a_max"], 1.0, runs[0].controls.wheelbase)
    own.reset(float(runs[0].attempt.vehicle.state[2]))
    for want in keys:
        a = runs[0].attempt
        v, r, slip = (float(a.vehicle.state[i]) for i in (3, 5, 6))
        steer, _, _ = own(Intent(want.steer), v, slip, r)
        step(runs[0], Intent(want.steer, want.throttle))
        step(runs[1], Intent(want.steer))
        if runs[0].phase == "ended":
            break
        assert table(runs[0])[-1, STEER] == pytest.approx(steer, abs=1e-9)  # exactly the player's steering, through the player's handling
    assert np.array_equal(table(runs[0]), table(runs[1]))  # the throttle belongs to the AI: pressing it changes nothing
    assert runs[0].assistant.view()["steering"] == YOU


@pytest.mark.parametrize("handling", HANDLING)
def test_the_brake_always_counts(handling):
    r = race(SPEED, handling)
    put(r, speed=3.0)
    step(r, Intent(), 30)
    assert r.attempt.vehicle.state[3] > 3.4 and r.assistant.pedals == AI  # the AI accelerates on the straight
    step(r, Intent(brake=1.0), 200)
    assert r.attempt.vehicle.state[3] < 0.05  # stopped, and stays so
    assert (table(r)[-150:, ACCEL] < 0).all()
    step(r, Intent(), 60)
    assert r.attempt.vehicle.state[3] > 0.5  # and on


@pytest.mark.parametrize("handling", HANDLING)
def test_auto_steering_has_the_wheel_and_the_player_the_pedals(handling):
    feet = [Intent(0.0, float(k // 40 % 2), float(k // 40 % 4 == 2)) for k in range(400)]
    runs = [race(STEERING, handling) for _ in range(3)]
    own = Controls(handling, runs[0].attempt.vehicle.params(1.0)["a_max"], 1.0, runs[0].controls.wheelbase)
    own.reset(float(runs[0].attempt.vehicle.state[2]))
    for want in feet:
        x = runs[0].attempt.vehicle.state.copy()
        for r, steer in zip(runs, (0.0, 1.0, -1.0)):
            step(r, Intent(steer, want.throttle, want.brake))
        _, accel, _ = own(want, float(x[3]), float(x[6]), float(x[5]), wheel=runs[0].assistant.wheel)
        assert table(runs[0])[-1, ACCEL] == accel  # exactly the player's pedals, through the player's handling
    assert np.array_equal(table(runs[0]), table(runs[1])) and np.array_equal(table(runs[0]), table(runs[2]))
    assert (runs[0].assistant.steering, runs[0].assistant.pedals) == (AI, YOU)
    assert abs(table(runs[0])[:, STEER]).max() <= 0.4189


@pytest.mark.parametrize("mode", [SPEED, STEERING, COACH])
def test_reverse_is_always_the_players(mode):
    r = race(mode)
    put(r)
    x0 = r.attempt.vehicle.state.copy()
    step(r, Intent(throttle=1.0, reverse=True), 100)
    x = r.attempt.vehicle.state
    back = (x[0] - x0[0]) * math.cos(x0[4]) + (x[1] - x0[1]) * math.sin(x0[4])
    assert back < -0.8 and r.assistant.pedals == YOU and r.assistant.view()["gear"] == "R"  # a good metre backwards
    step(r, Intent(), 1)
    assert r.assistant.view()["gear"] == ("R" if x[3] > 0.6 else "F")  # asked for forwards while it rolls: the gear waits, and so does the AI
    step(r, Intent(brake=1.0, reverse=True), 100)
    step(r, Intent(), 5 + FINE + EVERY)
    assert r.assistant.pedals == (AI if mode == SPEED else YOU) and r.assistant.view()["gear"] == "F"  # forwards again: the AI goes on


def stand_in_reverse(r, ticks):
    put(r)
    step(r, Intent(brake=1.0, reverse=True), ticks)
    assert r.controls.reverse and r.assistant.pedals == YOU


def until_the_ai_drives(r, want=None, most=200):
    """-> ticks in which the car was in forward gear, one after the other, and the pedals still the player's"""
    n = 0
    for _ in range(most):
        step(r, want or Intent())
        if r.assistant.pedals == AI:
            return n
        n = 0 if r.controls.reverse else n + 1
    raise AssertionError("the AI never took the pedals back")


@pytest.mark.parametrize("handling", HANDLING)
@pytest.mark.parametrize("ticks", [1, 5, 19, 20, 21, 60, 300])
def test_however_long_it_stood_in_reverse_the_ai_waits(handling, ticks):
    r = race(SPEED, handling)
    stand_in_reverse(r, ticks)
    assert until_the_ai_drives(r) == FINE  # 0.2 s in forward gear
    assert (table(r)[-FINE - 1:-1, ACCEL] <= 0).all()  # until then nothing accelerates the car


def test_every_interruption_starts_the_wait_again():
    r = race(SPEED)
    stand_in_reverse(r, 60)
    step(r, Intent(), FINE - 2)
    step(r, Intent(reverse=True))  # changed their mind for a moment
    assert until_the_ai_drives(r) == FINE
    step(r, Intent(), 100)
    assert r.attempt.vehicle.state[3] > 1.0 and r.assistant.pedals == AI
    step(r, Intent(reverse=True))  # at speed the gear stays forward, but the pedals are the player's
    assert not r.controls.reverse and r.assistant.pedals == YOU
    assert until_the_ai_drives(r) == FINE - 1  # the tick of the request was in forward gear, too
    stand_in_reverse(r, 60)
    step(r, Intent(), FINE - 5)
    r.attempt.vehicle.state[3], r.attempt.vehicle.state[6] = 0.5, math.pi  # it rolls backwards in forward gear
    step(r, Intent())
    assert r.assistant.fine == 0 and r.assistant.pedals == YOU


def test_backing_up_and_going_on_waits_too():
    r = race(SPEED)
    put(r)
    step(r, Intent(throttle=1.0, reverse=True), 80)
    n = until_the_ai_drives(r, Intent(brake=1.0))  # forwards is asked for while it still rolls back
    v = r.attempt.vehicle.state
    assert n >= FINE and v[3] * math.cos(v[6]) > -0.06
    step(r, Intent(brake=1.0), 40)
    assert v[3] < 0.05 or r.attempt.vehicle.state[3] < 0.05  # the player's brake still counts
    step(r, Intent(), 60)
    assert r.attempt.vehicle.state[3] > 0.5


@pytest.mark.parametrize("mode", MODES)
def test_the_state_tells_the_gear_that_is_in(mode):
    """And not the one asked for. In every mode, also without assistance."""
    sent = []
    r = race(mode, sent=sent)

    def gear(want, n=1):
        step(r, want, n)
        return json.loads([m for m in sent if m[0] == "state"][-1][1])["gear"]

    assert gear(Intent()) == "F"
    assert gear(Intent(brake=1.0, reverse=True), 10) == "F" and r.attempt.vehicle.state[3] > 5.0  # asked for at speed
    assert gear(Intent(brake=1.0, reverse=True), 240) == "R"
    assert gear(Intent(throttle=1.0, reverse=True), 60) == "R" and r.attempt.vehicle.state[3] > 0.8
    assert gear(Intent(brake=1.0)) == "R"  # asked for forwards while it rolls back
    assert gear(Intent(brake=1.0), 100) == "F"
    assert gear(Intent(brake=1.0, reverse=True), 5) == "R"
    r.restart("again")
    r.k = 0
    assert gear(Intent()) == "F"


def test_a_restart_forgets_the_wait_and_the_failure():
    r = race(SPEED)
    stand_in_reverse(r, 60)
    step(r, Intent(), 10)
    r.assistant.failed, r.assistant.accel = "broken", 2.0
    r.restart("again")
    h = r.assistant
    assert (h.fine, h.failed, h.accel, h.wheel, h.steering, h.pedals) == (0, None, 0.0, None, YOU, AI) and not r.controls.reverse and h.view()["state"] != "failed"
    r.k = 0
    step(r, Intent())
    assert h.pedals == AI  # at the start there is nothing to wait for


@pytest.mark.parametrize("mode", [SPEED, STEERING, COACH])
def test_a_restart_and_a_pause_leave_nobody_in_the_wrong_seat(mode):
    r = race(mode)
    at_start = (r.assistant.steering, r.assistant.pedals)
    put(r)
    step(r, Intent(throttle=1.0, reverse=True), 60)
    held = (r.assistant.steering, r.assistant.pedals, r.assistant.view()["gear"])
    assert held[1:] == (YOU, "R")
    r.suspend("asked")
    r.resume()
    assert (r.assistant.steering, r.assistant.pedals, r.assistant.view()["gear"]) == held  # a pause changes nothing
    r.restart("again")
    assert (r.assistant.steering, r.assistant.pedals, r.assistant.view()["gear"]) == (*at_start, "F") and r.ranked and not r.pending
    r.k, r.held = 0, None
    step(r, Intent(), 10)
    assert (r.assistant.steering, r.assistant.pedals) == at_start and not r.controls.reverse


# ---------------------------------------------------------------- spins, grass, standing across the road
@pytest.mark.parametrize("handling", HANDLING)
@pytest.mark.parametrize("turned, place, ends", [(-0.4, 180.0, "blocked"), (1.5, 180.0, "blocked"), (-0.9, 180.0, "driving"), (-0.6, 130.0, "off")])
def test_in_a_spin_the_ai_brakes(handling, turned, place, ends):
    """Nobody steers. The car goes on slowly where it can, and otherwise it stands and the player has the pedals."""
    r = race(SPEED, handling)
    put(r, speed=3.0, slip=1.2, yaw_rate=9.0, turned=turned, s=place)
    step(r, Intent(), EVERY + 5)
    assert r.assistant.view()["state"] == "spin" and table(r)[-1, ACCEL] < -4.0
    step(r, Intent(), 250)
    state, v = r.assistant.advisor.advice.state, r.attempt.vehicle.state[3]
    assert r.phase == "driving" and state == ends
    assert (r.assistant.pedals == YOU and v < 0.05) if state in ("lost", "blocked") else (r.assistant.pedals == AI and v > 0.5), v


def turn_round(r, most=4000):
    """Forwards and backwards with keys, as a person would do it on a narrow road, until the car looks along it. -> how often it changed gear"""
    reverse, gears = False, 0
    for _ in range(most):
        z, a = r.assistant.advisor.advice, r.attempt
        if abs(z.heading) < 0.4 or r.phase != "driving":
            break
        way, across = math.sin(z.heading) * (-1 if reverse else 1), a.timer.offset
        if across * way > 0 and abs(across) > 0.25 and r.controls.reverse == reverse:
            reverse, gears = not reverse, gears + 1
        side = -math.copysign(1.0, z.heading) * (-1 if reverse else 1)
        slow = a.vehicle.state[3] < 0.6
        step(r, Intent(side, 0.6 if slow and r.controls.reverse == reverse else 0.0, float(r.controls.reverse != reverse), reverse))
    return gears


@pytest.mark.parametrize("mode", [SPEED, STEERING, COACH])
@pytest.mark.parametrize("turned", [2.0, -2.0, 3.1])
def test_a_car_that_looks_the_wrong_way_is_the_players(mode, turned):
    r = race(mode)
    put(r, turned=turned)
    step(r, Intent(), 100)
    assert r.assistant.pedals == YOU and r.assistant.view()["state"] == "lost" and r.attempt.vehicle.state[3] < 0.1
    assert 1 <= turn_round(r) < 12 and r.phase == "driving", r.attempt.outcome
    step(r, Intent(brake=1.0), 60)
    step(r, Intent(), FINE + 2 * EVERY)
    assert r.assistant.view()["state"] in ("driving", "blocked") and r.assistant.steering == (AI if mode == STEERING else YOU)
    assert r.assistant.pedals == (AI if mode == SPEED and r.assistant.view()["state"] == "driving" else YOU)


@pytest.mark.parametrize("turned", [0.5, 0.8, 1.1, -0.5, -0.8, -1.1])
@pytest.mark.parametrize("speed", [0.0, 2.0])
def test_the_ai_does_not_creep_into_a_wall(speed, turned):
    """Nobody steers, and the car points at a wall. The AI stops, says so, and gives the pedals back. Backwards the player gets away."""
    r = race(SPEED)
    put(r, turned=turned, speed=speed, offset=-0.3 * math.copysign(1, turned))
    step(r, Intent(), 500)
    assert r.phase == "driving", r.attempt.outcome
    assert (r.assistant.view()["state"], r.assistant.pedals) == ("blocked", YOU) and r.attempt.vehicle.state[3] < 0.05
    for _ in range(300):
        if abs(r.assistant.advisor.advice.heading) < 0.2:
            break
        step(r, Intent(math.copysign(1.0, turned), 0.4 * (r.attempt.vehicle.state[3] < 0.6), 0.0, True))
    step(r, Intent(brake=1.0), 60)
    step(r, Intent(), FINE + 2 * EVERY)
    assert (r.phase, r.assistant.view()["state"], r.assistant.pedals) == ("driving", "driving", AI)


BESIDE = [(GRASS, 130.0, 2.0), (GRASS, 130.0, -2.0), (GRAVEL, 52.0, -2.6)]


@pytest.mark.parametrize("mode, ground, station, off", [(m, *p) for m in (SPEED, STEERING) for p in BESIDE] + [(STEERING, GRAVEL, 54.0, -2.6)])  # at 56 m a wall begins
def test_back_to_the_road(mode, ground, station, off):
    """Beside the road, looking along it: slowly back, and on. Gravel takes 3 m/s^2, more than the AI would use on the road at this pace."""
    e = Event("Austin")
    a = Attempt(load("Austin"), e)
    line = lines.track_of("Austin", "forward", "L2").ref
    c = Controls("simcade", 9.51, 1.0, 0.33)
    h = Assistant.at(e, Help(mode, 0.6), c)
    i = int(a.course.center.idx(a.course.s0 + station))
    x, y = a.course.points[i] + off * a.course.normal[i]
    a.vehicle.reset((float(x), float(y), 0.0, 1.0, float(a.course.center.psi[i]), 0.0, 0.0))
    a.timer.i, a.timer.offset = i, off
    a.under = a.course.under(x, y, math.cos(a.vehicle.state[4]), math.sin(a.vehicle.state[4]))
    a.tires_in = 0
    assert a.under == [ground] * 4
    steer, feet = Steerer(line, **KINDS["normal"]), Feet()
    fastest = 0.0
    for _ in range(1200):
        s = steer(a, h) if mode == SPEED else 0.0
        throttle, brake = feet(a, h) if mode == STEERING else (0.0, 0.0)
        a.tick(*h.drive(Intent(s, throttle, brake), a))
        if a.tires_in == 0:
            fastest = max(fastest, float(a.vehicle.state[3]))
        assert a.outcome is None, a.outcome
        if a.tires_in == 4 and abs(h.advisor.advice.offset) < 0.4:
            break
    assert a.tires_in == 4 and fastest < 3.6


def test_beside_a_wall_is_not_in_front_of_it():
    """Back from the gravel, the car stands along the wall and points to the middle of the road. The AI goes on, and nobody has to back up."""
    r = race(SPEED)
    put(r, s=55.8, offset=-0.77, turned=0.35)
    step(r, Intent(), EVERY + 1)
    assert (r.assistant.view()["state"], r.assistant.pedals) == ("driving", AI)
    step(r, Intent(), 100)
    assert r.phase == "driving" and r.attempt.vehicle.state[3] > 0.5


@pytest.mark.parametrize("mode", [SPEED, STEERING])
def test_a_wall_begins_on_the_way_back(mode):
    """No way forward: the car stops in front of the wall. The player backs up a little, and then it gets back to the road."""
    r = race(mode)
    put(r, s=55.0, offset=-2.6, speed=1.0)
    a, h = r.attempt, r.assistant
    steer, feet, backed = Follower(), Feet(), 0
    for _ in range(3000):
        if a.tires_in == 4 and abs(h.advisor.advice.offset) < 0.4:
            break
        if h.advisor.advice.state == "blocked" and a.vehicle.state[3] < 0.05:
            backed, x, y = backed + 1, *a.vehicle.state[:2]
            while math.dist((x, y), a.vehicle.state[:2]) < 1.5 and r.phase == "driving":
                step(r, Intent(0.0, 0.5 * (a.vehicle.state[3] < 0.8), 0.0, True))
            step(r, Intent(brake=1.0), 60)
        step(r, Intent(steer(a, h), 0.0, 0.0) if mode == SPEED else Intent(0.0, *feet(a, h)))
        assert r.phase == "driving", a.outcome
    assert a.tires_in == 4 and 1 <= backed <= 2


@pytest.mark.parametrize("turned", [1.8, -1.8, 2.5, -2.5, 3.1])
def test_turned_round_with_the_pedals_alone(turned):
    """The AI has the wheel, and the player does no more than the display says: go, or back up in front of a wall."""
    r = race(STEERING)
    put(r, turned=turned)
    a, h, gears, reverse = r.attempt, r.assistant, 0, False
    for _ in range(3000):
        z = h.advisor.advice
        if abs(z.heading) < 0.4:
            break
        if (z.state == "blocked") != reverse and a.vehicle.state[3] < 0.05:
            reverse, gears = not reverse, gears + 1
        go = a.vehicle.state[3] < 0.8 and (z.state == "blocked") == reverse
        step(r, Intent(0.0, 0.5 * go, float(not go), reverse))
        assert r.phase == "driving", a.outcome
    assert abs(h.advisor.advice.heading) < 0.4 and gears < 12


# ---------------------------------------------------------------- the help itself fails
@pytest.mark.parametrize("broken", ["raises", "nan"])
@pytest.mark.parametrize("mode", [SPEED, STEERING, COACH])
def test_a_failure_gives_the_player_everything(mode, broken, monkeypatch):
    sent = []
    r = race(mode, sent=sent)
    step(r, Intent(throttle=0.5), 20)
    good = Advisor.update

    def bad(self, *a, **k):
        if broken == "raises":
            raise RuntimeError("no idea")
        z = good(self, *a, **k)
        z.steer = z.accel = math.nan
        return z

    monkeypatch.setattr(Advisor, "update", bad)
    step(r, Intent(throttle=0.5), EVERY + 1)
    assert (r.assistant.steering, r.assistant.pedals) == (YOU, YOU) and r.assistant.view()["state"] == "failed"
    assert np.isfinite(r.attempt.vehicle.state).all() and np.isfinite(table(r)).all()
    assert r.described()["assist"]["failed"]
    told = [m[1] for m in sent if m[0] == "event" and m[1]["event"] == "suspended"]
    if mode == COACH:  # it held nothing: only the advice ends
        assert not told and r.phase == "driving"
    else:  # a moment to take over
        assert [e["reason"] for e in told] == ["assist"] and r.phase == "suspended"
        r.phase = "driving"
    own = Controls("simcade", r.attempt.vehicle.params(1.0)["a_max"], 1.0, r.controls.wheelbase)
    own.steer, own.throttle = r.controls.steer, r.controls.throttle
    for want in somebody(3, 60):
        x = r.attempt.vehicle.state
        should = own(want, float(x[3]), float(x[6]), float(x[5]))
        step(r, want)
        assert tuple(table(r)[-1, [STEER, ACCEL]]) == should[:2]
        if r.phase == "ended":
            break
    monkeypatch.undo()
    r.start(0.0)  # retry: the help tries again
    step(r, Intent(throttle=0.5), EVERY + 1)
    assert not r.assistant.failed and AI in (r.assistant.steering, r.assistant.pedals, AI if mode == COACH else None)


# ---------------------------------------------------------------- does it help?
@pytest.mark.parametrize("handling", HANDLING)
@pytest.mark.parametrize("mode", [SPEED, STEERING, COACH])
def test_whoever_does_their_part_gets_round(mode, handling):
    e, line = Event("Austin"), lines.track_of("Austin", "forward", "L2").ref
    if mode == SPEED:  # keys in Simcade, a stick in Simulation
        steer, pedals = Steerer(line, keys=handling == "simcade", **KINDS["normal"]), None
    elif mode == STEERING:
        steer, pedals = None, Feet()
    else:
        steer, pedals = Follower(keys=False), Feet(late=15)
    a, h = ride(e, Help(mode, 0.6), handling, steer, pedals, 200.0)
    assert (a.outcome, a.valid) == ("finished", True), (a.outcome, a.timer.progress)
    assert 0.9 < a.lap_time / h.advisor.plan.lap_time < (1.25 if mode == SPEED else 1.15)  # the AI on the pedals waits for whoever steers


def test_too_fast_is_still_too_fast():
    """The AI steers as well as it can. Who never lifts, or drives a third faster than advised, does not get round cleanly."""
    e = Event("Austin")
    flat, _ = ride(e, Help(STEERING, 1.0), "simcade", None, lambda a, h: (1.0, 0.0), 60.0)
    fast, _ = ride(e, Help(STEERING, 1.0), "simulation", None, Feet(over=1.35), 60.0)
    for a in (flat, fast):
        assert not (a.outcome == "finished" and a.valid)
    assert abs(fast.recording.table[:, COLUMNS.index("slip")]).max() > 0.5  # a real slide


@pytest.mark.parametrize("pace", [0.5, 0.75, 1.0])
def test_the_pace_is_the_pace(pace):
    """With perfect hands on the wheel, the AI on the pedals drives the planned lap."""
    hands = lambda a, h: h.advisor.advice.steer / 0.4189
    a, h = ride(Event("Austin"), Help(SPEED, pace), "simulation", hands, None, 140.0)
    assert (a.outcome, a.valid) == ("finished", True) and a.lap_time == pytest.approx(h.advisor.plan.lap_time, rel=0.05)
    assert a.recording.table[300:, COLUMNS.index("speed")].max() < 12.0 * pace * 1.03


# ---------------------------------------------------------------- calm, and quick
@pytest.mark.parametrize("handling", HANDLING)
def test_the_advice_is_calm(handling):
    """No flicker: the pedal advice stands for 0.3 s unless it says brake, the wheel and the hint do not swing, the line keeps its colours."""
    changes, hints, wheel, flips, before, last = [], [], [], 0, {}, [None, 0]

    def watch(a, h):
        nonlocal flips, before
        if a.k % EVERY:
            return
        z, plan = h.advisor.advice, h.advisor.plan
        if z.action != last[0]:
            changes.append((a.k - last[1], z.action))
            last[:] = z.action, a.k
        hints.append(z.hint)
        wheel.append(h.wheel)
        near = {j: c for j, c in h.advisor.labels.items() if (j * plan.step - z.s) % plan.length < 15}
        flips += sum(c != before.get(j, c) for j, c in near.items())
        before = near

    a, h = ride(Event("Austin"), Help(STEERING, 0.6), handling, None, Feet(), 150.0, watch=watch)
    assert a.outcome == "finished" and a.valid
    assert all(n >= advisor.STAND * EVERY for n, action in changes[2:] if action != BRAKE)
    assert len(changes) / a.t < 2.0 and flips / a.t < 6.0

    def swings(x, least):
        d = np.diff(x)
        return int(((d[1:] * d[:-1] < 0) & (abs(d[1:]) > least) & (abs(d[:-1]) > least)).sum()) / a.t

    assert swings(wheel, 0.03) < 1.0 and swings(hints, 0.02) < 1.0


def test_after_a_close_moment_the_ai_is_in_no_hurry():
    """The car points at an edge for a moment. The speed falls at once and then rises by 6 m/s^2, the more to catch up the slower the pace."""
    c, lowest = load("Austin"), []
    i = int(c.center.idx(c.s0 + 20.0))
    (x, y), yaw = c.points[i], float(c.center.psi[i])
    for pace in (0.5, 0.8):
        a, v = Advisor(Plan("Austin", "forward", 1.0, pace), pedals=True), 12.0 * pace

        def look(turned, a=a, v=v):
            return a.update([float(x), float(y), 0.0, v, yaw + turned, 0.0, 0.0], [0] * 4, 4, (i, 0.0)).speed

        free, close, after = look(0.0), look(0.4), [look(0.0) for _ in range(40)]
        assert close < 0.5 * free and after[0] == pytest.approx(pace * v + 0.3) and after[-1] == free
        assert max(np.diff(after)) < 0.3 + 1e-9
        lowest.append(after[0] / free)
    assert lowest[0] < lowest[1]


def test_advice_depends_on_the_place_and_not_on_the_time():
    """The same car at the same place gets the same advice, whenever it comes, and whatever was raced against."""
    plan = Plan("Austin", "forward", 1.0, 0.8)
    line = plan.ref
    x, y, yaw = line.pose_at(200.0)
    state = (float(x), float(y), 0.0, 5.0, float(yaw), 0.0, 0.0)
    i = int(np.argmin(np.hypot(plan.center.x - x, plan.center.y - y)))
    first, later = Advisor(plan), Advisor(plan)
    z = first.update(state, [0] * 4, 4, (i, 0.0))
    for s in (20.0, 60.0, 100.0):
        px, py, p = line.pose_at(s)
        later.update((float(px), float(py), 0.0, 3.0, float(p), 0.0, 0.0), [0] * 4, 4, (int(np.argmin(np.hypot(plan.center.x - px, plan.center.y - py))), 0.0))
    later.labels, later.hint = {}, 0.0  # only the smoothing remembers
    w = later.update(state, [0] * 4, 4, (i, 0.0))
    assert (w.speed, w.accel, w.steer, w.hint, w.zones, w.brake_in) == (z.speed, z.accel, z.steer, z.hint, z.zones, z.brake_in)
    assert z.corner == w.corner and 0 < z.corner_in < plan.length


def test_twenty_times_a_second_costs_almost_nothing():
    e = Event("Austin")
    a, h = Attempt(load("Austin"), e), Assistant.at(e, Help(STEERING, 0.6), Controls("simcade", 9.51, 1.0, 0.33))
    feet, took = Feet(), []
    for _ in range(3000):
        if a.k % EVERY == 0:
            t = time.perf_counter()
            h.look(a)
            took.append(time.perf_counter() - t)
        throttle, brake = feet(a, h)
        a.tick(*h.drive(Intent(0.0, throttle, brake), a))
    assert a.outcome is None and statistics.median(took) < 0.002  # [s], of 10 ms: no simulation has to wait for it


# ---------------------------------------------------------------- choices, plans and records
def test_choices_are_checked():
    assert Help(SPEED, 0.5, ("cues", "line")).described() == dict(mode=SPEED, pace=0.5, guides=["line", "cues"], line=advisor.LINE, version=advisor.VERSION)
    for bad in (dict(mode="magic"), dict(mode=SPEED, pace=0.4), dict(mode=SPEED, pace=1.1), dict(mode=SPEED, pace=math.nan)):
        with pytest.raises(ValueError):
            Help(**bad)


def test_every_kind_of_help_has_its_own_records():
    e = Event("Austin")
    classes = {(m, h): e.record_class(h, Help(m, 0.6).identity() if m != OFF else None) for m in MODES for h in HANDLING}
    assert len(set(classes.values())) == len(classes)
    r = {p: race(SPEED, pace=p).described() for p in (0.5, 0.9)}
    assert len({r[0.5]["record_class"], r[0.9]["record_class"], classes[SPEED, "simcade"]}) == 3  # the AI drives the pace: every pace has its own
    for m in (STEERING, COACH):  # there the player drives, and the pace is only advice. These are the classes the laps had before Auto Speed was split
        assert {e.record_class("simcade", Help(m, p).identity()) for p in (0.5, 0.9)} == {key(dict(event=e.key, handling="simcade", controls=controls_module.VERSION, assist=dict(mode=m, version=advisor.VERSION)))}
    assert r[0.9]["assist"] == dict(mode=SPEED, pace=0.9, guides=list(Help().guides), line=advisor.LINE, version=advisor.VERSION, failed=None)


@pytest.mark.parametrize("track", lines.tracks())
def test_there_is_a_plan_for_every_track(track):
    if not lines.installed(track):
        pytest.skip("map not installed")
    for direction in lines.DIRECTIONS:
        slow, fast = (Plan(track, direction, 1.0, p) for p in (0.5, 1.0))
        assert 1.6 < slow.lap_time / fast.lap_time < 2.4 and min(slow.v) > 1.0 and max(fast.v) <= 12.001
        assert (np.array(slow.v) <= np.array(fast.v) + 1e-6).all()
        assert 4 <= len(fast.corners) <= 40 and len(slow.points()["points"]) == 2 * slow.n
        for s in np.linspace(0, fast.length, 50, endpoint=False):
            c, far = fast.next_corner(float(s))
            assert 0 <= far < fast.length and (far > 0 or (s - c.s) % fast.length <= (c.end - c.s) % fast.length)
        wet = Plan(track, direction, 0.6, 1.0)
        assert wet.lap_time > 1.15 * fast.lap_time
        weak = Plan(track, direction, 1.0, 1.0, pedals=3.0)  # weaker brakes: earlier
        strong = Plan(track, direction, 1.0, 1.0, pedals=6.0)
        assert (np.array(weak.v) <= np.array(strong.v) + 1e-6).all()
