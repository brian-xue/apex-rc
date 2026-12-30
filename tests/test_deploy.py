"""The scripts on the server go on only when the game itself says that nobody plays. With a Docker that only writes down what it is told, and answers over real HTTP."""

import contextlib
import http.server
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import threading
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
GAME = "apex-rc-game-1"
NOBODY, PLAYING = '{"ready": true, "playing": false}', '{"ready": true, "playing": true}'
UNCLEAR = {  # what the game says -> no reason to believe that nobody plays
    "nothing in time": None,
    "not ready": (503, NOBODY),
    "not JSON": (200, "playing: false"),
    "cut off": (200, '{"ready": true, "playing": fal'),
    "an old game that does not know": (200, '{"ready": true}'),
    "null": (200, '{"ready": true, "playing": null}'),
    "a text": (200, '{"ready": true, "playing": "false"}'),
    "a number": (200, '{"ready": true, "playing": 0}'),
}

DOCKER = r'''
import os, pathlib, re, sys, time
where, port, a = pathlib.Path(os.environ["FAKE"]), os.environ["FAKE_PORT"], sys.argv[1:]
log = lambda text: (where / "log").open("a").write(text + "\n")
gone, stopped, down = ((where / n).exists() for n in ("no-container", "stopped", "docker-is-down"))
if down:
    sys.exit(1)
if a[0] == "ps":
    print("" if gone else "apex-rc-game-1")
elif a[0] == "exec" and a[1] == "apex-rc-game-1":
    if gone or stopped:
        sys.exit(1)
    os.execvp(sys.executable, [sys.executable, "-c", a[4].replace("8017", port).replace("timeout=4", "timeout=0.4")])
elif a[0] == "exec":
    log("measures " + a[a.index("--out") + 1])
    time.sleep(float(os.environ.get("FAKE_MEASURES", 0.2)))
    sys.exit(int(os.environ.get("FAKE_SAYS", 0)) if "--checks" not in a else 0)
elif a[0] == "inspect":
    if gone:
        sys.exit(1)
    print("127.0.0.1 " if "Networks" in a[2] and not stopped else "" if "Networks" in a[2] else "apex-rc:" + (where / "runs").read_text()[:12])
elif a[0] == "cp":
    pathlib.Path(a[-1], pathlib.Path(a[-2]).name).write_text("{}")
elif a[:2] == ["compose", "-f"] and a[3] == "build" or a[0] == "build":
    log("build")
    time.sleep(float(os.environ.get("FAKE_TAKES", 0.2)))
    log("built")
elif a[:2] == ["compose", "-f"] and a[3] == "up":
    log("up")
elif a[0] == "run":
    log("run")
elif a[:2] == ["rm", "-f"]:
    log("rm " + " ".join(a[2:]))
'''
CURL = r'''
import os, sys
a = sys.argv[1:]
if any("runs.json" in z for z in a):
    print(open(os.environ["FAKE"] + "/runs.json").read())
else:
    os.execv(os.environ["FAKE_CURL"], ["curl", *("0.4" if z == "4" else z.replace(":8017", ":" + os.environ["FAKE_PORT"]) for z in a)])
'''
OTHERS = dict(  # macOS does not have them, and nobody wants to wait
    setsid="import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])",
    flock="",
    sleep="import sys, time; time.sleep(float(sys.argv[1]) / 10)",
    timeout="import subprocess, sys\ntry: sys.exit(subprocess.run(sys.argv[2:], timeout=float(sys.argv[1])).returncode)\nexcept subprocess.TimeoutExpired: sys.exit(124)",
)


def git(where, *a):
    who = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost")
    return subprocess.run(["git", "-C", str(where), *a], check=True, capture_output=True, text=True, env=dict(os.environ, **who)).stdout.strip()


