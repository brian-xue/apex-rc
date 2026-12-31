"""The simulations go first when the processor is short. Never by real-time rules, and only when they are given leave."""

import os
import resource
import subprocess
import sys

import pytest

from backend.simulation import worker

SAYS = "import os; from backend.simulation.worker import go_first; go_first(); print(os.getpriority(os.PRIO_PROCESS, 0), getattr(os, 'sched_getscheduler', lambda _: 0)(0))"


def test_without_leave_nothing_changes():
    """As on a computer of one's own."""
    if os.geteuid() == 0 or sys.platform == "linux" and resource.getrlimit(resource.RLIMIT_NICE)[1] > 20:
        pytest.skip("here everybody has leave")
    before = os.getpriority(os.PRIO_PROCESS, 0)
    assert subprocess.run([sys.executable, "-c", SAYS], capture_output=True, text=True, check=True).stdout.split() == [str(before), "0"]


@pytest.mark.parametrize("before, asks", [(0, [-5]), (5, [-5]), (-5, []), (-10, [])])
def test_it_is_a_small_preference_and_never_less_than_before(monkeypatch, before, asks):
    asked = []
    monkeypatch.setattr(os, "getpriority", lambda *_: before)
    monkeypatch.setattr(os, "setpriority", lambda *a: asked.append(a))
    worker.go_first()
    assert asked == [(os.PRIO_PROCESS, 0, n) for n in asks]
