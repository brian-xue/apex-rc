"""Who may talk to the service.

Alone on a computer, the default: only the page that this service serves, opened on this computer. Nobody signs in.

Deployed, with CAR_GAME_ORIGIN: only the page at that address, over HTTPS, and only after signing in with the one password. CAR_GAME_PASSWORD_FILE holds its
hash, made by ``car-game password``. A session is a signed cookie, so nothing about it is stored. A new password ends all sessions.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import pathlib
import re
import secrets
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

LOCAL = {"127.0.0.1", "localhost", "[::1]"}
ORIGIN, PASSWORD_FILE = "CAR_GAME_ORIGIN", "CAR_GAME_PASSWORD_FILE"
COOKIE = "__Host-apex"  # with this prefix a browser takes it only over HTTPS, for this host alone
SESSION_S = 30 * 24 * 3600
N, R, P = 2**15, 8, 1  # scrypt: 32 MB and about 0.1 s for each try
TRIES, WINDOW_S, KNOWN = 10, 600.0, 4096  # wrong passwords per address and ten minutes; addresses remembered


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hashed(password: str) -> str:
    """What the password file holds."""
    if len(password) < 12:
        raise ValueError("The password needs at least 12 characters: anybody on the internet may try to guess it.")
    salt = secrets.token_bytes(16)
    return "$".join(("scrypt", str(N), str(R), str(P), *(base64.b64encode(b).decode() for b in (salt, _scrypt(password, salt, N, R, P)))))


@dataclass(frozen=True)
class Access:
    origin: str | None = None  # None: only this computer
    secret: str = ""  # the line of the password file
    failed: dict[str, deque] = field(default_factory=dict, compare=False)  # address -> times of wrong passwords

    @classmethod
    def from_env(cls) -> Access:
        """A ValueError says what is wrong. Half a deployment is none: it must not start open."""
        origin, file = os.environ.get(ORIGIN), os.environ.get(PASSWORD_FILE)
        if not origin and not file:
            return cls()
        if not origin or not file:
            raise ValueError(f"A deployed game needs both {ORIGIN} and {PASSWORD_FILE}.")
        u = urlsplit(origin)
        if u.scheme != "https" or not u.hostname or origin != f"https://{u.netloc}" or u.username is not None or origin != origin.lower():
            raise ValueError(f"{ORIGIN}={origin}: must be like https://game.example.com, in small letters and with nothing after the host")
        try:
            secret = pathlib.Path(file).read_text().strip()
        except OSError as e:
            raise ValueError(f"{PASSWORD_FILE}: {e.strerror}: {file}") from e
        if not re.fullmatch(r"scrypt\$\d+\$\d+\$\d+\$[A-Za-z0-9+/=]{24}\$[A-Za-z0-9+/=]{44}", secret):
            raise ValueError(f"{PASSWORD_FILE}: {file} does not hold a password hash. Make one with: car-game password")
        return cls(origin, secret)

    # ------------------------------------------------------------------ where a request comes from
    def right_place(self, headers: Mapping[str, str], acts: bool = False) -> bool:
        """Only the page this service serves. A website open in another tab may neither read nor drive. ``acts``: deployed, the browser has to say which page asks."""
        host, origin = headers.get("host"), headers.get("origin")
        if self.origin is None:
            return local(host) and (origin is None or urlsplit(origin).netloc == host)
        return host == urlsplit(self.origin).netloc and (origin == self.origin or (origin is None and not acts))

    # ------------------------------------------------------------------ sessions
    def _sign(self, text: str) -> str:
        return hmac.new(self.secret.encode(), b"session " + text.encode(), hashlib.sha256).hexdigest()

    def session(self, seconds: float = SESSION_S) -> str:
        text = f"{int(time.time() + seconds)}.{secrets.token_hex(8)}"
        return f"{text}.{self._sign(text)}"

    def signed_in(self, cookies: Mapping[str, str]) -> bool:
        if self.origin is None:
            return True
        m = re.fullmatch(r"((\d{1,12})\.[0-9a-f]{16})\.([0-9a-f]{64})", cookies.get(COOKIE) or "", re.ASCII)
        return bool(m) and hmac.compare_digest(m[3], self._sign(m[1])) and int(m[2]) > time.time()

    # ------------------------------------------------------------------ the password
    def right(self, password: str) -> bool:
        """Takes about 0.1 s and 32 MB, on purpose."""
        _, n, r, p, salt, want = self.secret.split("$")
        return hmac.compare_digest(_scrypt(password, base64.b64decode(salt), int(n), int(r), int(p)), base64.b64decode(want))

    def may_try(self, address: str) -> bool:
        times, now = self.failed.get(address, ()), time.monotonic()
        return sum(now - t < WINDOW_S for t in times) < TRIES

    def wrong(self, address: str):
        times = self.failed.pop(address, None) or deque(maxlen=TRIES)
        times.append(time.monotonic())
        self.failed[address] = times  # the newest at the end
        while len(self.failed) > KNOWN:
            del self.failed[next(iter(self.failed))]


def local(host: str | None) -> bool:
    return bool(host) and re.sub(r":\d+$", "", host) in LOCAL
