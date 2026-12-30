"""PROTOTYPE, not for production: several people race alone on one server, each with a place of their own.

    APEX_PLACES=2 uv run python -m prototypes.sessions.server --port 8027

A place has what the game has today for its only player: one simulation process, one race, one connection. The page is the one of the game, unchanged: it
already says which window asks (X-Window) and which race it wants to drive (?attempt=). Shared by all: the service, the database, the recordings, and one builder
of low priority that makes courses and ghosts.

APEX_PLACES     how many may race at the same time (2)
APEX_LAYOUT     own: a simulation process for each place. shared: one for all, to compare
APEX_PREPARE    builder: in the process of low priority. worker: in the simulation process of the place, as the game does it today
APEX_START      spawn, or forkserver: the simulations share the memory of what they have loaded (Linux)
APEX_SAVE       service: a lap is packed there, as today. aside: in a process of its own, so that nobody else waits for it
APEX_BURN       makes every tick so many times longer, to play a slower processor (1)
APEX_IDLE_S     a place where nothing has moved for so long is given to somebody else when all are taken (300)
"""

from __future__ import annotations

import argparse
import array
import asyncio
import contextlib
import json
import os
import time

from fastapi import Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from backend.backends import check
from backend.records.store import Store
from backend.service import app as game
from backend.service.access import Access, local

from . import processes

DEATHS, WITHIN_S = 3, 60.0  # a simulation that ends more often than that is not only bad luck: then the service ends, and Docker starts it again


class Via:
    """A place's part of the one process that simulates all."""

    def __init__(self, line, k):
        self.line, self.k = line, k

    def send(self, *message):
        self.line.send(self.k, *message)

    def close(self):
        pass


class Place(game.Game):
    """The game's own bookkeeping for one player. What it shares with the others comes from the house."""

    def __init__(self, house: House, k: int):
        self.house, self.k, self.supervised = house, k, False
        self.order, self.status, self.player, self.window, self.kept_until = {}, {}, None, None, 0.0
        self.store, self.saving, self.classes = house.store, house.saving, {}  # record classes are the builder's work, see House.best
        self.moved = time.monotonic()  # when the last state came
        self.deaths: list[float] = []
        self.launch()

    def launch(self):
        self.ready, self.dead = asyncio.Event(), False
        self.link = Via(self.house.shared, self.k) if self.house.shared else processes.Line(processes.simulation, (self.k,), self.heard, f"simulation {self.k}")
        if self.house.shared:
            self.ready.set()
        if self.house.builds:
            self.link = Ahead(self)

    async def best(self, order):
        return await self.house.best(order)

    def idle_s(self) -> float:
        return time.monotonic() - self.moved

    def heard(self, m: tuple):
        kind = m[0]
        if kind == "state":
            self.moved = time.monotonic()
        elif kind == "ready":
            self.house.catalog = m[1]
            self.house.ready.set()
        elif kind == "died" and not self.house.closing:  # only this place
            super().heard(m)
            now = time.monotonic()
            self.deaths = [t for t in self.deaths if now - t < WITHIN_S] + [now]
            if len(self.deaths) < DEATHS:
                self.launch()
            else:
                self.house.dead = True
            return
        super().heard(m)

    async def let_go(self, why: str):
        """The player has gone away and left the page open. A lap of a practice is saved, as whenever somebody leaves."""
        p = self.player
        self.link.send("leave", self.order.get("attempt"))
        if p:
            with contextlib.suppress(RuntimeError):
                await p.socket.close(4408, why)
        self.player, self.kept_until = None, 0.0

    async def prepare(self, order, window=None):
        out = await super().prepare(order, window)
        self.moved = time.monotonic()
        return out

    def told(self, m: tuple):
        """From the builder: the course and the ghost of this race are on disk."""
        attempt, wrong = m[1], m[2]
        if self.status.get("attempt") != attempt:
            return
        self.waiting.send("prepare", self.order) if wrong is None else super().heard(("failed", attempt, wrong))


class Ahead:
    """Stands before a simulation: a race goes to the builder first."""

    def __init__(self, place: Place):
        self.place, self.link = place, place.link
        place.waiting = place.link

    def send(self, *m):
        if m[0] != "prepare":
            return self.link.send(*m)
        self.place.house.asked[m[1]["attempt"]] = self.place
        self.place.house.builder.send("build", m[1])

    def close(self):
        self.link.close()


