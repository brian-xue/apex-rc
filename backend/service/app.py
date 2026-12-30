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
import pathlib
import sys
from urllib.parse import parse_qs

import numpy as np
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from ..paths import MAPS, REPO, asset
from .access import COOKIE, SESSION_S, Access, local
from .game import Game, Player
from .link import Refused
from .orders import Assist, Order

STATIC = REPO / "backend/service/static"
LOGIN = REPO / "backend/service/login.html"


def shape(centerline: pathlib.Path) -> dict:
    p = np.loadtxt(centerline, delimiter=",", comments="#", usecols=(0, 1))[::4]
    return dict(points=np.round(p, 2).ravel().tolist(), length=round(float(np.hypot(*np.diff(np.r_[p, p[:1]], axis=0).T).sum()), 1))


def create() -> FastAPI:
    access = Access.from_env()
    deployed = access.origin is not None

    @contextlib.asynccontextmanager
    async def life(app: FastAPI):
        sys.setswitchinterval(0.001)  # a thread that reads old laps gives way to the states of a race after 1 ms, not 5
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
        return await asyncio.to_thread(shape, f)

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
    def results(limit: int = 200, bests: bool = False):  # in a thread, and without FastAPI's own way to JSON: 200 laps held up a race for 70 ms
        return JSONResponse(dict(results=game().store.bests() if bests else game().store.history(min(max(limit, 1), 1000))))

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
            there = asset("replays", replay).is_file()
        except ValueError:
            there = False
        if not there:
            raise HTTPException(404, "no such lap")
        try:
            name, z = await game().exported(replay)
        except Refused as e:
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
