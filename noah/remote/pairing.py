"""Short-lived LAN pairing and separate, in-memory mobile sessions."""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time

_CODE = re.compile(r"[A-Za-z0-9_-]{32,80}")
_TOKEN = re.compile(r"nm_[A-Za-z0-9_-]{43}")

# No credentials, relay settings, arbitrary actions or application previews.
_MOBILE_GET = frozenset({"/", "/api/status", "/api/sync", "/api/events", "/api/sessions", "/api/mobile-screen", "/api/mobile-screen/ice"})
_MOBILE_POST = frozenset({"/api/chat", "/api/sessions", "/api/share/upload", "/api/share/chunk", "/api/mobile-screen/offer"})


def mobile_route_allowed(method: str, path: str) -> bool:
    if method == "GET" and (path == "/api/share" or path.startswith("/api/share/")):
        return True
    return path in (_MOBILE_GET if method == "GET" else _MOBILE_POST if method == "POST" else ())


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


class MobilePairing:
    def __init__(self, clock=time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self._pending = None
        self._devices: set[bytes] = set()
        self._screen: dict[bytes, tuple[float, float]] = {}
        self._control: set[bytes] = set()

    def issue(self, *, screen: bool = False, control: bool = False) -> tuple[str, int]:
        code = secrets.token_urlsafe(32)
        with self._lock:
            self._pending = (_digest(code), self._clock() + 120, screen or control, control)
        return code, 120

    def exchange(self, code: str) -> str | None:
        if not isinstance(code, str) or not _CODE.fullmatch(code):
            return None
        with self._lock:
            if (self._pending is None or self._clock() >= self._pending[1]
                    or not secrets.compare_digest(self._pending[0], _digest(code))):
                return None
            if len(self._devices) >= 16:
                return None
            screen, control = self._pending[2:]
            self._pending = None
            token = "nm_" + secrets.token_urlsafe(32)
            digest = _digest(token)
            self._devices.add(digest)
            if screen:
                now = self._clock()
                self._screen[digest] = (now + 600, now - 2)
                if control:
                    self._control.add(digest)
            return token

    def accepts(self, token: str) -> bool:
        if not _TOKEN.fullmatch(token):
            return False
        with self._lock:
            return _digest(token) in self._devices

    def screen_allowed(self, token: str, *, capture: bool = False, control: bool = False) -> bool:
        if not _TOKEN.fullmatch(token):
            return False
        with self._lock:
            digest = _digest(token)
            grant = self._screen.get(digest)
            now = self._clock()
            if grant is None or now >= grant[0] or (control and digest not in self._control):
                return False
            if capture:
                if now - grant[1] < 2:
                    return False
                self._screen[digest] = (grant[0], now)
            return True

    def screen_turn_identity(self, token: str) -> tuple[int, str] | None:
        """Stable per-grant TURN username suffix and wall-clock expiration."""
        if not _TOKEN.fullmatch(token):
            return None
        with self._lock:
            digest = _digest(token)
            grant = self._screen.get(digest)
            remaining = grant[0] - self._clock() if grant else 0
            if remaining < 1:
                return None
            return round(time.time() + remaining), digest.hex()[:24]

    def revoke_screen(self) -> None:
        with self._lock:
            self._screen.clear()
            self._control.clear()
            if self._pending is not None:
                self._pending = (*self._pending[:2], False, False)

    def revoke_all(self) -> None:
        with self._lock:
            self._pending = None
            self._devices.clear()
            self._screen.clear()
            self._control.clear()