class House:
    def __init__(self):
        check()
        self.limit = int(os.environ.get("APEX_PLACES", 2))
        self.idle_s = float(os.environ.get("APEX_IDLE_S", 300))
        self.builds = os.environ.get("APEX_PREPARE", "builder") == "builder"
        self.ready, self.catalog, self.dead, self.closing = asyncio.Event(), None, False, False
        self.store, self.saving, self.classes, self.asked = Store(), set(), {}, {}
        if os.environ.get("APEX_SAVE") == "aside":
            processes.pack_aside()
        self.shared = processes.Line(processes.shared, (self.limit,), self.sort, "simulation of all") if os.environ.get("APEX_LAYOUT") == "shared" else None
        self.builder = processes.Line(processes.builder, (), self.built, "builder")
        self.places = [Place(self, k) for k in range(self.limit)]
        self.built_s = []

    def sort(self, m: tuple):
        if m[0] == "died":
            for p in self.places:
                game.Game.heard(p, m)
            self.dead = True
        else:
            (self.places[m[0]] if m[0] is not None else self.places[0]).heard(m[1:])

    def built(self, m: tuple):
        if m[0] == "built":
            self.built_s.append((time.perf_counter(), *m[3:]))
            if p := self.asked.pop(m[1], None):
                p.told(m)
        elif m[0] == "class" and (f := self.classes.get(m[1])) and not f.done():
            f.set_result(m[2])
        elif m[0] == "died" and not self.closing:  # nobody who drives notices
            for attempt, p in self.asked.items():
                p.told(("built", attempt, "Preparing the race failed. Try again."))
            self.asked.clear()
            for where, f in list(self.classes.items()):
                if not f.done():
                    f.set_result(None)
                    del self.classes[where]
            self.builder = processes.Line(processes.builder, (), self.built, "builder")

    async def best(self, order):
        """As in the game, but the builder answers: a race never has to wait for it, nor it for a race."""
        a = order.assist
        where = (order.track, order.direction, round(order.grip, 3), order.handling, a.mode, round(a.pace, 2) if a.mode == "speed" else 0.6)
        await asyncio.gather(*self.saving, return_exceptions=True)
        if not self.store.any_best(*where[:5]):
            return None
        if (f := self.classes.get(where)) is None:
            f = self.classes[where] = asyncio.get_running_loop().create_future()
            self.builder.send("class", where)
        mine = await asyncio.wait_for(asyncio.shield(f), 60)
        return self.store.best(mine) if mine else None

    # ------------------------------------------------------------------ who gets which place
    async def place_for(self, window: str | None) -> Place:
        """The place this window has already, or a free one, or one that has been forgotten."""
        if window is None:
            raise HTTPException(422, "Which window asks? The page says so with X-Window.")
        until = time.monotonic() + game.GOODBYE_S  # the goodbye of a page may come after the next order
        while True:
            if p := next((p for p in self.places if p.window == window), None):
                return p
            free = [p for p in self.places if not p.taken(window) and p.ready.is_set()]
            if free:
                p = max(free, key=Place.idle_s)
                p.window = window  # without an ``await`` in between, nobody else can take it
                p.kept_until = asyncio.get_running_loop().time() + game.LOADING_S
                return p
            if forgotten := [p for p in self.places if p.player and p.idle_s() > self.idle_s]:
                await max(forgotten, key=Place.idle_s).let_go("Nothing has happened here for a while, and somebody else wanted to race. Go back to the menu to race again.")
                continue
            if time.monotonic() > until:
                raise HTTPException(409, f"All {self.limit} places are taken: races are open or being prepared in other windows. Try again when one of them has been left.")
            await asyncio.sleep(0.05)

    def driving(self, attempt: str) -> Place | None:
        return next((p for p in self.places if p.order.get("attempt") == attempt or p.status.get("attempt") == attempt), None)

    def taken(self, window=None) -> bool:
        return any(p.taken(None) for p in self.places)

    def close(self):
        self.closing = True
        for x in (*self.places, self.builder, *([self.shared] if self.shared else [])):
            x.link.close() if isinstance(x, Place) else x.close()
        self.store.close()


async def beat(late: array.array):
    """How long the service keeps everybody waiting: a clock that should ring every 5 ms."""
    while True:
        t = time.perf_counter()
        await asyncio.sleep(0.005)
        late.extend((t, time.perf_counter() - t - 0.005))


