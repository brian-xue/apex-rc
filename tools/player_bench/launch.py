"""Native launcher and main CLI comparison. Use a new directory for each installation."""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from drive import take_sample

clock = time.perf_counter
WEB = Path(__file__).resolve().parents[2] / "web/e2e"


def restricted(app, args):
    # macOS sandbox is an extra test boundary. Only the harness can use build tools.
    python = app / "Contents/Resources/player/bin/python3.11"
    native = app / "Contents/MacOS/ApexRC"
    profile = (
        '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))'
        '(allow network-outbound (remote ip "localhost:*"))(deny process-exec)'
        f'(allow process-exec (literal "{native}") (literal "{python}"))'
        f'(deny file-write* (subpath "{app}"))'
    )
    for path in [Path("/Users"), Path("/opt/homebrew"), Path(__file__).resolve().parents[2]]:
        if not app.is_relative_to(path):
            profile += f'(deny file-read* (subpath "{path}"))'
    return ["/usr/bin/sandbox-exec", "-p", profile, native, *args]


def children(pid):
    proc = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, text=True)
    return sorted(map(int, proc.stdout.split()))


def wait_for(process, function, done):
    deadline = clock() + 115
    while clock() < deadline and process.poll() is None:
        try:
            result = function()
            if done(result):
                return result
        except (ConnectionRefusedError, urllib.error.URLError, FileNotFoundError, ValueError):
            pass
        time.sleep(0.01)
    raise RuntimeError(f"Startup or preparation failed, exit {process.poll()}")


def run(app, workspace, round_, conflict=False, browser=(), abrupt=False, map_home=None):
    local = (app / ".venv").is_dir()
    profile = workspace / "data"
    log = workspace / f"launch-{round_}.txt"
    home = map_home if local else workspace
    env = dict(
        HOME=str(home),
        TMPDIR=str(workspace),
        PATH="/usr/bin:/bin" if local else "/no-tools",
        LANG="en_US.UTF-8",
        CAR_GAME_HOME=str(profile),
    )
    if local:
        env.update(PYTHONPYCACHEPREFIX=str(workspace / "pyc"), NUMBA_CACHE_DIR=str(workspace / "jit"))
        if round_ == 1:
            # Match an installed developer copy immediately after setup. All maps already present.
            subprocess.run(
                [app / ".venv/bin/car-game", "setup", "--no-client"],
                cwd=app,
                env=env,
                check=True,
                stdout=subprocess.DEVNULL,
            )
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        command = [app / ".venv/bin/car-game", "play", "--no-browser", "--port", str(port)]
    else:
        command = restricted(app, ["--no-browser", "--profile", profile])

    def request(path, order=None):
        req = urllib.request.Request(
            url + "/v1/" + path,
            headers={"Content-Type": "application/json", "X-Window": "test"},
            data=json.dumps(order).encode() if order else None,
        )
        with urllib.request.urlopen(req, timeout=3) as response:
            return json.load(response)

    def prepare():
        record = request(
            "attempts", dict(track="Austin", mode="race", direction="forward", grip=1, opponent={"level": "expert"})
        )
        ready = wait_for(proc, lambda: request("attempts/" + record["attempt"]), lambda r: r["status"] != "preparing")
        assert ready["status"] == "ready", ready
        return ready

    with socket.socket() as busy, log.open("x") as output:
        if conflict:
            busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            busy.bind(("127.0.0.1", 18217))
            busy.listen()
        t0 = clock()
        proc = subprocess.Popen(command, env=env, cwd=workspace, stdout=output, stderr=subprocess.STDOUT)
        pids = []
        try:
            if not local:
                text = wait_for(proc, log.read_text, lambda v: "Ready: http://127.0.0.1:" in v)
                port = int(text.split("Ready: http://127.0.0.1:")[1].split()[0])
                assert not conflict or port != 18217
            url = f"http://127.0.0.1:{port}"
            wait_for(proc, lambda: request("ready"), lambda obj: obj["ready"])
            menu = clock() - t0
            pid = proc.pid if local else children(proc.pid)[0]
            workers = children(pid)
            assert len(workers) == 4
            pids = [pid, *workers] if local else [proc.pid, pid, *workers]
            result = dict(round=round_, native=not local, port=port, menu=menu, idle=take_sample(pids))
            if conflict:
                duplicate = subprocess.run(command, env=env, cwd=workspace, capture_output=True, text=True, timeout=120)
                assert duplicate.returncode == 0 and "Already running: " + url in duplicate.stdout, duplicate
                assert children(proc.pid) == [pid] and children(pid) == workers
                result["duplicate"] = duplicate.stdout.strip()
            if browser:
                for script in browser:
                    print(script, flush=True)
                    with (workspace / f"{script}.txt").open("x") as report:
                        argv = [WEB / "drive.mjs", "lap", "1"] if script == "lap" else [WEB / f"{script}.mjs"]
                        subprocess.run(
                            ["node", *argv, url],
                            cwd=workspace,
                            check=True,
                            stdout=report,
                            stderr=subprocess.STDOUT,
                            timeout=390,
                        )
            else:
                t1 = clock()
                first = prepare()
                t2 = clock()
                again = prepare()
                t3 = clock()
                assert first["ghost"] == again["ghost"] and first["ghost_meta"]["solver_fallbacks"] == 0
                result.update(
                    prepare=t2 - t1,
                    total=t2 - t0,
                    cached=t3 - t2,
                    memory=take_sample(pids),
                    ghost=first["ghost"],
                    course=first["course"],
                    lap=first["ghost_meta"]["lap_time"],
                )
        finally:
            stop = clock()
            if proc.poll() is None:
                if abrupt and not local:
                    proc.kill()
                else:
                    proc.terminate()
            proc.wait(timeout=30)
            while take_sample(pids)["processes"] and clock() - stop < 15:
                time.sleep(0.05)
            assert not take_sample(pids)["processes"], "orphaned service"
        result.update(stop=clock() - stop, exit=proc.returncode, orphaned=False)
        if not local:
            assert proc.returncode == (-9 if abrupt else 0)
            assert not (profile / "running").exists()
            assert "Traceback" not in (profile / "Launch.log").read_text()
        print(json.dumps(result), flush=True)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--map-home", type=Path)
    parser.add_argument("--lifecycle", action="store_true")
    parser.add_argument("--browser", nargs="+")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    app, workspace = args.app.resolve(), args.output.resolve()
    if (app / ".venv").exists() and not args.map_home:
        parser.error("main requires an isolated --map-home")
    if args.lifecycle:
        first = run(app, workspace, 1, conflict=True)
        second = run(app, workspace, 2, abrupt=True)
        third = run(app, workspace, 3)
        for key in ("port", "ghost", "course"):
            assert first[key] == second[key] == third[key]
    else:
        for i in range(1, 2 if args.browser else 3):
            run(app, workspace, i, browser=args.browser, map_home=args.map_home)
