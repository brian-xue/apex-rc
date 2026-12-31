"""What the service knows: which places there are, who drives in them, and what is being prepared."""

from __future__ import annotations

import asyncio
import contextlib
import gc
import json
import os
import pathlib
import secrets
import shutil
import tempfile
import time

import numpy as np
from fastapi import HTTPException, WebSocket

from ..backends import check
from ..paths import data_dir
from ..race import builder
from ..records import packer
from ..records.store import Store, described, write_recording
from ..simulation import worker
from .link import Helper, Link, Lost, Patience, Refused
from .orders import Assist, Order

SESSIONS = int(os.environ.get("CAR_GAME_SESSIONS") or 2)  # how many people can race at the same time, each alone. The server has the time for two, see docs/sessions.md
LOADING_S, OPENING_S = 3.0, 10.0  # a page asks for the race it has ordered many times a second, or once if it is hidden. Then it loads course and ghost, and connects
GOODBYE_S = 1.0  # how long an order waits for the player to leave: the goodbye of a page may arrive after its next order
STARTING_S = 30.0  # and how long for a simulation that is just being started
PAUSED_S = 600.0  # a race that has stood still for so long counts as left, as soon as somebody else wants its place or an update waits
WAITING_S = 1800.0  # an update that has waited for so long lets nobody begin a new race
PACKING_S, EXPORT_S, BUILDING_S = 15.0, 30.0, 240.0  # after that, packer or builder hangs and is ended. On the server they need 0.2, 0.5 and up to 30 s


class Place:
    """Room for one player: a simulation process of its own, one race, one connection. Whatever happens here, the other places go on."""

    def __init__(self, game: Game, number: int):
        self.game, self.number = game, number
        self.link: Link | None = None  # None: the process has died too often and is left alone for a while
        self.up = False  # the process can take a race
        self.patience = Patience(within_s=300, first_s=300, most_s=3600)
        self.back_at = 0.0
        self.order: dict = {}
        self.status: dict = {}
        self.player: Player | None = None
        self.window: str | None = None  # who has ordered the race that nobody drives yet
        self.kept_until = 0.0  # and until when it waits for that page. 0: it has connected
        self.moved = 0.0  # when the player last did something, or the car
        self.start()

    def start(self):
        if not self.game.closed:
            self.link = Link(worker.main, self.heard, f"simulation {self.number}")

    # ------------------------------------------------------------------ who has it
    def taken(self, window: str | None = None) -> bool:
        """Somebody drives, or a page other than ``window`` is loading a race. The page itself may think again: then its new order replaces the old one."""
        now = asyncio.get_running_loop().time()
        if self.player is not None:
            return now - self.moved < PAUSED_S
        return now < self.kept_until and (window is None or window != self.window)

    def too_late(self) -> str | None:
        """Why the page that has this place cannot go on: its time was over when an update closed the game. The update has been told that nobody plays, and relies on it."""
        return None if self.taken() else closing()

    def keep(self):
        """The page that has ordered the race is still there. A race to watch is over for the simulation once it is ready."""
        if self.too_late():
            return
        status = self.status["status"]
        seconds = LOADING_S if status == "preparing" else OPENING_S if status == "ready" and self.order["mode"] != "watch" else 0.0
        self.kept_until = asyncio.get_running_loop().time() + seconds

    def enter(self, player: Player):
        self.player, self.kept_until = player, 0.0
        self.moved = asyncio.get_running_loop().time()

    def leave(self, player: Player, attempt: str):
        if self.player is player:
            self.player = None
        self.send("leave", attempt)  # the page starts anew after a lost connection; laps of a practice are saved. The simulation ignores it when it has another race by now

    # ------------------------------------------------------------------ a race
    def prepare(self, order: dict, window: str | None) -> dict:
        if self.player:  # nothing has moved for ten minutes
            self.player.dismiss(4408, "Your race was paused for more than ten minutes, and its place was needed.")
            self.player = None
        self.order, self.status, self.window = order, dict(attempt=order["attempt"], status="preparing", text="Loading"), window
        self.keep()
        self.game.begin(self.build(order))
        return self.status

    async def build(self, order: dict):
        """Course and ghost come from the builder, then the simulation gets ready to race."""
        try:
            made = [await self.game.builder.ask("build", order, self.game.shelf, within_s=BUILDING_S)]
        except Refused as e:
            return self.heard(("failed", order["attempt"], str(e)))
        except Lost:  # then the simulation does it, as it did before there was a builder
            made = []
        if self.order is order and self.status["status"] == "preparing":  # else the page has thought again, or the simulation has died
            self.send("prepare", order, *made)

    def send(self, kind: str, *what):
        if self.link:
            self.link.send(kind, *what)

    def ask(self, kind: str, *what):
        """The player wants something of the simulation."""
        if kind != "input":  # a page sends these also while its race is paused
            if not (why := self.too_late()):
                self.moved = asyncio.get_running_loop().time()
            elif kind != "leave" and self.player:
                self.player.dismiss(4408, why)
                self.player = None
                return
        self.send(kind, *what)

    def heard(self, m: tuple):
        """A message from the simulation, in the event loop."""
        kind = m[0]
        if kind == "state":
            self.moved = asyncio.get_running_loop().time()
            if self.player:
                self.player.state(m[1])
        elif kind == "event":
            if self.player:
                self.player.event(m[1])
        elif kind == "result":
            self.game.keep_lap(self.save(m[1], m[2], m[3]))
        elif kind == "restarted":
            self.status = dict(self.status, attempt=m[1])
            if self.player:
                self.player.event(dict(v=1, type="restarted", attempt=m[1], key=m[2]))
        elif kind == "ready":
            self.up = True
            self.game.opened(m[1])
        elif kind == "status" and self.status.get("attempt") == m[1]:
            self.status = dict(self.status, text=m[2])
        elif kind == "prepared" and self.status.get("attempt") == m[1]["attempt"]:
            self.status = dict(status="ready", **m[1], best=self.game.store.best(m[1]["record_class"]))
        elif kind == "failed" and self.status.get("attempt") == m[1]:
            self.status = dict(self.status, status="failed", text=m[2])
        elif kind == "died":
            self.died()

    def died(self):
        """The race in this place is over, and only that one."""
        self.up, self.link = False, None
        if self.game.closed:
            return
        now = asyncio.get_running_loop().time()
        wait = self.patience.after_death(now)
        self.back_at = now + wait
        text = f"The simulation has stopped. {self.outlook()}"
        print(f"Place {self.number}: {text}", flush=True)
        self.status, self.kept_until, self.window = dict(self.status, status="failed", text=text), 0.0, None  # its window may take any place now
        if self.player:
            self.player.event(dict(v=1, type="event", event="died", reason=text))
            self.moved = -PAUSED_S  # there is nothing left to come back to
        asyncio.get_running_loop().call_later(wait, self.start) if wait else self.start()

    def outlook(self) -> str:
        wait = self.back_at - asyncio.get_running_loop().time()
        return f"It keeps doing that, so it is left alone. The next try is in {max(1, round(wait / 60))} min. Menu and records still work." if wait > 1 else "It is being started again. Try again in a moment."

    async def save(self, attempt: str, meta: dict, table: np.ndarray):
        out = await self.game.save(attempt, meta, table)
        if self.player:
            self.player.event(dict(v=1, type="saved", attempt=attempt, **out))


