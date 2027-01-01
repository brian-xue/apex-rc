"""App-only process entry. The launcher owns stdin. Workers use macOS spawn."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import http.client
import importlib.machinery
import importlib.util
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
HOST = "127.0.0.1"
FIRST_PORT = 18217
TIMEOUT = 90


def validate():
    manifest = json.loads((ROOT / "build.json").read_bytes())
    if manifest["format"] != 1 or manifest["python"] != sys.version.split()[0]:
        raise RuntimeError("Incompatible application format or Python")
    for name, expected in manifest["files"].items():
        path = ROOT / name
        if not path.resolve().is_relative_to(ROOT) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Damaged application file {name}")
    from backend.adapters.pilot import runtime

    if runtime is None or runtime.engine != manifest["engine"] or runtime.software["export"] != manifest["racing"]:
        raise RuntimeError("Wrong numerical runtime")
    if runtime.engine == "cython":
        for module in ("pilot.riccati_core", "pilot.constraints"):
            spec = importlib.util.find_spec(module)
            if not spec or not isinstance(spec.loader, importlib.machinery.ExtensionFileLoader):
                raise ImportError(f"Missing native implementation of {module}")


def bind(previous: int | None) -> socket.socket:
    # Keep the same browser origin when possible. Bind exactly once, through handoff to uvicorn.
    for port in dict.fromkeys([previous, *range(FIRST_PORT, FIRST_PORT + 20), 0]):
        if port is None:
            continue
        sock = socket.socket()
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((HOST, port))
            sock.listen()
            return sock
        except OSError:
            sock.close()
            if port == 0:
                raise
    raise RuntimeError("Cannot bind a local port")


def port_in(file: Path):
    try:
        port = int(file.read_text())
        return port if 1024 <= port <= 65535 else None
    except (OSError, ValueError):
        return None


def join(session: Path, announce):
    # The lock is owned by another launch of this profile. Do not start another database writer.
    for _ in range(TIMEOUT * 10):
        port = port_in(session)
        if port:
            client = http.client.HTTPConnection(HOST, port, timeout=0.5)
            try:
                client.request("GET", "/v1/ready")
                if json.loads(client.getresponse().read()).get("ready") is True:
                    announce(port, True)
                    return
            except (OSError, http.client.HTTPException, ValueError):
                pass
            finally:
                client.close()
        time.sleep(0.1)
    raise RuntimeError("The existing instance did not become ready")


async def play(sock, session, announce):
    import uvicorn

    from backend.paths import write_atomically
    from backend.service.app import create

    app = create()
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws_per_message_deflate=False))
    port = sock.getsockname()[1]

    def watch_launcher():
        # Both Quit and unexpected launcher death close the only write end.
        os.read(0, 1)
        server.should_exit = True

    threading.Thread(target=watch_launcher, daemon=True).start()
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        deadline = time.monotonic() + TIMEOUT
        while not task.done() and not server.should_exit:
            if server.started and app.state.game.up:
                write_atomically(session.with_name("port"), str(port).encode())
                write_atomically(session, str(port).encode())
                announce(port, False)
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("The simulation did not start")
            await asyncio.sleep(0.025)
        await task
    finally:
        server.should_exit = True
        if not task.done():
            await task
        session.unlink(missing_ok=True)


def main():
    profile = Path(os.environ["CAR_GAME_HOME"])
    session = profile / "running"
    ready = Path(sys.argv[1])

    def announce(port, joined):
        temp = ready.with_suffix(".tmp")
        temp.write_text(json.dumps(dict(port=port, joined=joined)))
        temp.replace(ready)

    with (profile / "player.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return join(session, announce)
        session.unlink(missing_ok=True)
        validate()
        import uvloop

        with bind(port_in(profile / "port")) as sock, asyncio.Runner(loop_factory=uvloop.new_event_loop) as loop:
            loop.run(play(sock, session, announce))


if __name__ == "__main__":
    main()
