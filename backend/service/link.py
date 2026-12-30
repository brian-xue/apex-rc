"""The processes beside the service, as seen from it: simulations, and helpers that do what would hold up a race."""

from __future__ import annotations

import asyncio
import itertools
import multiprocessing
import threading
from collections import deque
from collections.abc import Callable

DEATHS, WITHIN_S, BREAK_S = 3, 60.0, 60.0  # a helper that has died so often in so short a time is left alone for a while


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
        self.numbers, self.waiting, self.deaths = itertools.count(), {}, deque(maxlen=DEATHS)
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
        self.deaths.append(loop.time())
        if len(self.deaths) == DEATHS and loop.time() - self.deaths[0] < WITHIN_S:
            print(f"The {self.name} has stopped {DEATHS} times within a minute. It is started again in {BREAK_S:.0f} s; until then the game does without it.", flush=True)
            loop.call_later(BREAK_S, self.start)
        else:
            print(f"The {self.name} has stopped and is started again.", flush=True)
            self.start()

    def close(self):
        self.closed = True
        if self.link:
            self.link.close()
