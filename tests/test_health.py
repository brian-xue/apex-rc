"""Docker asks with this whether the game is well. It must notice when it is not, and must not cost a race anything."""

import contextlib
import json
import pathlib
import re
import socket
import subprocess
import threading
import time

import pytest

FILE = (pathlib.Path(__file__).resolve().parents[1] / "deploy/Dockerfile").read_text()
OPTIONS, COMMAND = re.search(r"^HEALTHCHECK (.*?)\\\n\s*CMD (\[.*\])$", FILE, re.M).groups()
COMMAND = json.loads(COMMAND)


@contextlib.contextmanager
def service(answer: bytes | None):
    """Answers every question with this, or takes it and says nothing."""
    asked, over = [], threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as s:
        s.settimeout(0.1)

        def serve():
            while not over.is_set():
                with contextlib.suppress(TimeoutError):
                    c, _ = s.accept()
                    with c:
                        c.settimeout(2)
                        question = b""
                        while not question.endswith(b"\r\n\r\n") and (more := c.recv(1000)):  # it comes line by line
                            question += more
                        asked.append(question)
                        if answer is None:
                            over.wait(10)
                        else:
                            c.sendall(answer)

        t = threading.Thread(target=serve)
        t.start()
        try:
            yield s.getsockname()[1], asked
        finally:
            over.set()
            t.join()


def well(port: int) -> bool:
    return subprocess.run([z.replace("8017", str(port)) for z in COMMAND], capture_output=True, timeout=8).returncode == 0


def test_a_game_that_is_well():
    with service(b'HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n\r\n{"ready":true,"playing":true}') as (port, asked):
        assert well(port)
    assert asked == [b"GET /v1/ready HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n"]  # only for this address, the game answers without a session


@pytest.mark.parametrize("answer", [b"HTTP/1.1 503 Service Unavailable\r\n\r\n", b"HTTP/1.1 403 Forbidden\r\n\r\n", b"HTTP/1.1 500 Internal Server Error\r\n\r\n", b"", b"200\r\n"])
def test_a_game_that_is_not_well(answer):
    with service(answer) as (port, _):
        assert not well(port)


def test_a_game_that_hangs_is_noticed_in_time():
    with service(None) as (port, _):
        t = time.monotonic()
        assert not well(port)
        assert time.monotonic() - t < 5  # before Docker gives up on the question


def test_a_game_that_does_not_run():
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    assert not well(port)


def test_it_starts_no_python_and_finds_a_service_that_hangs_within_about_a_minute():
    assert "python" not in " ".join(COMMAND)
    o = {k: int(v) for k, v in re.findall(r"--([a-z-]+)=(\d+)", OPTIONS)}
    assert (o["interval"] + o["timeout"]) * o["retries"] <= 75