class Game:
    """All places, and what they share: the records, and the two processes that do what would hold up a race."""

    def __init__(self, sessions: int = SESSIONS):
        check()  # what is wrong here would only end the new processes, and nobody would hear why
        self.closed = False
        self.catalog: dict | None = None
        self.ready = asyncio.Event()  # a simulation has come up, at least once
        self.store = Store()
        self.classes: dict[tuple, str | None] = {}  # conditions -> their record class, as the builder works it out
        self.shelf = pathlib.Path(tempfile.mkdtemp(prefix="car-game-"))  # courses on their way from the builder to a simulation
        self.saving: set[asyncio.Task] = set()
        self.tasks: set[asyncio.Task] = set()
        self.places = [Place(self, k + 1) for k in range(sessions)]
        self.builder = Helper(builder.main, "builder", self.told)
        self.packer = Helper(packer.main, "packer")

    def begin(self, what, among: set | None = None):
        """Somebody has to remember a task, or it may vanish before it is done."""
        among = self.tasks if among is None else among
        t = asyncio.create_task(what)
        among.add(t)
        t.add_done_callback(among.discard)

    def opened(self, catalog: dict):
        self.catalog = catalog
        if not self.ready.is_set():  # nobody plays yet
            gc.collect()
            gc.freeze()  # all that is loaded stays. The collector went through it again and again, and held up a race for 70 to 90 ms
        self.ready.set()

    def told(self, kind: str, attempt: str, *what):
        """News from the builder about an order."""
        if p := self.place_of(attempt):
            p.heard((kind, attempt, *what))

    # ------------------------------------------------------------------ places
    def place_of(self, attempt: str) -> Place | None:
        return next((p for p in self.places if attempt in (p.status.get("attempt"), p.order.get("attempt"))), None)

    @property
    def up(self) -> bool:
        return any(p.up for p in self.places)

    @property
    def given_up(self) -> bool:
        """Every simulation keeps dying, and nothing is tried for a while."""
        return not any(p.link for p in self.places)

    def full(self, own: bool) -> str:
        """Why there is no place. ``own``: the place of this very window, whose last race has not ended yet."""
        if own or len(self.places) == 1:
            return "The game is in use in another window: a race is open or being prepared there. Leave it first, or try again in a few seconds if that window is gone."
        return "All places are taken: races are open or being prepared in other windows. Leave one of them first, or try again in a few seconds if a window is gone."

    def trouble(self) -> str:
        return f"The simulation has stopped. {min(self.places, key=lambda p: p.back_at).outlook()}"

    async def awake(self):
        """Once a simulation has come up. What only needs the disk or the builder works from then on, whatever happens to the simulations."""
        while not self.ready.is_set():
            if self.given_up:
                raise HTTPException(503, self.trouble())
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.ready.wait(), 1)

    @property
    def playing(self) -> bool:
        return any(p.taken() for p in self.places)

    async def room(self, window: str | None) -> Place:
        """A place where a new race would disturb nobody. What follows without an ``await`` can rely on that."""
        loop = asyncio.get_running_loop()
        began = loop.time()
        while True:
            if why := closing():
                raise HTTPException(503, why)
            own = next((p for p in self.places if p.up and window is not None and window == p.window), None)  # then the page has left its race. If its connection broke, that is noticed after 8 s
            there = [own] if own else [p for p in self.places if p.up]
            if free := [p for p in there if not p.taken(window)]:
                return min(free, key=lambda p: p.player is not None)  # an empty one before one that somebody has left without a word
            waited = loop.time() - began
            starting = not own and any(p.link and not p.up for p in self.places)  # it is worth waiting for: whoever has just lost their simulation orders again at once
            if there and waited > (OPENING_S if own else STARTING_S if starting else GOODBYE_S):
                raise HTTPException(409, self.full(own is not None))
            if not there and (waited > STARTING_S or self.given_up):
                raise HTTPException(503, self.trouble())
            await asyncio.sleep(0.05)

    async def prepare(self, order: Order, window: str | None = None) -> dict:
        await self.room(window)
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
        place = await self.room(window)  # again: looking for the best lap takes a moment, and somebody else may have been faster
        return place.prepare(dict(d, attempt=secrets.token_hex(4)), window)

    # ------------------------------------------------------------------ records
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

    def keep_lap(self, what):
        self.begin(what, self.saving)

    async def save(self, attempt: str, meta: dict, table: np.ndarray) -> dict:
        about = described(attempt, meta)
        try:
            await self.pack(table, about)
            return await asyncio.to_thread(self.store.enter, about)
        except Exception as e:  # noqa: BLE001 - disk full, for example: the player keeps the old best and is told
            return dict(saved=False, error=str(e))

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
        self.closed = True
        self.packer.close()
        self.builder.close()
        for p in self.places:
            if p.link:
                p.link.close()
        shutil.rmtree(self.shelf, ignore_errors=True)
        self.store.close()


