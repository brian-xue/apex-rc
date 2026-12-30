"""The processes beside the service, as seen from it: simulations, and helpers that do what would hold up a race."""

from __future__ import annotations

import asyncio
import itertools
import multiprocessing
import threading
from collections.abc import Callable


class Patience:
    """How long a process that has died has to wait before it is started again: not at all, unless it keeps dying. Then ``first_s``, and twice as long every time after
    that, until it has held out for ``within_s``."""

    def __init__(self, within_s: float, first_s: float, most_s: float, deaths: int = 3):
        self.within_s, self.first_s, self.most_s, self.deaths = within_s, first_s, most_s, deaths
        self.recent, self.breaks, self.back = [], 0, 0.0

    def after_death(self, now: float) -> float:
        self.recent = [t for t in self.recent if now - t < self.within_s] + [now]
        if self.breaks and now - self.back > self.within_s:
            self.breaks = 0
        if not self.breaks and len(self.recent) < self.deaths:
            return 0.0
        wait = min(self.first_s * 2**self.breaks, self.most_s)
        self.recent, self.breaks, self.back = [], self.breaks + 1, now + wait
        return wait


class Link:
    """Starts a process, sends it messages, and hands what it says to ``on_message`` in the event loop. ``("died",)`` is the last thing it hears."""

    def __init__(self, main: Callable, on_message: Callable[[tuple], None], name: str):
        self.on_message = on_message
        ctx = multiprocessing.get_context("spawn")
        self.pipe, far = ctx.Pipe()
        self.process = ctx.Process(target=main, args=(far,), daemon=True, name=f"car-game {name}")
        self.process.start()
        far.close()
        self.loop = asyncio.get_running_loop()
        self.one_at_a_time = threading.Lock()  # messages of two threads would run into each other
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        try:
            while True:
                self.loop.call_soon_threadsafe(self.on_message, self.pipe.recv())
        except (EOFError, OSError, RuntimeError):
            try:
                self.loop.call_soon_threadsafe(self.on_message, ("died",))
            except RuntimeError:
                pass  # the service is closing too

    def send(self, *message):
        try:
            with self.one_at_a_time:
                self.pipe.send(message)
        except (BrokenPipeError, OSError):
            pass  # "died" is on its way

    def close(self):
        self.send("quit")
        self.process.join(2)
        if self.process.is_alive():
            self.process.terminate()


class Lost(RuntimeError):
    """The process that had the job is gone, and nobody knows how far it got."""


class Refused(RuntimeError):
    """The job cannot be done, and this is why. ``kind``: the name of the exception."""

    def __init__(self, kind: str, text: str):
        super().__init__(text)
        self.kind = kind


class Helper:
    """A process that does one job after the other. No race waits for it: if it dies, whoever has asked for something hears ``Lost``, and it is started again."""

    def __init__(self, main: Callable, name: str, on_news: Callable[..., None] = lambda *_: None):
        self.main, self.name, self.on_news = main, name, on_news
        self.numbers, self.waiting, self.patience = itertools.count(), {}, Patience(within_s=300, first_s=60, most_s=3600)
        self.link: Link | None = None
        self.closed = False
        self.start()

    def start(self):
        if not self.closed:
            self.link = Link(self.main, self.heard, self.name)

    async def ask(self, kind: str, *what, within_s: float | None = None):
        """-> the answer. Raises Refused or Lost. A helper that takes longer than ``within_s`` hangs, and is ended."""
        if (link := self.link) is None:
            raise Lost(f"The {self.name} is taking a break.")
        n, f = next(self.numbers), asyncio.get_running_loop().create_future()
        self.waiting[n] = f
        try:
            async with asyncio.timeout(within_s):
                await asyncio.to_thread(link.send, n, kind, *what)  # a lap is larger than what a pipe holds: this returns when the process has taken it
                return await f
        except TimeoutError as e:
            link.process.kill()
            raise Lost(f"The {self.name} did not answer.") from e
        finally:
            self.waiting.pop(n, None)

    def heard(self, m: tuple):
        """(number, "done", answer), (number, "failed", kind, text), or news for everybody: (None, ...)"""
        if m[0] == "died":
            return self.died()
        n, *rest = m
        if n is None:
            return self.on_news(*rest)
        f = self.waiting.get(n)
        if f and not f.done():
            if rest[0] == "done":
                f.set_result(rest[1])
            else:
                f.set_exception(Refused(*rest[1:]))

    def died(self):
        self.link = None
        for f in self.waiting.values():
            if not f.done():
                f.set_exception(Lost(f"The {self.name} has stopped."))
        if self.closed:
            return
        loop = asyncio.get_running_loop()
        wait = self.patience.after_death(loop.time())
        print(f"The {self.name} has stopped. " + (f"It keeps doing that: the next try is in {wait:.0f} s, and until then the game does without it." if wait else "It is started again."), flush=True)
        loop.call_later(wait, self.start) if wait else self.start()

    def close(self):
        self.closed = True
        if self.link:
            self.link.process.kill()  # what it was writing is not there until it is complete
