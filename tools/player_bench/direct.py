"""Run one fixed series against the extracted native launcher without Python probes."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

from drive import checked_run, measurements, take_sample
from launch import children, restricted, wait_for


def wait_for_host(out):
    """Pre-start scheduling only. Never interrupt or discard a run because of host load."""
    with (out / "before.jsonl").open("x") as log:
        for _ in range(20):
            before = take_sample([])
            time.sleep(30)
            after = take_sample([])
            delta = [x - y for x, y in zip(after["host_ticks"], before["host_ticks"], strict=True)]
            busy = 1 - delta[2] / sum(delta)
            print(json.dumps(dict(start=before, end=after, busy=busy)), file=log, flush=True)
            if busy < 0.60:
                break


def run(args):
    out = args.output.resolve() / "player"
    wait_for_host(out)
    root = args.app.resolve()
    env = dict(
        HOME=str(out),
        TMPDIR=str(out),
        PATH="/no-tools",
        LANG="en_US.UTF-8",
    )
    command = restricted(root, ["--no-browser", "--profile", out / "data"])
    log = out / "server.log"
    with log.open("x") as stream:
        game = subprocess.Popen(command, env=env, cwd=out, stdout=stream, stderr=subprocess.STDOUT)
        pids = []
        try:
            ready = wait_for(game, log.read_text, lambda v: "Ready: http://127.0.0.1:" in v)
            url = ready.split("Ready: ")[1].split()[0]
            pid = children(game.pid)[0]
            workers = children(pid)
            if len(workers) != 4:
                raise RuntimeError("Expected four service children")
            pids = [game.pid, pid, *workers]
            measurements(["endurance=30", "latency=500", "retries=100"], game, pids, out, url)
        finally:
            if game.poll() is None:
                game.terminate()
            game.wait(timeout=30)
            time.sleep(1)
            if take_sample(pids)["processes"]:
                raise RuntimeError("Orphaned server")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir()
    checked_run(args.output / "player", run, args)