def create():
    app, access = game.create(), Access.from_env()
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) not in ("/v1/ready", "/v1/attempts", "/v1/attempts/{attempt}", "/v1/live", "")]  # "": the page, put back last

    @contextlib.asynccontextmanager
    async def life(app):
        house = app.state.game = House()
        late = array.array("d")
        clock = asyncio.create_task(beat(late)) if os.environ.get("APEX_PROBE") else None
        yield
        if clock:
            clock.cancel()
            processes.write_down("service", dict(late=late))
        await asyncio.gather(*house.saving, return_exceptions=True)
        house.close()

    app.router.lifespan_context = life
    house = lambda: app.state.game  # noqa: E731

    @app.get("/v1/ready")
    async def ready(request: Request):
        h = house()
        up = h.ready.is_set() and not h.dead
        inside = {}
        if local(request.headers.get("host")):  # playing: as today, for the update that waits
            inside = dict(playing=h.taken(), limit=h.limit, builds=len(h.built_s), places=[dict(taken=p.taken(None), connected=p.player is not None, up=p.ready.is_set(), idle_s=round(p.idle_s(), 1)) for p in h.places])
        return JSONResponse(dict(ready=up, **inside), 200 if up or access.origin is None else 503)

    @app.post("/v1/attempts")
    async def attempts(order: game.Order, x_window: str | None = Header(None, max_length=64)):
        await house().ready.wait()
        p = await house().place_for(x_window)
        return await p.prepare(order, x_window)

    @app.get("/v1/attempts/{attempt}")
    async def attempt(attempt: str):
        p = house().driving(attempt)
        if p is None:
            raise HTTPException(404, "another race has been started since")
        if p.kept_until:
            p.keep()
        return p.status

    @app.websocket("/v1/live")
    async def live(ws: WebSocket):
        if not access.right_place(ws.headers, acts=True) or not access.signed_in(ws.cookies):
            return await ws.close(4403, "only from its own page")
        await ws.accept()
        g = house().driving(ws.query_params.get("attempt", ""))
        if g is None:
            return await ws.close(4410, "Another race has been started since")
        if g.player is not None:
            return await ws.close(4409, "This race is already open in another window")
        me, mine = game.Player(ws), g.order.get("attempt")
        g.player, g.kept_until = me, 0.0
        sender = asyncio.create_task(me.send_forever())
        try:
            while True:
                m = json.loads(await ws.receive_text())
                kind = m.get("type") if isinstance(m, dict) else None
                if kind == "input":
                    g.link.send("input", m)
                elif kind == "ping":
                    me.event(dict(v=1, type="pong", t=m.get("t")))
                elif kind in ("start", "resume"):
                    g.link.send(kind)
                elif kind == "leave":
                    g.link.send(kind, mine)
                elif kind in ("restart", "suspend"):
                    g.link.send(kind, str(m.get("key" if kind == "restart" else "reason", ""))[:40])
        except (WebSocketDisconnect, json.JSONDecodeError, RuntimeError):
            pass
        finally:
            sender.cancel()
            if g.player is me:  # otherwise the place has somebody else by now
                g.player = None
                g.link.send("leave", mine)

    if os.environ.get("APEX_PROBE"):

        @app.post("/v1/bench/save")
        async def save_one():
            """A lap ends somewhere, the same way as in Game.save."""
            from backend.paths import data_dir
            from backend.race.recording import unpack

            if not hasattr(app.state, "lap"):
                app.state.lap = await asyncio.to_thread(unpack, next((data_dir() / "ghosts").glob("[!.]*")).read_bytes())
            table, meta = app.state.lap
            about = dict(mode="race", handling="simcade", record_class="made", event=dict(meta["event"], key="made"), outcome="finished", valid=True, reason=None, ranked=True, laps=[], lap_time=meta["lap_time"],
                         splits=meta["splits"], complete=True, ghost=None, ghost_meta=None)
            return await asyncio.to_thread(house().store.add, os.urandom(6).hex(), about, table.copy())

    if game.STATIC.is_dir():
        app.mount("/", game.StaticFiles(directory=game.STATIC, html=True))
    return app


if __name__ == "__main__":
    import uvicorn

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8027)
    a = p.parse_args()
    os.environ.setdefault("CAR_GAME_STALE_INPUT_MS", "400")  # as car-game serve
    uvicorn.run("prototypes.sessions.server:create", factory=True, host="127.0.0.1", port=a.port, log_level="warning", ws_per_message_deflate=False, ws_ping_interval=4, ws_ping_timeout=4, timeout_graceful_shutdown=5)