class Server:
    """The VM: a version that runs, a newer one that has passed CI, and one before it. ``says``: what the game answers, or how that follows from what has been done."""

    def __init__(self, tmp, says):
        self.root, self.fake, self.says = tmp / "root", tmp / "fake", says
        repo = tmp / "repo"
        for d in (self.root / "data", self.fake, tmp / "bin", repo / "deploy/gcp", repo / "vendor/racing"):
            d.mkdir(parents=True)
        for name, code in dict(OTHERS, docker=DOCKER, curl=CURL).items():
            f = tmp / "bin" / name
            f.write_text(f"#!{sys.executable}\n{code}\n")
            f.chmod(f.stat().st_mode | stat.S_IXUSR)
        git(tmp, "init", "-q", "-b", "main", str(repo))
        for name in ("allowFilter", "allowAnySHA1InWant"):
            git(repo, "config", f"uploadpack.{name}", "true")
        (repo / "vendor/racing/x").write_text("x")
        self.commits = []
        for k in range(3):
            (repo / "deploy/compose.yaml").write_text(f"# {k}")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", str(k))
            self.commits.append(git(repo, "rev-parse", "HEAD"))
        self.before, self.runs, self.new = self.commits
        (self.root / "password").write_text("p")
        (self.root / "previous").write_text(self.before)
        (self.fake / "runs").write_text(self.runs)
        (self.fake / "runs.json").write_text(json.dumps(dict(workflow_runs=[dict(head_sha=self.new)])).replace('"head_sha": ', '"head_sha": '))
        (self.fake / "log").write_text("")
        me, self.over = self, threading.Event()

        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                z = me.says(me.log) if callable(me.says) else me.says
                if z is None:
                    return me.over.wait(5)
                self.send_response(z[0])
                self.end_headers()
                self.wfile.write(z[1].encode())

            def log_message(self, *_):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.env = dict(os.environ, PATH=f"{tmp / 'bin'}:{os.environ['PATH']}", FAKE=str(self.fake), FAKE_PORT=str(self.http.server_port), FAKE_CURL=shutil.which("curl"), APEX_ROOT=str(self.root),
                        APEX_REPOSITORY=f"file://{repo}", APEX_RUNS="http://localhost/runs.json", APEX_HOST="localhost")

    @property
    def log(self):
        return (self.fake / "log").read_text()

    @property
    def note(self):
        f = self.root / "data/update.json"
        return json.loads(f.read_text()) if f.exists() else None

    def __call__(self, script, *a, **env):
        return subprocess.run(["bash", str(REPO / "deploy/gcp" / script), *a], env=dict(self.env, **env), capture_output=True, text=True, timeout=60)

    def close(self):
        self.over.set()
        self.http.shutdown()


@pytest.fixture
def server(tmp_path):
    with contextlib.ExitStack() as s:
        def make(says):
            z = Server(tmp_path, says)
            s.callback(z.close)
            return z
        yield make


# ---------------------------------------------------------------- update.sh
@pytest.mark.parametrize("says", UNCLEAR.values(), ids=UNCLEAR)
def test_an_unclear_answer_is_no_leave_to_update(server, says):
    s = server(says)
    r = s("update.sh", "passed")
    assert r.returncode == 0 and "does not say" in r.stdout, r
    assert s.note is None  # or nobody could begin a race after half an hour of this
    for how in ((s.new,), ("back",)):
        r = s("update.sh", *how)
        assert r.returncode == 1 and "does not say" in r.stdout and "--now" in r.stdout, r
    assert s.log == "" and s.note is None and not (s.root / "passed").exists()


@pytest.mark.parametrize("what", ["stopped", "docker-is-down"])
def test_without_a_game_that_runs_nothing_is_clear_either(server, what):
    s = server((200, NOBODY))
    (s.fake / what).touch()
    assert "does not say" in s("update.sh", "passed").stdout
    assert s("update.sh", s.new).returncode == 1 and s.log == ""


@pytest.mark.parametrize("how", ["passed", "new", "back"])
def test_when_nobody_plays_the_new_version_comes(server, how):
    s = server((200, NOBODY))
    r = s("update.sh", s.new if how == "new" else how)
    assert r.returncode == 0 and "runs." in r.stdout, r
    assert s.log.split() == (["up"] if how == "back" else ["build", "built", "up"]) and s.note is None
    assert (s.root / "previous").read_text().strip() == s.runs


def test_while_somebody_plays_it_waits(server):
    s = server((200, PLAYING))
    assert "somebody plays" in s("update.sh", "passed").stdout and s.note["closed"] is False
    for how in ((s.new,), ("back",)):
        r = s("update.sh", *how)
        assert r.returncode == 1 and "Somebody plays" in r.stdout
    assert s.log == ""


@pytest.mark.parametrize("says", [(200, PLAYING), None], ids=["playing", "nothing in time"])
@pytest.mark.parametrize("how", ["new", "back"])
def test_by_hand_it_can_be_told_not_to_ask(server, says, how):
    s = server(says)
    r = s("update.sh", s.new if how == "new" else how, "--now")
    assert r.returncode == 0 and s.log.endswith("up\n"), r


