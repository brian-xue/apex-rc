"""The simulation process, as seen from the service."""

from __future__ import annotations

import asyncio
import multiprocessing
import threading
from collections.abc import Callable

from ..backends import check
from ..simulation import worker


class Link:
    """Starts the process, sends it messages, and hands what it says to ``on_message`` in the event loop."""

    def __init__(self, on_message: Callable[[tuple], None]):
        check()  # what is wrong here would only end the new process, and nobody would hear why
        self.on_message = on_message
        ctx = multiprocessing.get_context("spawn")
        self.pipe, far = ctx.Pipe()
        self.process = ctx.Process(target=worker.main, args=(far,), daemon=True, name="car-game simulation")
        self.process.start()
        far.close()
        self.loop = asyncio.get_running_loop()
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
            self.pipe.send(message)
        except (BrokenPipeError, OSError):
            pass  # "died" is on its way

    def close(self):
        self.send("quit")
        self.process.join(2)
        if self.process.is_alive():
            self.process.terminate()
