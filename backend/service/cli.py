"""car-game play: start the game. car-game setup: get what it needs, once."""

from __future__ import annotations

import argparse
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

    if not (STATIC / "index.html").is_file() and not a.api_only:
        print("The client has not been built. Run: car-game setup", file=sys.stderr)
        return 1
    if not (MAPS / "Austin/Austin_centerline.csv").is_file():
        print("The map of Austin is missing. Run: car-game setup", file=sys.stderr)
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
    """Maps, policies and the client. Everything that is already here is left alone."""
    from ..adapters.pilot import lines
    from ..adapters.pilot.drivers import policies, policy_dir

    want = lines.tracks() if a.all_tracks else sorted({"Austin", *a.track})
    if unknown := set(want) - set(lines.tracks()):
        print(f"Unknown track: {', '.join(sorted(unknown))}. There are {', '.join(lines.tracks())}.", file=sys.stderr)
        return 1
    for t in want:
        if lines.installed(t):
            print(f"map {t}: here")
            continue
        from gymkhana.envs.track.track_utils import find_track_dir

        find_track_dir(t)  # Gym-Khana downloads it
        print(f"map {t}: installed")
    if not a.no_policies:
        from pilot import checkpoints

        if missing := [s for s, ok in policies().items() if not ok]:
            policy_dir().mkdir(parents=True, exist_ok=True)
            checkpoints.download(RELEASE, policy_dir(), missing)  # keeps a file only if its SHA-256 is right
        print("policies: " + ", ".join(f"seed {s} {'here' if ok else 'missing'}" for s, ok in policies().items()))
    if not a.no_client:
        npm = shutil.which("npm")
        if npm is None:
            print("Building the client needs Node.js with npm.", file=sys.stderr)
            return 1
        subprocess.run([npm, "ci"], cwd=REPO / "web", check=True)
        subprocess.run([npm, "run", "build"], cwd=REPO / "web", check=True)
    print(f"Done. Data goes to {data_dir()}. Start with: car-game play")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="car-game", description=__doc__)
    s = p.add_subparsers(dest="what", required=True)
    q = s.add_parser("play", help="start the game and open the browser")
    q.add_argument("--port", type=int, default=PORT)
    q.add_argument("--no-browser", action="store_true")
    q.add_argument("--api-only", action="store_true", help="without the client, for development with Vite")
    q = s.add_parser("setup", help="get maps and policies and build the client")
    q.add_argument("--track", action="append", default=[], help="install this map too (may be repeated)")
    q.add_argument("--all-tracks", action="store_true")
    q.add_argument("--no-policies", action="store_true")
    q.add_argument("--no-client", action="store_true")
    a = p.parse_args()
    return play(a) if a.what == "play" else setup(a)


if __name__ == "__main__":
    sys.exit(main())
