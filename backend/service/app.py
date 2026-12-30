"""HTTP and WebSocket for one player: on this computer, or deployed and signed in (see access.py).

    GET  /v1/catalog                      tracks, opponents, settings, versions
    GET  /v1/tracks/{name}/preview        the shape of a track, for the menu
    GET  /v1/assets/{kind}/{id}           a course, ghost or replay. It never changes
    POST /v1/attempts                     prepare a race -> {"attempt", "status"}. 409 while another window has one
    GET  /v1/best                         the personal best under given conditions
    GET  /v1/results/{replay}/telemetry   a lap as CSV and JSON, in the format of the research project
    GET  /v1/attempts/{id}                its status and, once ready, everything the client has to load
    WS   /v1/live                         input up, states and events down

Deployed, also /login, and GET /v1/ready says 503 as long as nobody can play.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import signal
from typing import Literal
from urllib.parse import parse_qs

import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..paths import MAPS, REPO, asset
from ..records.export import export
from ..records.store import Store
from .access import COOKIE, SESSION_S, Access, local
from .link import Link

STATIC = REPO / "backend/service/static"
LOGIN = REPO / "backend/service/login.html"
LOADING_S, OPENING_S = 3.0, 10.0  # a page asks for the race it has ordered many times a second, or once if it is hidden. Then it loads course and ghost, and connects
GOODBYE_S = 1.0  # how long an order waits for the player to leave: the goodbye of a page may arrive after its next order


class DriverOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    controller: str = "slip-mpc"
    seed: int | None = None
    line: str = "L0"
    v_cap: float = 8.4
    a_acc: float = 4.0
    a_dec: float = 4.0
    a_lat: float = 4.93906
    weights: dict[str, float] | None = None


class Opponent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: str | None = None
    driver: DriverOrder | None = None
    replay: str | None = Field(None, pattern="^[0-9a-f]{16}$")


class Assist(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["off", "speed", "steering", "coach"] = "off"
    pace: float = Field(0.6, ge=0.5, le=1.0)
    guides: list[Literal["line", "speed", "steering", "cues", "sound"]] = Field(default_factory=lambda: ["line", "speed", "steering", "cues", "sound"], max_length=10)


class Keyboard(BaseModel):
    """What the keys do, see simulation/keyboard.py. 1 is the standard."""

    model_config = ConfigDict(extra="forbid")
    preset: Literal["beginner", "smooth", "standard", "aggressive", "custom"] = "standard"
    steering: float = Field(1.0, ge=0.2, le=2.0)
    release: float = Field(1.0, ge=0.5, le=2.0)
    throttle: float = Field(1.0, ge=0.2, le=2.0)
    brake: Literal["immediate", "progressive"] = "immediate"
    progressive: bool = False


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["race", "practice", "personal", "watch"] = "race"
    track: str = "Austin"
    direction: Literal["forward", "reverse"] = "forward"
    grip: float = Field(1.0, ge=0.4, le=1.2)
    handling: Literal["simulation", "simcade"] = "simulation"
    power: float = Field(0.5, ge=0.3, le=0.9)  # share of the grip that a full pedal asks for
    keyboard: Keyboard = Field(default_factory=Keyboard)
    device: str = Field("", max_length=120)  # what the player steers with, for the history
    assist: Assist = Field(default_factory=Assist)
    opponent: Opponent | None = None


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
        self.link = Link(self.heard)
        self.saving: set[asyncio.Task] = set()
        self.classes: dict[tuple, asyncio.Future] = {}  # conditions -> their record class, as the simulation works it out

    async def best(self, order: Order) -> dict | None:
        """The fastest lap that a lap driven now would be ranked against, however long ago it was. Older versions of the physics or the course have other classes."""
        a = order.assist
        where = (order.track, order.direction, round(order.grip, 3), order.handling, a.mode, round(a.pace, 2) if a.mode == "speed" else 0.6)
        await asyncio.gather(*self.saving, return_exceptions=True)  # the lap that has just ended counts, too
        if not self.store.any_best(*where[:5]):
            return None
        if (f := self.classes.get(where)) is None:
            f = self.classes[where] = asyncio.get_running_loop().create_future()
            self.link.send("class", where)
        try:
            mine = await asyncio.wait_for(asyncio.shield(f), 20)
        except TimeoutError as e:
            raise HTTPException(503, "The simulation is busy with a race.") from e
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
        self.link.send("prepare", d)
        return self.status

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
        elif kind == "class":
            if (f := self.classes.get(m[1])) and not f.done():
                f.set_result(m[2])
        elif kind == "ready":
            self.catalog = m[1]
            self.ready.set()
        elif kind == "status" and self.status.get("attempt") == m[1]:
            self.status = dict(self.status, text=m[2])
        elif kind == "prepared" and self.status.get("attempt") == m[1]["attempt"]:
            self.status = dict(status="ready", **m[1], best=self.store.best(m[1]["record_class"]))
        elif kind == "failed" and self.status.get("attempt") == m[1]:
            self.status = dict(self.status, status="failed", text=m[2])
        elif kind == "died":
            self.dead = True
            for f in self.classes.values():
                if not f.done():
                    f.set_result(None)
            text = "The simulation has stopped. " + ("It is being started again. Try again in a moment." if self.supervised else "Restart car-game.")
            self.status = dict(self.status, status="failed", text=text)
            if self.player:
                self.player.event(dict(v=1, type="event", event="died", reason=text))
            if self.supervised:  # nobody sits at this computer to do it. The player hears of it first
                asyncio.get_running_loop().call_later(1, os.kill, os.getpid(), signal.SIGTERM)

    async def save(self, attempt: str, meta: dict, table: np.ndarray):
        try:
            out = await asyncio.to_thread(self.store.add, attempt, meta, table)
        except Exception as e:  # noqa: BLE001 - disk full, for example: the player keeps the old best and is told
            out = dict(saved=False, error=str(e))
        if self.player:
            self.player.event(dict(v=1, type="saved", attempt=attempt, **out))

    def close(self):
        self.link.close()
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


def create() -> FastAPI:
    access = Access.from_env()
    deployed = access.origin is not None

    @contextlib.asynccontextmanager
    async def life(app: FastAPI):
        app.state.game = Game(supervised=deployed)
        yield
        await asyncio.gather(*app.state.game.saving, return_exceptions=True)  # a lap that has just ended
        app.state.game.close()

    app = FastAPI(title="car-game", lifespan=life, docs_url=None, redoc_url=None, openapi_url="/v1/openapi.json")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path, looks = request.url.path, request.method in ("GET", "HEAD")
        if deployed and looks and path == "/v1/ready" and local(request.headers.get("host")):
            return await call_next(request)  # the health check of the container
        if not access.right_place(request.headers, acts=not looks):
            return JSONResponse(dict(detail="only from its own page" if deployed else "only from this computer"), 403)
        if path not in ("/login", "/v1/ready") and not access.signed_in(request.cookies):
            if looks and "text/html" in request.headers.get("accept", ""):
                return RedirectResponse("/login", 303)
            return JSONResponse(dict(detail="Sign in first."), 401)
        return await call_next(request)

    def game() -> Game:
        return app.state.game

    @app.get("/v1/ready")
    async def ready(request: Request):
        up = game().ready.is_set() and not game().dead
        inside = dict(playing=game().taken(None)) if local(request.headers.get("host")) else {}  # for an update, which waits until nobody plays
        return JSONResponse(dict(ready=up, **inside), 200 if up or not deployed else 503)

    if deployed:
        page, one_at_a_time = LOGIN.read_text(), asyncio.Lock()

        def login_page(problem: str = "", status: int = 200) -> HTMLResponse:
            return HTMLResponse(page.replace("<!--problem-->", problem), status, headers={"Cache-Control": "no-store"})

        @app.get("/login")
        async def login():
            return login_page()

        @app.post("/login")
        async def sign_in(request: Request):
            body = b""
            async for part in request.stream():
                body += part
                if len(body) > 4096:
                    return login_page("That is too long.", 413)
            address = request.client.host if request.client else ""
            async with one_at_a_time:  # a flood of tries leaves the other processor to the simulation
                if not access.may_try(address):
                    return login_page("Too many wrong passwords. Try again in ten minutes.", 429)
                given = parse_qs(body.decode(errors="replace")).get("password", [""])[0]
                if not await asyncio.to_thread(access.right, given):
                    access.wrong(address)
                    return login_page("That is not the password.", 403)
            r = RedirectResponse("/", 303)
            r.set_cookie(COOKIE, access.session(), max_age=SESSION_S, secure=True, httponly=True, samesite="lax", path="/")
            return r

    @app.get("/v1/catalog")
    async def catalog():
        await game().ready.wait()
        return game().catalog

    @app.get("/v1/tracks/{name}/preview")
    async def preview(name: str):
        await game().ready.wait()
        if name not in {t["name"] for t in game().catalog["tracks"]}:
            raise HTTPException(404, "unknown track")
        f = MAPS / name / f"{name}_centerline.csv"
        if not f.is_file():
            raise HTTPException(404, "this map is not installed")
        p = np.loadtxt(f, delimiter=",", comments="#", usecols=(0, 1))[::4]
        return dict(points=np.round(p, 2).ravel().tolist(), length=round(float(np.hypot(*np.diff(np.r_[p, p[:1]], axis=0).T).sum()), 1))

    @app.get("/v1/assets/{kind}/{name}")
    async def assets(kind: str, name: str):
        try:
            f = asset(kind, name)
        except ValueError as e:
            raise HTTPException(404, "no such asset") from e
        if not f.is_file():
            raise HTTPException(404, "no such asset")
        return FileResponse(f, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "public, max-age=31536000, immutable"})

    @app.post("/v1/attempts")
    async def attempts(order: Order, x_window: str | None = Header(None, max_length=64)):
        await game().ready.wait()
        return await game().prepare(order, x_window)

    @app.get("/v1/attempts/{attempt}")
    async def attempt(attempt: str):
        s = game().status
        if s.get("attempt") != attempt:
            raise HTTPException(404, "another race has been started since")
        if game().kept_until:  # nobody has connected yet
            game().keep()
        return s

    @app.get("/v1/results")
    async def results(limit: int = 200, bests: bool = False):
        return dict(results=game().store.bests() if bests else game().store.history(min(max(limit, 1), 1000)))

    @app.get("/v1/best")
    async def best(track: str, direction: str = "forward", grip: float = 1.0, handling: str = "simulation", assist: str = "off", pace: float = 0.6):
        try:
            order = Order(track=track, direction=direction, grip=grip, handling=handling, assist=Assist(mode=assist, pace=pace))
        except ValidationError as e:
            raise HTTPException(422, "no such conditions") from e
        await game().ready.wait()
        return dict(best=await game().best(order))

    @app.delete("/v1/results/{replay}")
    async def forget(replay: str):
        if not game().store.remove(replay):
            raise HTTPException(404, "no such lap")
        return dict(removed=True)

    @app.get("/v1/results/{replay}/telemetry")
    async def telemetry(replay: str):
        try:
            data = asset("replays", replay).read_bytes()
        except (ValueError, OSError) as e:
            raise HTTPException(404, "no such lap") from e
        try:
            name, z = await asyncio.to_thread(export, data)
        except (ValueError, KeyError, OSError) as e:
            raise HTTPException(422, "the recording is damaged") from e
        return Response(z, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})

    @app.websocket("/v1/live")
    async def live(ws: WebSocket):
        if not access.right_place(ws.headers, acts=True) or not access.signed_in(ws.cookies):
            return await ws.close(4403, "only from its own page, signed in" if deployed else "only from this computer")
        await ws.accept()
        g = game()
        if g.player is not None:
            return await ws.close(4409, "The game is already open in another window")
        if ws.query_params.get("attempt", g.order.get("attempt")) != g.order.get("attempt"):
            return await ws.close(4410, "Another race has been started since")
        me, mine = Player(ws), g.order.get("attempt")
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
            g.player = None
            g.link.send("leave", mine)  # the page starts anew after a lost connection; laps of a practice are saved

    if STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
