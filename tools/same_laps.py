"""Do two versions of the game drive the same lap? Drives laps with the game's own ``Race``, as fast as the computer can, and prints a fingerprint of every state the
player would have seen and of every recording. The driver is a function of the state, so two versions with the same physics and the same rules print the same lines.

    uv run python -m tools.same_laps > new.txt      # and the same in a checkout of the other version, on the same computer
    uv run python -m tools.same_laps --prepared     # the course comes from the builder, as in the game
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import tempfile

from .bot import Bot, Keys

WHOLE = dict(mode="race", grip=1.0, handling="simulation", power=0.5, direction="forward", opponent=dict(level="normal"))
ORDERS = dict(
    simulation=dict(track="Austin"),
    simcade_keys=dict(track="Austin", handling="simcade", keyboard=dict(preset="aggressive", steering=1.3, release=1.3, throttle=1.2, brake="immediate", progressive=True)),
    reverse_wet=dict(track="Spielberg", direction="reverse", handling="simcade", grip=0.8, opponent=dict(driver=dict(controller="slip-mpc", v_cap=7.5))),
    helped=dict(track="Austin", handling="simcade", assist=dict(mode="speed", pace=0.8, guides=["line", "cues"])),
    practice=dict(track="Spielberg", mode="practice", opponent=None),
)


def lap(name: str, order: dict, prepared: str | None = None, ticks: int = 9_000) -> dict:
    """-> fingerprints of the states and of the recording, and how it ended"""
    from backend.simulation import worker

    states, results = hashlib.sha256(), []
    last = {}

    def send(m):
        if m[0] == "state":
            states.update(m[1].encode())
            last.update(json.loads(m[1]))
        elif m[0] == "event":
            states.update(json.dumps(m[1]).encode())
        elif m[0] == "result":
            results.append(m)

    r = worker.Race({**WHOLE, **order, "attempt": name}, send, *([prepared] if prepared else []))
    bot = Bot(r.course.drawing())
    drive = Keys(bot) if "keyboard" in order else bot
    r.start(worker.COUNTDOWN_S)
    seq = 0
    while r.phase in ("countdown", "driving") and r.k < ticks:
        r.tick()
        seq += 1
        r.input(dict(attempt=r.id, seq=seq, **drive(last)))
    r.put_away()
    _, _, about, table = results[0] if results else (None, None, {}, r.attempt.recording.table.copy())
    about = {k: v for k, v in about.items() if k not in ("tick_ms", "late_ms")}  # the clock on the wall
    return dict(states=states.hexdigest()[:24], recording=hashlib.sha256(table.tobytes()).hexdigest()[:24], about=hashlib.sha256(json.dumps(about, sort_keys=True).encode()).hexdigest()[:24], rows=len(table),
                outcome=about.get("outcome"), lap_time=about.get("lap_time"), record_class=about.get("record_class"))


def main():
    q = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    q.add_argument("--prepared", action="store_true")
    q.add_argument("--only")
    a = q.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        for name, order in ORDERS.items():
            if a.only and name != a.only:
                continue
            given = None
            if a.prepared:
                from backend.race import builder

                given = builder.build({**WHOLE, **order, "attempt": name}, pathlib.Path(tmp), lambda text: None)
            print(name, json.dumps(lap(name, order, given)), flush=True)


if __name__ == "__main__":
    main()
