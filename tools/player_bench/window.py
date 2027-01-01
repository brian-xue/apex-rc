"""Exercise Launch Services, the actual AppKit window and its normal termination delegate.

Use a unique empty test profile and keep the launch in the background. This probe
suppresses the default-browser handoff to avoid taking over the user's browser.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

from drive import take_sample
from launch import children, wait_for

parser = argparse.ArgumentParser()
parser.add_argument("app", type=Path)
parser.add_argument("profile", type=Path)
args = parser.parse_args()
app, profile = args.app.resolve(), args.profile.resolve()
profile.mkdir()
binary = app / "Contents/MacOS/ApexRC"
command = ["--window-test", "--profile", str(profile)]
pattern = "^" + re.escape(" ".join([str(binary), *command])) + "$"


def owning_launcher():
    found = subprocess.run(["/usr/bin/pgrep", "-f", pattern], capture_output=True, text=True)
    return list(map(int, found.stdout.split()))


launch = subprocess.Popen(["/usr/bin/open", "-g", "-n", "-W", app, "--args", *command])
pids = []
try:
    port = wait_for(launch, lambda: int((profile / "running").read_text()), lambda p: 1024 <= p < 65536)
    (pid,) = owning_launcher()
    (game,) = children(pid)
    pids = [pid, game, *children(game)]
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/ready", timeout=3) as response:
        assert json.load(response)["ready"]
    print("Window service ready", port, "processes", len(pids), flush=True)
finally:
    for own_pid in owning_launcher():
        os.kill(own_pid, signal.SIGTERM)
    launch.wait(timeout=35)
assert launch.returncode == 0 and not (profile / "running").exists()
time.sleep(1)
assert not take_sample(pids)["processes"]
print("Launch Services returned, no live processes")
