"""The process that owns the car and the clock.

One tick is always 10 ms of simulated time. The computer's clock only decides when it runs. If the computer falls behind by more than 100 ms,
the run is suspended instead of skipping or stretching time.

Messages are tuples ``(type, ...)`` on a pipe. In: prepare, start, input, restart, suspend, resume, leave, quit. Out: ready, status, prepared,
failed, state (text for the client), event, result.
"""

from __future__ import annotations

import contextlib
import gc
import json
import os
import pathlib
import traceback
from collections import deque
from time import perf_counter

import numpy as np

COUNTDOWN_S, RETRY_COUNTDOWN_S, RESUME_S = 3.0, 1.5, 1.0
BEHIND_MAX_S, STALE_INPUT_S, TICKS_PER_PASS = 0.100, 0.150, 4
NICE = -5  # when several want the processor, the simulation goes before what came with 0. Not real time: everybody else still gets their share
STALE_INPUT_S = float(os.environ.get("CAR_GAME_STALE_INPUT_MS") or STALE_INPUT_S * 1e3) / 1e3  # car-game serve is more patient: between two computers, Wi-Fi alone can be silent for 100 ms


class Race:
    """An event that is loaded, and the attempts at it."""

    def __init__(self, order: dict, send, prepared: pathlib.Path | None = None):
        """``prepared``: the course, as the builder has worked it out. The same comes out without it, only later."""
        from ..adapters.pilot import lines
        from ..paths import asset
        from ..race import course, ghosts
        from ..race import prepared as shelf
        from ..race.attempt import Attempt
        from ..race.event import Event
        from ..race.recording import ArrivalTimes, unpack
        from .controls import Controls
        from .keyboard import Keyboard
        from .vehicle import DT

        self.send, self.mode, self.handling = send, order["mode"], order["handling"]
        self.base, self.id, self.n, self.last_key = order["attempt"], order["attempt"], 0, None
        e = self.event = Event(order["track"], order["direction"], order["grip"])
        send(("status", self.id, "Loading the course"))
        if prepared:
            shelf.take(prepared)
        c = self.course = course.load(e.track, e.direction)
        course.draw(c)
        self.ghost_id, self.ghost, table = None, None, None
        o = order.get("opponent") or {}
        if spec := ghosts.driver_of(e, o):
            send(("status", self.id, f"{spec.label} is driving its lap"))
            self.ghost_id, table, self.ghost = ghosts.obtain(e, spec)
            if "level" in o:
                self.ghost = dict(self.ghost, level=o["level"], label=f"{o['level'].capitalize()}, {spec.label}")
        elif "replay" in o:
            self.ghost_id = o["replay"]
            try:
                table, self.ghost = unpack(asset("replays", self.ghost_id).read_bytes())
            except (OSError, ValueError) as err:
                raise ValueError("The recording of your best lap is missing or damaged. Delete that lap in the records, or race another opponent.") from err
            if self.ghost.get("event_key") != e.key:
                raise ValueError("that lap was driven under other conditions")
        self.arrivals = ArrivalTimes(table) if table is not None else None
        self.attempt = Attempt(c, e, endless=self.mode == "practice")
        p = self.attempt.vehicle.params(1.0)
        keyboard = Keyboard(**order.get("keyboard") or {})
        self.controls = Controls(self.handling, p["a_max"], e.grip, p["lf"] + p["lr"], order["power"], keyboard)
        self.assistant = None
        if (order.get("assist") or {}).get("mode", "off") != "off":
            from ..assist.assistant import Assistant, Help

            send(("status", self.id, "Preparing the driving help"))
            self.assistant = Assistant.at(e, Help(**order["assist"]), self.controls)
            self.assistant.reset(self.attempt)
        self.run_up = lines.run_up(e.track, e.direction, COUNTDOWN_S, DT, self.attempt.start.state[3])
        self.dt = DT
        self.input_profile = dict(device=order.get("device", ""), power=order["power"], keyboard=keyboard.described())
        self.phase = "ready"  # countdown, driving, suspended, ended
        self.ranked = True
        self.pending, self.held, self.ack, self.heard = [], None, 0, 0.0
        self.dropped = False  # the help has failed while it held the wheel or the pedals
        self.work, self.late = deque(maxlen=60_000), deque(maxlen=60_000)  # [s] per tick, of the last ten minutes

    def described(self) -> dict:
        s, help_ = self.attempt.start, self.assistant
        return dict(attempt=self.id, mode=self.mode, handling=self.handling, course=self.course.picture, ghost=self.ghost_id, ghost_meta=self.ghost, input=self.input_profile,
                    assist=dict(help_.help.described(), failed=help_.failed) if help_ else None,
                    event=dict(track=self.event.track, direction=self.event.direction, grip=self.event.grip, key=self.event.key),
                    record_class=self.event.record_class(self.handling, help_ and help_.help.identity()),
                    start=dict(x=s.state[0], y=s.state[1], yaw=s.state[4], v=s.state[3]))

    def guide(self) -> dict | None:
        """The line that the help follows, for the picture."""
        return self.assistant.advisor.plan.points() if self.assistant else None

    # ------------------------------------------------------------------ messages
    def start(self, seconds: float):
        self.attempt.reset()
        self.controls.reset(self.attempt.start.state[2])
        if self.assistant:
            self.assistant.reset(self.attempt)
        self.k = -round(seconds / self.dt)  # tick of the countdown, then of the race
        self.go = perf_counter() + 0.02 - self.k * self.dt
        self.phase, self.ranked, self.pending, self.held, self.event_seq = "countdown", True, [], None, 0
        self.ack = 0
        self.work.clear()
        self.late.clear()

    def restart(self, key: str) -> str:
        """The same key twice is one restart: the client may send it again when it hears nothing."""
        if key != self.last_key:
            self.put_away()
            self.n, self.last_key = self.n + 1, key
            self.id = f"{self.base}.{self.n}"
            self.start(RETRY_COUNTDOWN_S)
        return self.id

    def input(self, m: dict):
        from .controls import Intent

        if m.get("attempt") != self.id or m.get("seq", 0) <= self.ack:
            return
        intent, now = Intent.of(m), perf_counter()
        if self.phase != "driving" or self.due - now > self.dt:
            self.pending.clear()  # the car waits, in the countdown or after a pause: only what is held at the end of it counts
        self.pending.append(intent)
        self.ack, self.heard = m["seq"], now

    def suspend(self, why: str):
        if self.phase in ("driving", "countdown"):
            if self.phase == "countdown":  # nothing has happened yet: the start waits
                self.phase = "ready"
                return self.tell(dict(event="held", reason=why))
            self.phase, self.pending, self.held = "suspended", [], None
            if self.mode != "practice":
                self.ranked = False
                self.attempt.invalidate("suspended")
                self.flush()
            self.tell(dict(event="suspended", reason=why, tick=self.k))

    def resume(self):
        if self.phase == "suspended":
            self.controls.let_go()
            self.phase, self.go, self.heard = "driving", perf_counter() + RESUME_S - self.k * self.dt, perf_counter() + RESUME_S
            self.tell(dict(event="resumed", tick=self.k, wait=RESUME_S))
        elif self.phase == "ready":
            self.start(RETRY_COUNTDOWN_S)

    # ------------------------------------------------------------------ the clock
    @property
    def due(self) -> float | None:
        """When the next tick has to run."""
        return self.go + self.k * self.dt if self.phase in ("countdown", "driving") else None

    def turn(self):
        """All ticks that are due, but not more than four."""
        for _ in range(TICKS_PER_PASS):
            due, now = self.due, perf_counter()
            if due is None or now < due:
                return
            if now - due > BEHIND_MAX_S:
                return self.suspend("late")
            if self.phase == "driving" and now - self.heard > STALE_INPUT_S:
                return self.suspend("no_input")
            self.late.append(now - due)
            self.tick()
            self.work.append(perf_counter() - now)

    def tick(self):
        if self.phase == "countdown":
            if self.k < 0:
                self.k += 1  # as in the race: at the beginning of a tick, the page is told where the car is at its end. Else the picture would skip 10 ms at GO
                if self.k == 0:
                    return self.publish(self.attempt.view())  # the shared state at GO
                x, y, yaw = self.run_up[self.k - 1].tolist()
                return self.publish(dict(x=round(x, 4), y=round(y, 4), yaw=round(yaw, 5), delta=0.0, v_mps=round(self.attempt.start.state[3], 3), slip=0.0,
                                         yaw_rate=0.0, accel=0.0, slip_front=0.0, slip_rear=0.0, under=[0] * 4, tires_in=4, station_m=0.0, sector=1, valid=True,
                                         wrong_way=False, lap=1, lap_start=0.0))
            self.phase, self.heard = "driving", max(self.heard, perf_counter())
        from .controls import Intent, strongest

        a = self.attempt
        if self.pending:
            now, self.held = strongest(self.pending, self.held), self.pending[-1]
            self.pending = []
        else:
            now = self.held or Intent()
        if self.assistant:
            self.with_help(now)
        else:
            a.tick(*self.controls(now, *(float(a.vehicle.state[i]) for i in (3, 6, 5))))
        self.k += 1
        self.publish(a.view())
        self.flush()
        if a.outcome is not None:
            self.phase = "ended"
            self.save()
        elif self.dropped:
            self.dropped = False
            self.suspend("assist")  # the player gets a moment to take over

    def with_help(self, now):
        help_ = self.assistant
        held, worked = "ai" in (help_.steering, help_.pedals), not help_.failed
        self.attempt.tick(*help_.drive(now, self.attempt))
        self.dropped = held and worked and bool(help_.failed)

    def save(self):
        about, recording = self.attempt.kept()
        ms = lambda z: [round(float(v) * 1e3, 3) for v in np.percentile(list(z), (50, 99, 100))] if z else []  # noqa: E731
        self.send(("result", self.id, dict(self.described(), ranked=self.ranked, laps=self.attempt.laps, tick_ms=ms(self.work), late_ms=ms(self.late), **about), recording.table.copy()))

    def put_away(self):
        """The player leaves a run that has not ended. A practice with a valid lap is worth keeping."""
        if self.attempt.best_lap and self.phase != "ended":
            self.phase = "ended"
            self.save()

    def gap(self) -> float | None:
        a = self.attempt
        if self.arrivals is None or not a.timer.on_route:
            return None
        t = self.arrivals.at(a.timer.progress)
        return None if t is None else a.t - a.lap_start - t

    def publish(self, view: dict):
        g = self.gap() if self.k >= 0 else None
        if self.assistant:
            view["assist"] = self.assistant.view()
        self.send(("state", json.dumps(dict(v=1, type="state", attempt=self.id, phase=self.phase, tick=self.k, ack=self.ack, event_seq=self.event_seq,
                                            gap=None if g is None else round(g, 4), gear="R" if self.controls.reverse else "F", **view), separators=(",", ":"))))

    def tell(self, e: dict):
        self.event_seq += 1
        self.send(("event", dict(v=1, type="event", attempt=self.id, seq=self.event_seq, ranked=self.ranked, **e)))

    def flush(self):
        for e in self.attempt.take_events():
            if self.ghost and e["event"] in ("split", "end", "lap"):
                e = dict(e, ghost_splits=self.ghost["splits"], ghost_time=self.ghost["lap_time"] if self.ghost["valid"] else None)
            self.tell(e)


