"""What the service knows: who drives, and what is being prepared."""

from __future__ import annotations

import asyncio
import gc
import json
import os
import pathlib
import secrets
import shutil
import signal
import tempfile

import numpy as np
from fastapi import HTTPException, WebSocket

from ..backends import check
from ..race import builder
from ..records import packer
from ..records.store import Store, described, write_recording
from ..simulation import worker
from .link import Helper, Link, Lost, Refused
from .orders import Assist, Order

LOADING_S, OPENING_S = 3.0, 10.0  # a page asks for the race it has ordered many times a second, or once if it is hidden. Then it loads course and ghost, and connects
PACKING_S, EXPORT_S = 15.0, 30.0  # after that, the packer hangs. On the server it needs 0.1 and 0.4 s
GOODBYE_S = 1.0  # how long an order waits for the player to leave: the goodbye of a page may arrive after its next order


class Game:
    """The state the service keeps: one simulation process, one race, one player."""

    def __init__(self, supervised: bool = False):
        self.supervised = supervised  # whoever started the service starts it again when it ends
        self.dead = False  # the simulation has stopped
        self.catalog: dict | None = None
        self.ready = asyncio.Event()
        self.order: dict = {}
        self.status: dict = {}
        self.player: Player | None = None
        self.window: str | None = None  # who has ordered the race that nobody drives yet
        self.kept_until = 0.0  # and until when it waits for that page. 0: it has connected
        self.store = Store()
        check()  # what is wrong here would only end the new process, and nobody would hear why
        self.link = Link(worker.main, self.heard, "simulation")
        self.shelf = pathlib.Path(tempfile.mkdtemp(prefix="car-game-"))  # courses on their way from the builder to a simulation
        self.builder = Helper(builder.main, "builder", self.told)
        self.packer = Helper(packer.main, "packer")
        self.preparing: asyncio.Task | None = None
        self.saving: set[asyncio.Task] = set()
        self.classes: dict[tuple, str | None] = {}  # conditions -> their record class, as the builder works it out

    async def best(self, order: Order) -> dict | None:
        """The fastest lap that a lap driven now would be ranked against, however long ago it was. Older versions of the physics or the course have other classes."""
        a = order.assist
        where = (order.track, order.direction, round(order.grip, 3), order.handling, a.mode, round(a.pace, 2) if a.mode == "speed" else 0.6)
        await asyncio.gather(*self.saving, return_exceptions=True)  # the lap that has just ended counts, too
        if not self.store.any_best(*where[:5]):
            return None
        if where not in self.classes:
            try:
                async with asyncio.timeout(20):
                    self.classes[where] = await self.builder.ask("record_class", *where)
            except (Lost, TimeoutError) as e:
                raise HTTPException(503, "The game is busy with another ghost. Try again in a moment.") from e
        mine = self.classes[where]
        return self.store.best(mine) if mine else None

    def taken(self, window: str | None) -> bool:
        """Somebody drives, or a page other than ``window`` is loading a race. The page itself may think again: then its new order replaces the old one."""
        return self.player is not None or (asyncio.get_running_loop().time() < self.kept_until and (window is None or window != self.window))

    def keep(self):
        """The page that has ordered the race is still there. A race to watch is over for the simulation once it is ready."""
        status = self.status["status"]
        seconds = LOADING_S if status == "preparing" else OPENING_S if status == "ready" and self.order["mode"] != "watch" else 0.0
        self.kept_until = asyncio.get_running_loop().time() + seconds

    async def free(self, window: str | None):
        """Returns when a new race would disturb nobody. What follows without an ``await`` can rely on that."""
        own = window is not None and window == self.window  # then the page has left its race. If its connection broke, that is noticed after 8 s
        until = asyncio.get_running_loop().time() + (OPENING_S if own else GOODBYE_S)
        while self.taken(window):
            if asyncio.get_running_loop().time() > until:
                raise HTTPException(409, "The game is in use in another window: a race is open or being prepared there. Leave it first, or try again in a few seconds if that window is gone.")
            await asyncio.sleep(0.05)

    async def prepare(self, order: Order, window: str | None = None) -> dict:
        await self.free(window)
        d = order.model_dump()
        d["opponent"] = {k: v for k, v in (d["opponent"] or {}).items() if v is not None}
        if (z := d["opponent"].get("driver")) is not None and z.get("weights") is None:
            z.pop("weights")
        if d["mode"] == "watch":  # nobody drives
            d["assist"] = Assist().model_dump()
        if d["mode"] == "personal":
            best = await self.best(order)
            if best is None:
                raise HTTPException(409, "There is no valid lap of yours under these conditions yet. Race first.")
            d["opponent"] = {"replay": best["replay"]}
        elif d["mode"] != "practice" and not d["opponent"]:
            raise HTTPException(422, "Choose an opponent")
        await self.free(window)  # again: looking for the best lap takes a moment, and somebody else may have been faster
        d["attempt"] = secrets.token_hex(4)
        self.order, self.status, self.window = d, dict(attempt=d["attempt"], status="preparing", text="Loading"), window
        self.keep()
        self.preparing = asyncio.create_task(self.build(d))
        return self.status

    async def build(self, order: dict):
        """Course and ghost come from the builder, then the simulation gets ready to race."""
        try:
            made = [await self.builder.ask("build", order, self.shelf)]
        except Refused as e:
            return self.heard(("failed", order["attempt"], str(e)))
        except Lost:  # then the simulation does it, as it did before there was a builder
            made = []
        if self.order is order:  # else the page has thought again
            self.link.send("prepare", order, *made)

    def told(self, kind: str, *what):
        self.heard((kind, *what))

    def heard(self, m: tuple):
        """A message from the simulation, in the event loop."""
        kind = m[0]
        if kind == "state":
            if self.player:
                self.player.state(m[1])
        elif kind == "event":
            if self.player:
                self.player.event(m[1])
        elif kind == "result":
            t = asyncio.create_task(self.save(m[1], m[2], m[3]))
            self.saving.add(t)
            t.add_done_callback(self.saving.discard)
        elif kind == "restarted":
            self.status = dict(self.status, attempt=m[1])
            if self.player:
                self.player.event(dict(v=1, type="restarted", attempt=m[1], key=m[2]))
        elif kind == "ready":
            self.catalog = m[1]
            if not self.ready.is_set():  # nobody plays yet
                gc.collect()
                gc.freeze()  # all that is loaded stays. The collector went through it once a minute or so, and held up a race for 70 to 90 ms
            self.ready.set()
        elif kind == "status" and self.status.get("attempt") == m[1]:
            self.status = dict(self.status, text=m[2])
        elif kind == "prepared" and self.status.get("attempt") == m[1]["attempt"]:
            self.status = dict(status="ready", **m[1], best=self.store.best(m[1]["record_class"]))
        elif kind == "failed" and self.status.get("attempt") == m[1]:
            self.status = dict(self.status, status="failed", text=m[2])
        elif kind == "died":
            self.dead = True
            text = "The simulation has stopped. " + ("It is being started again. Try again in a moment." if self.supervised else "Restart car-game.")
            self.status = dict(self.status, status="failed", text=text)
            if self.player:
                self.player.event(dict(v=1, type="event", event="died", reason=text))
            if self.supervised:  # nobody sits at this computer to do it. The player hears of it first
                asyncio.get_running_loop().call_later(1, os.kill, os.getpid(), signal.SIGTERM)

    async def save(self, attempt: str, meta: dict, table: np.ndarray):
        about = described(attempt, meta)
        try:
            await self.pack(table, about)
            out = await asyncio.to_thread(self.store.enter, about)
        except Exception as e:  # noqa: BLE001 - disk full, for example: the player keeps the old best and is told
            out = dict(saved=False, error=str(e))
        if self.player:
            self.player.event(dict(v=1, type="saved", attempt=attempt, **out))

    async def pack(self, table: np.ndarray, about: dict):
        """Writes a recording. A lap does not depend on the helper."""
        for _ in range(2):  # writing the same file twice does no harm
            try:
                return await self.packer.ask("pack", table, about, within_s=PACKING_S)
            except Lost:
                continue
        await asyncio.to_thread(write_recording, table, about)  # holds up the states of a race for a moment

    async def exported(self, replay: str) -> tuple[str, bytes]:
        """(name, zip file). Refused: the recording is damaged."""
        try:
            return await self.packer.ask("export", replay, within_s=EXPORT_S)
        except Lost as e:  # the page can ask again. In the service, it would hold up every race
            raise HTTPException(503, "The download could not be made. Try again in a moment.") from e

    def close(self):
        self.link.close()
        self.packer.close()
        self.builder.close()
        shutil.rmtree(self.shelf, ignore_errors=True)
        self.store.close()


class Player:
    """The one WebSocket. Only the newest state waits to be sent; events wait in order."""

    def __init__(self, socket: WebSocket):
        self.socket, self.latest, self.events, self.wake = socket, None, [], asyncio.Event()

    def state(self, text: str):
        self.latest = text
        self.wake.set()

    def event(self, m: dict):
        if self.latest is not None:  # what happened before the event is told before it
            self.events.append(self.latest)
            self.latest = None
        self.events.append(json.dumps(m))
        self.wake.set()

    async def send_forever(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            events, self.events, latest, self.latest = self.events, [], self.latest, None
            for text in (*events, *([latest] if latest else [])):
                await self.socket.send_text(text)
