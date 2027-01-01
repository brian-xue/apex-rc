"""Test entry point for *the same* worker probes across releases. No edits to the installed files.

macOS spawn imports this entry point as __mp_main__. Only the timing harness uses
these wrappers. No control, clock, timeout or input is modified by the probes.
"""

import json
import os
import resource
import sys
import time
from pathlib import Path

ROOT = Path(os.environ["APEX_TEST_ROOT"])
sys.path.insert(0, str(ROOT))
if (ROOT / "launch.py").exists():
    import runpy

    runpy.run_path(str(ROOT / "launch.py"))  # prior study's version declarations


def observe():
    from backend.simulation.worker import RESUME_S, Race

    suspend, resume, tick = Race.suspend, Race.resume, Race.tick
    log = Path(os.environ["APEX_WORKER_LOG"])

    def sample(race, event, **values):
        now = time.perf_counter()
        u = resource.getrusage(resource.RUSAGE_SELF)
        due = race.due
        record = dict(
            epoch=time.time(),
            monotonic=now,
            event=event,
            pid=os.getpid(),
            tick=race.k,
            phase=race.phase,
            age_ms=1000 * (now - race.heard),
            late_ms=None if due is None else 1000 * (now - due),
            ack=race.ack,
            last_work_ms=1000 * race.work[-1] if race.work else None,
            faults=u.ru_majflt,
            voluntary=u.ru_nvcsw,
            involuntary=u.ru_nivcsw,
            cpu=u.ru_utime + u.ru_stime,
            **values,
        )
        with log.open("a") as f:
            print(json.dumps(record), file=f)

    def pause(self, why):
        sample(self, "suspend", reason=why)
        return suspend(self, why)

    def restart(self):
        sample(self, "resume_request", wait_s=RESUME_S)
        result = resume(self)
        self._observe_next = True
        return result

    def advance(self):
        if getattr(self, "_observe_next", False):
            sample(self, "recovered")
            self._observe_next = False
        if self.k % 1000 == 0:
            sample(self, "tick")
        return tick(self)

    Race.suspend, Race.resume, Race.tick = pause, restart, advance


if __name__ == "__mp_main__":
    observe()

if __name__ == "__main__":
    from backend.service.cli import main

    sys.exit(main())