def first_steps():
    """The first tick of a process loads compiled code, which takes a third of a second or more. Working out a course does that on the way. A course from the builder
    does not, and the race would be paused right after GO: so a car takes a few steps before this process says that it is ready."""
    from .vehicle import Vehicle

    for speed in (0.0, 6.0):  # near a standstill, and as in ordinary driving
        car = Vehicle()
        car.reset((0.0, 0.0, 0.0, speed, 0.0, 0.0, 0.0))
        for _ in range(3):
            car.step(0.05, 1.0)


def go_first():
    """An ordinary process, but preferred. Threads that start later inherit it. It needs leave: ``ulimits`` in deploy/compose.yaml. Without that, as on a computer of one's
    own, everything stays as it is."""
    with contextlib.suppress(OSError):
        if os.getpriority(os.PRIO_PROCESS, 0) > NICE:  # who has started all of this with more keeps it
            os.setpriority(os.PRIO_PROCESS, 0, NICE)


def main(pipe):
    """Runs until the service goes away."""
    import warnings

    go_first()  # before anything is loaded, so that all of its threads do
    warnings.filterwarnings("ignore")
    race: Race | None = None
    try:
        from ..adapters.pilot.drivers import warm_up
        from .catalog import catalog

        warm_up()
        first_steps()
        pipe.send(("ready", catalog()))
        while True:
            due = race.due if race else None
            wait = None if due is None else max(0.0, due - perf_counter())
            while pipe.poll(wait):
                m = pipe.recv()
                wait = 0.0
                kind = m[0]
                if kind == "quit":
                    return
                if kind == "leave" and race and race.base != m[1]:
                    continue  # another race has been prepared since
                if kind in ("prepare", "leave") and race:
                    race.put_away()
                if kind == "prepare":
                    race = None
                    try:
                        race = Race(m[1], pipe.send, *m[2:])
                        gc.collect()
                        gc.freeze()  # the course and the libraries stay: keep the collector short during the race
                        pipe.send(("prepared", dict(race.described(), guide=race.guide())))
                    except Exception as e:  # noqa: BLE001 - whatever is wrong with an order, the player gets to read it
                        traceback.print_exc()
                        pipe.send(("failed", m[1]["attempt"], str(e) or type(e).__name__))
                elif race is None:
                    continue
                elif kind == "input":
                    try:
                        race.input(m[1])
                    except (ValueError, TypeError):
                        pass  # a malformed input is no input
                elif kind == "start" and race.phase == "ready":
                    race.start(COUNTDOWN_S)
                elif kind == "restart":
                    pipe.send(("restarted", race.restart(m[1]), m[1]))
                elif kind == "suspend":
                    race.suspend(m[1])
                elif kind == "resume":
                    race.resume()
                elif kind == "leave":
                    race = None
            if race:
                race.turn()
    except (EOFError, BrokenPipeError, KeyboardInterrupt):
        pass