def closing() -> str | None:
    """Why nobody may begin a new race now: an update has waited for long, or is about to start. ``deploy/gcp/update.sh`` leaves a note about it in the data folder. An old
    note does not count, so nothing that goes wrong there can lock the game."""
    try:
        note = json.loads((data_dir() / "update.json").read_text())
        since, until, closed = float(note["since"]), float(note["until"]), bool(note.get("closed"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if (now := time.time()) > until or not (closed or now - since > WAITING_S):
        return None
    return "A new version of the game is about to be installed. New races can start again in a few minutes."


class Player:
    """The one WebSocket of a place. Only the newest state waits to be sent; events wait in order."""

    def __init__(self, socket: WebSocket):
        self.socket, self.latest, self.events, self.wake = socket, None, [], asyncio.Event()
        self.goodbye: tuple[int, str] | None = None

    def state(self, text: str):
        self.latest = text
        self.wake.set()

    def event(self, m: dict):
        if self.latest is not None:  # what happened before the event is told before it
            self.events.append(self.latest)
            self.latest = None
        self.events.append(json.dumps(m))
        self.wake.set()

    def dismiss(self, code: int, why: str):
        """The page shows ``why``, which may have 123 bytes."""
        self.goodbye = (code, why)
        self.wake.set()

    async def send_forever(self):
        while True:
            await self.wake.wait()
            self.wake.clear()
            events, self.events, latest, self.latest = self.events, [], self.latest, None
            for text in (*events, *([latest] if latest else [])):
                await self.socket.send_text(text)
            if self.goodbye:
                return await self.socket.close(*self.goodbye)
