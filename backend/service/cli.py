"""car-game play: start the game. car-game setup: get what it needs, once."""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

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


def play(a) -> int:
    from .app import STATIC

    for variable, name in (("CAR_GAME_MPC", a.mpc), ("CAR_GAME_POLICY", a.policy)):  # see adapters/pilot/drivers.py. The simulation process inherits them
        if name:
            os.environ[variable] = name
    if os.environ.get("CAR_GAME_POLICY") == "sb3" and importlib.util.find_spec("stable_baselines3") is None:
        print("--policy sb3 needs PyTorch. Run: uv run --group reference car-game setup --reference, and then: uv run --group reference car-game play --policy sb3", file=sys.stderr)
        return 1

    if not (STATIC / "index.html").is_file() and not a.api_only:
        print("The client has not been built. Run: uv run car-game setup", file=sys.stderr)
        return 1
    if not (MAPS / "Austin/Austin_centerline.csv").is_file():
        print("The map of Austin is missing. Run: uv run car-game setup", file=sys.stderr)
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
    q.add_argument("--mpc", choices=("fast", "equality", "reference"), help="who computes the AI's MPC (default: fast). equality prepares ghosts sooner. See docs/backends.md")
    q.add_argument("--policy", choices=("numpy", "sb3"), help="who evaluates the learned steering (default: numpy). sb3 needs PyTorch")
    q = s.add_parser("setup", help="get maps and build the client")
    q.add_argument("--track", action="append", default=[], help="install only Austin and this map (may be repeated). Without it: all 22, 7 MB")
    q.add_argument("--no-policies", action="store_true", help=argparse.SUPPRESS)  # of older versions: the policies come with vendor/racing now
    q.add_argument("--reference", action="store_true", help="also get the policies for --policy sb3")
    q.add_argument("--no-client", action="store_true")
    a = p.parse_args()
    return play(a) if a.what == "play" else setup(a)


if __name__ == "__main__":
    sys.exit(main())
