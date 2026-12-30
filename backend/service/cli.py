"""car-game play: start the game. car-game setup: get what it needs, once. car-game serve: for others to reach, see docs/deployment.md."""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from ..backends import BACKENDS, ENV, check
from ..paths import MAPS, REPO, data_dir

RELEASE = "https://github.com/brian-xue/residual-rl-mpc-racing/releases/download/v1.0.0"
PORT = 8017


def _free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _complete(a) -> bool:
    """Is everything here that a start needs? Says what is missing."""
    from .app import STATIC

    for part, name in (("mpc", a.mpc), ("policy", a.policy)):  # the simulation process inherits them
        if name:
            os.environ[ENV[part]] = name
    try:
        check()
    except ValueError as e:
        print(e, file=sys.stderr)
        return False
    if not (STATIC / "index.html").is_file() and not a.api_only:
        print("The client has not been built. Run: uv run car-game setup", file=sys.stderr)
        return False
    if not (MAPS / "Austin/Austin_centerline.csv").is_file():
        print("The map of Austin is missing. Run: uv run car-game setup", file=sys.stderr)
        return False
    return True


def play(a) -> int:
    if not _complete(a):
        return 1
    port = next((p for p in range(a.port, a.port + 10) if _free(p)), None)
    if port is None:
        print(f"Ports {a.port} to {a.port + 9} are all in use. Choose one with --port.", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{port}"

    def wait_and_open():
        for _ in range(600):
            try:
                if b"true" in urllib.request.urlopen(f"{url}/v1/ready", timeout=2).read():
                    print(f"Ready: {url}  (Ctrl+C stops the game)", flush=True)
                    if not a.no_browser:
                        webbrowser.open(url)
                    return
            except OSError:
                pass
            time.sleep(0.1)
        print("The simulation did not start. See the messages above.", file=sys.stderr)

    import uvicorn

    threading.Thread(target=wait_and_open, daemon=True).start()
    uvicorn.run("backend.service.app:create", factory=True, host="127.0.0.1", port=port, log_level="warning", ws_per_message_deflate=False)
    return 0


def serve(a) -> int:
    """Behind a proxy that does HTTPS. Never without a password, whatever the address."""
    from .access import ORIGIN, PASSWORD_FILE, Access

    try:
        access = Access.from_env()
        if access.origin is None:
            raise ValueError(f"car-game serve needs {ORIGIN} and {PASSWORD_FILE}, see docs/deployment.md. To play on this computer: car-game play")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if not _complete(a):
        return 1
    os.environ["CAR_GAME_STALE_INPUT_MS"] = str(a.patience)  # for the simulation process

    import uvicorn

    print(f"Serving {access.origin} on {a.host}:{a.port}", flush=True)
    # The address of a player comes from the proxy, which must be the only one that reaches this port. A player who has lost the connection is gone after 8 s, not 40
    uvicorn.run("backend.service.app:create", factory=True, host=a.host, port=a.port, log_level="warning", ws_per_message_deflate=False, proxy_headers=True,
                forwarded_allow_ips="*", ws_ping_interval=4, ws_ping_timeout=4, timeout_graceful_shutdown=5)
    return 0


def password(a) -> int:
    """Asks for a password, or reads it from a pipe. Prints only its hash."""
    from .access import hashed

    given = getpass.getpass("New password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    try:
        print(hashed(given))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def session(a) -> int:
    """A session without the password, for measurements: whoever can run this on the server could change the password, too."""
    from .access import Access

    try:
        access = Access.from_env()
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    if access.origin is None:
        print("Nobody signs in to a local game.", file=sys.stderr)
        return 1
    print(access.session(a.minutes * 60))
    return 0


def backup(a) -> int:
    """Everything that was driven, as a .tar.gz on stdout. Also while the game runs: the database is copied as it is at one moment."""
    if sys.stdout.isatty():
        print("Send this to a file: car-game backup > laps.tar.gz", file=sys.stderr)
        return 1
    from ..records.backup import Inconsistent, write

    try:
        write(sys.stdout.buffer)
    except Inconsistent as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def setup(a) -> int:
    """Maps and the client. Everything that is already here is left alone."""
    from ..adapters.pilot import lines
    from ..adapters.pilot.drivers import policy_dir

    want = sorted({"Austin", *a.track}) if a.track else lines.tracks()
    if unknown := set(want) - set(lines.tracks()):
        print(f"Unknown track: {', '.join(sorted(unknown))}. There are {', '.join(lines.tracks())}.", file=sys.stderr)
        return 1
    for t in want:
        if lines.installed(t):
            print(f"map {t}: here")
            continue
        from gymkhana.envs.track.track_utils import find_track_dir

        try:
            find_track_dir(t)  # Gym-Khana downloads it
        except Exception as e:  # noqa: BLE001 - one map that cannot be had must not stop the rest
            print(f"map {t}: not installed ({e})", file=sys.stderr)
            continue
        print(f"map {t}: installed" if lines.installed(t) else f"map {t}: not complete")
    if a.reference:
        from pilot import checkpoints

        checkpoints.download(RELEASE, policy_dir())  # what is here stays. Keeps a file only if its SHA-256 is right
    if not a.no_client:
        npm = shutil.which("npm")
        if npm is None:
            print("Building the client needs Node.js with npm.", file=sys.stderr)
            return 1
        subprocess.run([npm, "ci"], cwd=REPO / "web", check=True)
        subprocess.run([npm, "run", "build"], cwd=REPO / "web", check=True)
    print(f"Done. Data goes to {data_dir()}. Start with: uv run car-game play")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="car-game", description=__doc__)
    s = p.add_subparsers(dest="what", required=True)
    q = s.add_parser("play", help="start the game and open the browser")
    q.add_argument("--port", type=int, default=PORT)
    q.add_argument("--no-browser", action="store_true")
    q.add_argument("--api-only", action="store_true", help="without the client, for development with Vite")
    q.add_argument("--mpc", choices=BACKENDS["mpc"], help="who computes the AI's MPC (default: fast). equality prepares ghosts sooner. See docs/backends.md")
    q.add_argument("--policy", choices=BACKENDS["policy"], help="who evaluates the learned steering (default: numpy). sb3 needs PyTorch")
    q = s.add_parser("setup", help="get maps and build the client")
    q.add_argument("--track", action="append", default=[], help="install only Austin and this map (may be repeated). Without it: all 22, 7 MB")
    q.add_argument("--no-policies", action="store_true", help=argparse.SUPPRESS)  # of older versions: the policies come with vendor/racing now
    q.add_argument("--reference", action="store_true", help="also get the policies for --policy sb3")
    q.add_argument("--no-client", action="store_true")
    q = s.add_parser("serve", help="for a server: behind an HTTPS proxy, with a password")
    q.add_argument("--host", default="127.0.0.1", help="the address to listen on. In a container: 0.0.0.0")
    q.add_argument("--port", type=int, default=PORT)
    q.add_argument("--patience", type=int, choices=range(150, 1001), metavar="MS", default=400,
                   help="without any input for so long, the race is paused (default: %(default)s, on this computer alone 150). Until then the car does what it was told last")
    q.add_argument("--api-only", action="store_true", help="without the client, for tests")
    q.set_defaults(mpc=None, policy=None)
    s.add_parser("password", help="make the hash for a password file")
    s.add_parser("backup", help="write all laps, ghosts and the database to stdout, as a .tar.gz. To restore it, unpack it into the data folder")
    q = s.add_parser("session", help="print the cookie of a new session, for measurements on a deployed game")
    q.add_argument("--minutes", type=int, default=120)
    a = p.parse_args()
    return dict(play=play, setup=setup, serve=serve, password=password, session=session, backup=backup)[a.what](a)


if __name__ == "__main__":
    sys.exit(main())