def test_the_first_installation_has_nobody_to_ask(server):
    s = server(None)
    (s.fake / "no-container").touch()
    r = s("update.sh", s.new)
    assert r.returncode == 0 and s.log.split() == ["build", "built", "up"], r


@pytest.mark.parametrize("then", [(200, PLAYING), None, (200, '{"ready": true}')], ids=["playing", "nothing in time", "no such field"])
@pytest.mark.parametrize("how", ["passed", "new"])
def test_what_changes_during_the_build_ends_it(server, then, how):
    s = server(lambda log: then if "build" in log else (200, NOBODY))
    r = s("update.sh", s.new if how == "new" else how, FAKE_TAKES="25")
    assert r.returncode == (how == "new") and "build was stopped" in r.stdout, r
    assert s.log == "build\n"  # it did not get to the end, and nothing was started


@pytest.mark.parametrize("then", [(200, PLAYING), None], ids=["playing", "nothing in time"])
@pytest.mark.parametrize("how", ["passed", "new"])
def test_what_changes_after_the_build_keeps_the_old_version(server, then, how):
    s = server(lambda log: then if (s.note or {}).get("closed") else (200, NOBODY))  # the script closes the game before it asks for the last time
    r = s("update.sh", s.new if how == "new" else how)
    assert r.returncode == (how == "new") and "is built and waits" in r.stdout, r
    assert s.log.split() == ["build", "built"]
    assert s.note is None if how == "new" else s.note["closed"] is False  # nobody is locked out


# ---------------------------------------------------------------- measure.sh
@pytest.mark.parametrize("says", [(200, PLAYING), *UNCLEAR.values()], ids=["playing", *UNCLEAR])
def test_a_measurement_needs_a_clear_answer(server, says):
    s = server(says)
    r = s("measure.sh", s.new, "1", "1")
    assert r.returncode == 2 and "nothing was done" in r.stderr, r
    assert s.log == ""


@pytest.mark.parametrize("what", ["stopped", "no-container", "docker-is-down"])
def test_a_measurement_needs_a_game_that_runs(server, what):
    s = server((200, NOBODY))
    (s.fake / what).touch()
    assert "nothing was done" in s("measure.sh", s.new, "1", "1").stderr and s.log == ""


def test_a_measurement_while_nobody_plays(server):
    s = server((200, NOBODY))
    r = s("measure.sh", s.new)
    assert r.returncode == 0 and "complete and within its limits" in r.stdout, r
    assert [z for z in s.log.splitlines() if z.startswith("measures")] == [f"measures /data/{n}.json" for n in ("checks", "race-1", "race-2", "race-3")]
    assert s.log.endswith("rm apex-measure-proxy apex-measure\n")


@pytest.mark.parametrize("says, rounds, code, text", [("1", "3", 1, "not within its limits"), ("2", "3", 2, "INCOMPLETE"), ("137", "3", 2, "INCOMPLETE"), ("0", "2", 2, "Only 2 of 3 rounds")])
def test_a_measurement_that_is_not_good_or_not_complete(server, says, rounds, code, text):
    s = server((200, NOBODY))
    r = s("measure.sh", s.new, rounds, FAKE_SAYS=says)
    assert r.returncode == code and text in r.stdout, r


@pytest.mark.parametrize("then", [(200, PLAYING), None, (200, '{"ready": true}')], ids=["playing", "nothing in time", "no such field"])
@pytest.mark.parametrize("during", ["build", "measures"])
def test_a_measurement_ends_when_that_is_no_longer_clear(server, then, during):
    s = server(lambda log: then if during in log else (200, NOBODY))
    t = time.monotonic()
    r = s("measure.sh", s.new, "2", "1", **{"FAKE_TAKES" if during == "build" else "FAKE_MEASURES": "25"})
    assert r.returncode == 2 and "The measurement was ended" in r.stderr, r
    assert "race" not in s.log and s.log.endswith("rm apex-measure-proxy apex-measure\n") and time.monotonic() - t < 20


def test_a_rehearsal_only_where_there_is_no_game(server):
    s = server(None)
    assert "nothing was done" in s("measure.sh", s.new, "1", "1", APEX_ALONE="1").stderr and s.log == ""
    (s.fake / "no-container").touch()
    r = s("measure.sh", s.new, "1", "1", APEX_ALONE="1")
    assert r.returncode == 2 and "measures /data/race-1.json" in s.log and "Only 1 of 3" in r.stdout, r
