"""macOS paired runs. Use a new output directory every time, preserving failures."""

import argparse
import ctypes
import json
import os
import socket
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE.parents[1] / "web/e2e"


def take_sample(pids):
    # Darwin rusage_info_v2 in sys/resource.h and HOST_CPU_LOAD_INFO in mach/host_info.h.
    lib = ctypes.CDLL(None)
    ticks = (ctypes.c_uint32 * 4)()
    count = ctypes.c_uint32(4)
    if lib.host_statistics(lib.mach_host_self(), 3, ticks, ctypes.byref(count)):
        raise RuntimeError("host_statistics")
    values = []
    for pid in pids:
        b = (ctypes.c_uint64 * 20)()
        if not lib.proc_pid_rusage(pid, 2, ctypes.byref(b)):
            values.append(dict(pid=pid, cpu_ns=b[2] + b[3], pageins=b[6], rss=b[8], footprint=b[9]))
    # VM_STATISTICS64_REV1 cumulative page counters through swapouts.
    # Use a generous buffer for current SDKs and only decode the stable prefix.
    vm = (ctypes.c_uint64 * 64)()
    words = ctypes.c_uint32(ctypes.sizeof(vm) // 4)
    pressure = {}
    if not lib.host_statistics64(lib.mach_host_self(), 4, ctypes.byref(vm), ctypes.byref(words)) and words.value >= 32:
        pressure = dict(
            pageins=vm[4], pageouts=vm[5], decompressions=vm[12], compressions=vm[13], swapins=vm[14], swapouts=vm[15]
        )
    return dict(epoch=time.time(), host_ticks=list(ticks), load=os.getloadavg(), processes=values, host_vm=pressure)


def measurements(tests, game, pids, out, url):
    failures = []
    for test in tests:
        name, _, amount = test.partition("=")
        if name not in ("endurance", "latency", "retries", "lap", "faults"):
            raise ValueError(test)
        run_env = {**os.environ, "APEX_PROBE": "1"}
        run_env.pop("SESSION", None)
        cmd = ["node", WEB / "drive.mjs", name, amount, url] if name != "faults" else ["node", WEB / "faults.mjs", url]
        print(test, time.ctime(), flush=True)
        with (out / f"{name}.txt").open("x") as report, (out / f"{name}.jsonl").open("x") as metrics:
            with subprocess.Popen(cmd, cwd=out, env=run_env, stdout=report, stderr=subprocess.STDOUT) as browser:
                try:
                    limit = time.monotonic() + max(420, 60 * int(amount or 30) + 120 if name == "endurance" else 420)
                    while browser.poll() is None:
                        print(json.dumps(take_sample(pids)), file=metrics, flush=True)
                        if time.monotonic() > limit or game.poll() is not None:
                            raise TimeoutError(test)
                        time.sleep(1)
                finally:
                    if browser.poll() is None:
                        browser.terminate()
            if browser.returncode:
                failures.append((test, browser.returncode))
        print((out / f"{name}.txt").read_text().splitlines()[-1:], flush=True)
    if failures:
        raise RuntimeError(f"Browser failures {failures}")


def checked_run(folder, run, args):
    """Record interruptions and teardown failures even if all browser logs look complete."""
    folder.mkdir(parents=True)
    status = folder / "run-status"
    status.write_text("incomplete\n")
    run(args)
    status.write_text("complete\n")


def run(args):
    out = args.output.resolve()
    root = args.root.resolve()
    local = (root / ".venv").is_dir()
    py = root / (".venv/bin/python" if local else "bin/python3.11")
    home = args.map_home.resolve() if local else out / "home"
    if local and not (home / ".gymkhana/maps/Austin").is_dir():
        raise ValueError("pass an isolated, populated --map-home for main")
    home.mkdir(exist_ok=True)
    env = dict(
        HOME=str(home),
        TMPDIR=str(out),
        CAR_GAME_HOME=str(out / "data"),
        APEX_TEST_ROOT=str(root),
        APEX_WORKER_LOG=str(out / "worker.jsonl"),
        LANG="en_US.UTF-8",
        PATH="/usr/bin:/bin" if local else "/no-tools",
    )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with (out / "server.log").open("w") as server:
        command = [py, "-IB", HERE / "observe.py", "play", "--no-browser", "--port", str(port)]
        game = subprocess.Popen(command, cwd=out, env=env, stdout=server, stderr=subprocess.STDOUT)
    try:
        for _ in range(900):
            if game.poll() is not None:
                raise RuntimeError((out / "server.log").read_text()[-1500:])
            if "Ready: " + url in (out / "server.log").read_text():
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("service startup")
        children = list(map(int, subprocess.check_output(["pgrep", "-P", str(game.pid)]).split()))
        if len(children) != 4:
            raise RuntimeError(children)
        measurements(args.tests, game, [game.pid, *children], out, url)
    finally:
        if game.poll() is None:
            game.terminate()
        game.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("tests", nargs="+")
    parser.add_argument("--map-home", type=Path)
    args = parser.parse_args()
    checked_run(args.output, run, args)
