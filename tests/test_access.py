"""Who gets in. Local: only the own page. Deployed: only the page at its address, signed in. See backend/service/access.py."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest
import websockets.sync.client as ws
from websockets.exceptions import InvalidStatus

from backend.service.access import COOKIE, ORIGIN, PASSWORD_FILE, TRIES, Access, hashed

HERE, WORD = "https://game.example.com", "only-for-this-test"
PAGE = {"Host": "game.example.com", "Origin": HERE}


@pytest.fixture(scope="module")
def secret(tmp_path_factory):
    f = tmp_path_factory.mktemp("secret") / "password"
    f.write_text(hashed(WORD) + "\n")
    return f


def configured(monkeypatch, origin=None, file=None) -> Access:
    for name, value in ((ORIGIN, origin), (PASSWORD_FILE, file)):
        monkeypatch.setenv(name, str(value)) if value else monkeypatch.delenv(name, raising=False)
    return Access.from_env()


def test_local_is_the_default(monkeypatch):
    a = configured(monkeypatch)
    assert a.origin is None and a.signed_in({})
    assert a.right_place({"host": "127.0.0.1:8017"}) and a.right_place({"host": "localhost:8017", "origin": "http://localhost:8017"}, acts=True)
    for bad in ({}, {"host": "game.example.com"}, {"host": "127.0.0.1.example.com"}, {"host": "localhost:8017", "origin": "https://example.com"}, {"host": "localhost:8017", "origin": "null"}):
        assert not a.right_place(bad)


def test_half_a_deployment_does_not_start(monkeypatch, secret, tmp_path):
    (plain := tmp_path / "plain").write_text(WORD)
    for origin, file in ((HERE, None), (None, secret), (HERE, tmp_path / "gone"), (HERE, plain), ("http://game.example.com", secret), (HERE + "/", secret), ("https://Game.example.com", secret),
                         ("https://me@game.example.com", secret), ("game.example.com", secret), ("https://", secret)):
        with pytest.raises(ValueError):
            configured(monkeypatch, origin, file)
    with pytest.raises(ValueError):
        hashed("short")


def test_deployed_answers_only_its_own_page(monkeypatch, secret):
    a = configured(monkeypatch, HERE, secret)
    assert a.right_place({"host": "game.example.com"}) and a.right_place({"host": "game.example.com", "origin": HERE}, acts=True)
    assert not a.right_place({"host": "game.example.com"}, acts=True)  # a browser would say where it comes from
    for host, origin in (("localhost", None), ("game.example.com:8017", None), ("example.com", HERE), ("game.example.com", "http://game.example.com"), ("game.example.com", "null"), ("game.example.com", HERE + ".evil.example")):
        assert not a.right_place({"host": host, **({"origin": origin} if origin else {})})


def test_sessions(monkeypatch, secret, tmp_path):
    a = configured(monkeypatch, HERE, secret)
    good = a.session()
    assert a.signed_in({COOKIE: good}) and not a.signed_in({}) and not a.signed_in({COOKIE: a.session(-1)})
    until, nonce, sign = good.split(".")
    for bad in ("", "a.b.c", f"{int(until) + 1}.{nonce}.{sign}", f"{until}.{'0' * 16}.{sign}", f"{until}.{nonce}.{'0' * 64}", f"{until}.{nonce}", good + "0", "\u0661" + good[1:]):
        assert not a.signed_in({COOKIE: bad})
    (other := tmp_path / "other").write_text(hashed(WORD))
    assert not configured(monkeypatch, HERE, other).signed_in({COOKIE: good})  # set again, even to the same word: everybody signs in again


def test_guessing_has_a_limit(monkeypatch, secret):
    a = configured(monkeypatch, HERE, secret)
    assert a.right(WORD) and not a.right(WORD + " ") and not a.right("")
    for _ in range(TRIES):
        assert a.may_try("1.2.3.4")
        a.wrong("1.2.3.4")
    assert not a.may_try("1.2.3.4") and a.may_try("1.2.3.5")


# ---------------------------------------------------------------------- the service itself
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def ask(port, path, headers=PAGE, body=None, session=None, method=None):
    """-> (status, headers, body)"""
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", body, {**headers, **({"Cookie": f"{COOKIE}={session}"} if session else {})}, method=method)
    try:
        with urllib.request.build_opener(Stay).open(r, timeout=30) as f:
            return f.status, f.headers, f.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def sign_in(port, word, address="9.9.9.9"):
    return ask(port, "/login", {**PAGE, "X-Forwarded-For": address}, urllib.parse.urlencode(dict(username="player", password=word)).encode())


@pytest.fixture(scope="module")
def deployed(tmp_path_factory, secret):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, CAR_GAME_HOME=str(tmp_path_factory.mktemp("home")), **{ORIGIN: HERE, PASSWORD_FILE: str(secret)})
    p = subprocess.Popen([sys.executable, "-m", "backend.service.cli", "serve", "--api-only", "--port", str(port)], env=env)
    try:
        for _ in range(600):
            try:
                if ask(port, "/v1/ready")[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        yield port, p
    finally:
        p.kill()
        p.wait(10)


def test_nothing_without_signing_in(deployed, secret, monkeypatch):
    port, _ = deployed
    assert ask(port, "/v1/ready", {"Host": "127.0.0.1"})[0] == 200  # for the health check
    assert json.loads(ask(port, "/v1/ready", {"Host": "127.0.0.1"})[2]) == {"ready": True, "playing": False}  # for an update
    assert json.loads(ask(port, "/v1/ready")[2]) == {"ready": True}  # nobody else learns whether somebody plays
    assert ask(port, "/v1/catalog", {"Host": "127.0.0.1"})[0] == 403
    for path in ("/v1/catalog", "/v1/results", "/v1/openapi.json", "/index.html", "/v1/assets/ghosts/0123456789abcdef", "/login/../v1/results", "//v1/results"):
        assert ask(port, path)[0] == 401, path
    status, headers, _ = ask(port, "/", {**PAGE, "Accept": "text/html"})
    assert (status, headers["Location"]) == (303, "/login")
    assert ask(port, "/v1/attempts", {**PAGE, "Content-Type": "application/json"}, b"{}")[0] == 401
    assert sign_in(port, "not the password")[0] == 403
    status, headers, _ = sign_in(port, WORD)
    cookie = headers["Set-Cookie"]
    assert status == 303 and all(z in cookie for z in ("HttpOnly", "Secure", "SameSite=lax", "Path=/")) and "Domain" not in cookie
    session = cookie.split(";")[0].split("=", 1)[1]
    assert ask(port, "/", {**PAGE, "Accept": "text/html"}, session=session)[0] in (200, 404)  # 404: the client has not been built here
    assert json.loads(ask(port, "/v1/catalog", session=session)[2])["tracks"]
    assert ask(port, "/v1/catalog", {**PAGE, "Origin": "https://example.com"}, session=session)[0] == 403
    assert ask(port, "/v1/results/0123456789abcdef", {"Host": PAGE["Host"]}, session=session, method="DELETE")[0] == 403  # does not say from which page
    assert ask(port, "/v1/results/0123456789abcdef", session=session, method="DELETE")[0] == 404
    for _ in range(TRIES):
        sign_in(port, "again and again", "8.8.8.8")
    assert sign_in(port, WORD, "8.8.8.8")[0] == 429 and sign_in(port, WORD)[0] == 303


def test_the_live_connection_asks_the_same(deployed, secret, monkeypatch):
    port, _ = deployed
    session = configured(monkeypatch, HERE, secret).session()

    def connect(origin=HERE, session=session, host="game.example.com"):
        c = ws.connect(f"ws://{host}/v1/live", sock=socket.create_connection(("127.0.0.1", port)), origin=origin, additional_headers={"Cookie": f"{COOKIE}={session}"} if session else {}, proxy=None)
        with c:
            c.send(json.dumps(dict(type="ping", t=1)))
            return json.loads(c.recv(5))["type"]

    assert connect() == "pong"
    for bad in (dict(session=None), dict(session="1.2.3"), dict(origin=None), dict(origin="https://example.com"), dict(host="example.com")):
        with pytest.raises(InvalidStatus) as e:
            connect(**bad)
        assert e.value.response.status_code == 403


def test_a_deployed_race_survives_a_short_silence(deployed, secret, monkeypatch):
    """Wi-Fi can be silent for 100 ms and more. The local game pauses after 150 ms, the deployed one after 400."""
    port, _ = deployed
    session = configured(monkeypatch, HERE, secret).session()

    def ordered(path, body=None):
        return json.loads(ask(port, path, {**PAGE, "Content-Type": "application/json"}, body and json.dumps(body).encode(), session)[2])

    a = ordered("/v1/attempts", dict(track="Austin", mode="practice"))["attempt"]
    while ordered(f"/v1/attempts/{a}")["status"] == "preparing":
        time.sleep(0.05)
    with ws.connect("ws://game.example.com/v1/live", sock=socket.create_connection(("127.0.0.1", port)), origin=HERE, additional_headers={"Cookie": f"{COOKIE}={session}"}, proxy=None) as c:
        c.send(json.dumps(dict(type="start")))
        n, silent_from = 0, None
        while True:
            m = json.loads(c.recv(10))
            if m.get("event") == "suspended":
                break
            if m["type"] == "state" and m["tick"] < 20:  # then nothing more
                n, silent_from = n + 1, m["tick"]
                c.send(json.dumps(dict(v=1, type="input", attempt=a, seq=n, steer=0, throttle=0, brake=1, gear="F")))
    assert m["reason"] in ("no_input", *(["late"] if os.environ.get("CI") else []))
    assert m["reason"] == "late" or 38 <= m["tick"] - silent_from <= 46


def test_everything_beside_the_service_dies(deployed):
    """The service starts it again. The health check does not notice: it would have the container started anew, and end every other race."""
    port, p = deployed

    def children():
        return set(subprocess.run(["pgrep", "-P", str(p.pid)], capture_output=True, text=True).stdout.split())

    before = children()
    for child in before:
        os.kill(int(child), signal.SIGKILL)
    seen = []
    while not (seen and seen[-1]["ready"] and not all(z["ready"] for z in seen)):
        code, _, body = ask(port, "/v1/ready")
        assert code == 200
        seen.append(json.loads(body))
        assert len(seen) < 600, seen[-1]
        time.sleep(0.05)
    assert p.poll() is None and not before & children()


def test_serve_needs_a_password():
    env = {k: v for k, v in os.environ.items() if k not in (ORIGIN, PASSWORD_FILE)}
    r = subprocess.run([sys.executable, "-m", "backend.service.cli", "serve", "--host", "0.0.0.0"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "needs" in r.stderr


def test_an_image_knows_the_research_version_without_git(monkeypatch):
    """It is part of the key of every ghost."""
    from backend.race.event import software

    software.cache_clear()
    real = software()["racing"]
    assert len(real) == 40
    monkeypatch.setenv("CAR_GAME_RACING_VERSION", "f" * 40)
    software.cache_clear()
    assert software()["racing"] == "f" * 40
    monkeypatch.undo()
    software.cache_clear()
    assert software()["racing"] == real
