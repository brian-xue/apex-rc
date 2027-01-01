"""Deterministic simulator clock checks. These never feed a measured run."""

import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.simulation import worker

assert worker.BEHIND_MAX_S == 0.1 and worker.STALE_INPUT_S == 0.15 and worker.RESUME_S == 1.0
for mode in ("race", "practice"):
    for delay, age, expected in ((0.101, 0.01, "late"), (0.02, 0.151, "no_input"), (0.101, 0.151, "late")):
        race = object.__new__(worker.Race)
        race.k, race.dt, race.go, race.phase = 400, 0.01, 6.0, "driving"
        race.mode, race.heard, race.held, race.pending = mode, 10.0 + delay - age, "held", ["held"]
        race.ranked, race.controls = True, SimpleNamespace(let_go=Mock())
        race.attempt = SimpleNamespace(invalidate=Mock(), take_events=lambda: [])
        events = []
        race.tell = events.append
        with patch.object(worker, "perf_counter", return_value=10.0 + delay):
            race.turn()
            assert race.phase == "suspended" and race.k == 400 and race.due is None
            assert not race.pending and race.held is None and events[-1]["reason"] == expected
            if mode == "race":
                race.attempt.invalidate.assert_called_once_with("suspended")
                assert not race.ranked
            else:
                race.attempt.invalidate.assert_not_called()
            race.resume()
            race.controls.let_go.assert_called_once()
            assert race.phase == "driving" and race.k == 400 and abs(race.due - 11.0 - delay) < 1e-12
            assert race.heard == 11.0 + delay
            print(json.dumps(dict(mode=mode, delay=delay, age=age, events=events)))
