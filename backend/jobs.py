"""The other end of ``service.link.Helper``: a process that does one job after the other."""

from __future__ import annotations

from collections.abc import Callable


def work(pipe, jobs: dict[str, Callable]):
    """Does what it is asked until the service goes away. In: (number, job, ...). Out: (number, "done", answer) or (number, "failed", kind of exception, text)."""
    try:
        while (m := pipe.recv())[0] != "quit":
            n, job, *what = m
            try:
                answer = (n, "done", jobs[job](*what))
            except Exception as e:  # noqa: BLE001 - whoever has asked gets to read it
                answer = (n, "failed", type(e).__name__, str(e) or type(e).__name__)
            pipe.send(answer)
    except (EOFError, BrokenPipeError, KeyboardInterrupt):
        pass
