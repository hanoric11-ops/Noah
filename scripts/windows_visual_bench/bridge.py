"""In-memory, short-lived pairing/command bridge for Windows visual QA.

A paired viewer can enqueue semantic commands, and a separate loopback-only
Arena controller can inspect frames/results and queue the same validated tasks.
Only a paired Windows agent can publish a Noah-window image or execute commands.
Credentials are random per server process and are never persisted by this module.
"""
from __future__ import annotations

from collections import deque
import hmac
import json
import secrets
import threading
import time
import uuid
from typing import Any

from noah.remote.visual_qa_policy import classify_action, validate_chat_command
from scripts.windows_visual_bench.test_profiles import get_test_profile


PAGES = frozenset({
    "home", "chat", "reminders", "memory", "tools", "settings", "system",
    "profiles", "contacts", "skills", "projects", "files", "mind", "studio",
    "apps", "architecture", "security", "automation", "agents", "mind_pro",
    "avatar", "support",
})
_MAX_COMMANDS = 24
_MAX_RESULTS = 80
_FRAME_MAX_BYTES = 5 * 1024 * 1024
_VIEWER_IDLE_TIMEOUT_SECONDS = 180
_AGENT_STALE_TIMEOUT_SECONDS = 45


def _pair_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(12))


def _plain_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


class VisualQABridge:
    """One viewer + one Windows agent, with explicit session expiry/revocation."""

    def __init__(self, *, session_seconds: int = 6 * 60 * 60, pairing_seconds: int = 2 * 60 * 60):
        self._lock = threading.Condition()
        now = time.monotonic()
        self._created = now
        self._session_deadline = now + max(60, min(int(session_seconds), 24 * 60 * 60))
        self._pair_deadline = min(self._session_deadline, now + max(60, min(int(pairing_seconds), 6 * 60 * 60)))
        self._pair_code: str | None = _pair_code()
        self._viewer_token: str | None = None
        self._agent_token: str | None = None
        self._pair_slots: set[str] = set()
        self._pair_attempts: dict[str, deque[float]] = {}
        self._commands: deque[dict[str, Any]] = deque(maxlen=_MAX_COMMANDS)
        self._active_test_id: str | None = None
        self._results: deque[dict[str, Any]] = deque(maxlen=_MAX_RESULTS)
        self._pending_approvals: dict[str, dict[str, Any]] = {}
        self._result_seq = 0
        self._latest_png: bytes | None = None
        self._metadata: dict[str, Any] = {}
        self._last_frame_at = 0.0
        self._last_agent_seen = 0.0
        self._last_viewer_seen = 0.0
        self._revoked = False
        self._session_seconds = max(60, min(int(session_seconds), 24 * 60 * 60))

    @property
    def pairing_code_for_console(self) -> str:
        with self._lock:
            return self._pair_code or ""

    def _expire_if_needed(self) -> None:
        now = time.monotonic()
        if self._revoked or now >= self._session_deadline:
            self._revoked = True
            self._pair_code = None
            self._viewer_token = None
            self._agent_token = None
            self._commands.clear()
            self._active_test_id = None
            self._latest_png = None
            self._metadata = {}
        elif now >= self._pair_deadline:
            self._pair_code = None
        if (
            not self._revoked
            and self._viewer_token
            and self._last_viewer_seen
            and now - self._last_viewer_seen >= _VIEWER_IDLE_TIMEOUT_SECONDS
        ):
            # Background tabs throttle timers. Keep a short grace window so a
            # temporary browser scheduling pause does not revoke an active QA run.
            self._revoked = True
            self._pair_code = None
            self._viewer_token = None
            self._agent_token = None
            self._commands.clear()
            self._active_test_id = None
            self._latest_png = None
            self._metadata = {}

    def info(self) -> dict[str, Any]:
        with self._lock:
            self._expire_if_needed()
            now = time.monotonic()
            return {
                "enabled": not self._revoked and now < self._session_deadline,
                "paired": bool(self._viewer_token and self._agent_token),
                "viewerPaired": bool(self._viewer_token),
                "agentPaired": bool(self._agent_token),
                "agentConnected": bool(self._agent_token and self._last_agent_seen and now - self._last_agent_seen < 20),
                "frameAvailable": self._latest_png is not None,
                "expiresInSeconds": max(0, int(self._session_deadline - now)) if not self._revoked else 0,
                "pairingAvailable": bool(self._pair_code and now < self._pair_deadline),
                "pairingExpiresInSeconds": max(0, int(self._pair_deadline - now)) if self._pair_code else 0,
                "queuedCommands": len(self._commands),
                "testRunning": self._active_test_id is not None,
            }

    def pair(self, role: str, code: str, peer: str = "") -> tuple[bool, dict[str, Any]]:
        role_clean = str(role or "").strip().lower()
        peer_clean = str(peer or "unknown")[:120]
        with self._lock:
            self._expire_if_needed()
            if self._revoked or time.monotonic() >= self._session_deadline:
                return False, {"error": "QA-мост завершён или истёк."}
            if role_clean not in {"viewer", "agent"}:
                return False, {"error": "Неизвестная роль сопряжения."}
            now = time.monotonic()
            attempts = self._pair_attempts.setdefault(peer_clean, deque())
            while attempts and now - attempts[0] > 60:
                attempts.popleft()
            if len(attempts) >= 5:
                return False, {"error": "Слишком много попыток сопряжения; подождите минуту."}
            attempts.append(now)
            if not self._pair_code or now >= self._pair_deadline:
                return False, {"error": "Код сопряжения истёк. Перезапустите временный мост."}
            if not hmac.compare_digest(str(code or "").strip().upper(), self._pair_code):
                return False, {"error": "Неверный код сопряжения."}
            if role_clean in self._pair_slots:
                return False, {"error": f"Роль {role_clean} уже сопряжена."}
            token = secrets.token_urlsafe(32)
            self._pair_slots.add(role_clean)
            if role_clean == "viewer":
                self._viewer_token = token
                self._last_viewer_seen = now
            else:
                self._agent_token = token
                self._last_agent_seen = now
            if self._pair_slots == {"viewer", "agent"}:
                self._pair_code = None
            self._lock.notify_all()
            return True, {"token": token, "role": role_clean, "expiresInSeconds": max(0, int(self._session_deadline - now))}

    def authenticate(self, token: str, role: str) -> bool:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not token:
                return False
            expected = self._viewer_token if role == "viewer" else self._agent_token if role == "agent" else None
            return bool(expected and hmac.compare_digest(str(token), expected))

    def heartbeat(self, token: str) -> bool:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not self._viewer_token or not token or not hmac.compare_digest(str(token), self._viewer_token):
                return False
            self._last_viewer_seen = time.monotonic()
            return True

    def agent_heartbeat(self, token: str) -> bool:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not self._agent_token or not token or not hmac.compare_digest(str(token), self._agent_token):
                return False
            self._last_agent_seen = time.monotonic()
            return True

    def push_frame(self, token: str, png: bytes, metadata: dict[str, Any] | None = None) -> tuple[bool, str]:
        if not isinstance(png, bytes) or not (8 <= len(png) <= _FRAME_MAX_BYTES):
            return False, "Снимок пустой или превышает 5 МиБ."
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            return False, "Разрешены только PNG-кадры."
        with self._lock:
            self._expire_if_needed()
            if not token or not self._agent_token or not hmac.compare_digest(str(token), self._agent_token):
                return False, "Нет авторизации Windows-агента."
            now = time.monotonic()
            if now - self._last_frame_at < 0.65:
                return False, "Слишком частая отправка кадров."
            self._last_frame_at = now
            self._last_agent_seen = now
            raw = _plain_dict(metadata)
            clean_meta: dict[str, Any] = {"receivedAt": round(time.time(), 3)}
            for key in ("capturedAt", "windowFound", "minimized", "width", "height", "appVersion", "activePage"):
                value = raw.get(key)
                if key in {"windowFound", "minimized"}:
                    if isinstance(value, bool):
                        clean_meta[key] = value
                elif key in {"width", "height"}:
                    if isinstance(value, int) and 0 < value <= 10000:
                        clean_meta[key] = value
                elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    clean_meta[key] = str(value)[:80] if key in {"appVersion", "activePage"} else value
            self._latest_png = png
            self._metadata = clean_meta
            self._lock.notify_all()
            return True, "Кадр получен."

    def frame(self, token: str) -> tuple[bytes | None, dict[str, Any]]:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not self._viewer_token or not token or not hmac.compare_digest(str(token), self._viewer_token):
                return None, {}
            return self._latest_png, dict(self._metadata)

    @staticmethod
    def _prepare_command(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        body = _plain_dict(payload)
        kind = str(body.get("type") or "").strip().lower()
        command: dict[str, Any]
        if kind == "navigate":
            page = str(body.get("page") or "").strip().lower()
            if page not in PAGES:
                return None, "Недопустимый раздел Noah."
            command = {"type": kind, "page": page}
        elif kind == "scroll":
            delta = body.get("delta")
            if isinstance(delta, bool) or not isinstance(delta, int) or delta == 0 or abs(delta) > 1600:
                return None, "Прокрутка должна быть целым числом от -1600 до 1600."
            command = {"type": kind, "delta": delta}
        elif kind == "chat.send":
            text = str(body.get("text") or "")
            ok, reason = validate_chat_command(text, max_chars=2000)
            if not ok:
                return None, reason
            command = {"type": kind, "text": text.strip()}
            session = str(body.get("session") or "").strip()
            if session:
                command["session"] = session[:80]
        elif kind == "action.run":
            name = str(body.get("name") or "").strip()
            raw_args = body.get("args", {})
            if not isinstance(raw_args, dict):
                return None, "Параметры действия должны быть JSON-объектом."
            args = raw_args
            if len(json.dumps(args, ensure_ascii=False, separators=(",", ":"))) > 16000:
                return None, "Параметры действия слишком велики."
            decision = classify_action(name, args, {})
            if decision["decision"] == "deny":
                return None, decision["reason"]
            command = {"type": kind, "name": name, "args": args}
            if decision["decision"] == "confirm":
                command["approvalRequired"] = True
        elif kind == "test.run":
            if set(body) - {"type", "profile"}:
                return None, "Для тестового прогона разрешён только фиксированный профиль."
            profile = body.get("profile")
            if get_test_profile(profile) is None:
                return None, "Неизвестный профиль проверки."
            command = {"type": kind, "profile": profile, "approvalRequired": True}
        else:
            return None, "Этот тип удалённой команды не разрешён."
        return command, ""

    def _enqueue(self, payload: dict[str, Any], *, token: str = "", local: bool = False) -> tuple[bool, dict[str, Any]]:
        command, error = self._prepare_command(payload)
        if command is None:
            return False, {"error": error}

        with self._lock:
            self._expire_if_needed()
            if self._revoked:
                return False, {"error": "QA-мост завершён или истёк."}
            if not local and (
                not self._viewer_token or not token
                or not hmac.compare_digest(str(token), self._viewer_token)
            ):
                return False, {"error": "Нет авторизации просмотрщика."}
            if (
                not self._agent_token
                or self._last_agent_seen
                and time.monotonic() - self._last_agent_seen >= _AGENT_STALE_TIMEOUT_SECONDS
            ):
                return False, {"error": "Windows-агент не подключён."}
            if len(self._commands) >= _MAX_COMMANDS:
                return False, {"error": "Очередь команд заполнена."}
            if command["type"] == "test.run" and self._active_test_id is not None:
                return False, {"error": "Тестовый прогон уже ожидает выполнения или выполняется."}
            command_id = uuid.uuid4().hex[:16]
            command["id"] = command_id
            command["expiresAt"] = round(time.time() + 120, 3)
            self._commands.append(command)
            if command["type"] == "test.run":
                self._active_test_id = command_id
            self._lock.notify_all()
            return True, {"ok": True, "id": command_id, "queued": True}

    def enqueue(self, token: str, payload: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        return self._enqueue(payload, token=token)

    def enqueue_local(self, payload: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Queue a validated command for the loopback-only sandbox controller."""
        return self._enqueue(payload, local=True)

    def local_frame(self) -> tuple[bytes | None, dict[str, Any]]:
        with self._lock:
            self._expire_if_needed()
            if self._revoked:
                return None, {}
            return self._latest_png, dict(self._metadata)

    def local_results_since(self, since: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            self._expire_if_needed()
            if self._revoked:
                return []
            try:
                marker = max(0, int(since))
            except (TypeError, ValueError):
                marker = 0
            return [dict(item) for item in self._results if int(item.get("seq") or 0) > marker]

    def revoke_local(self) -> bool:
        """Revoke from the separate listener bound exclusively to loopback."""
        with self._lock:
            self._expire_if_needed()
            if self._revoked:
                return False
            self._revoked = True
            self._pair_code = None
            self._viewer_token = None
            self._agent_token = None
            self._commands.clear()
            self._active_test_id = None
            self._latest_png = None
            self._metadata = {}
            self._lock.notify_all()
            return True

    def next_command(self, token: str, wait_s: float = 15.0) -> tuple[bool, dict[str, Any] | None, str]:
        deadline = time.monotonic() + max(0.0, min(float(wait_s), 20.0))
        with self._lock:
            while True:
                self._expire_if_needed()
                if self._revoked or not self._agent_token or not token or not hmac.compare_digest(str(token), self._agent_token):
                    return False, None, "Нет авторизации Windows-агента или сессия завершена."
                now = time.monotonic()
                self._last_agent_seen = now
                while self._commands:
                    item = self._commands.popleft()
                    if float(item.get("expiresAt") or 0) >= time.time():
                        return True, dict(item), ""
                    if self._active_test_id == item.get("id"):
                        self._active_test_id = None
                remaining = deadline - now
                if remaining <= 0:
                    return True, None, ""
                self._lock.wait(timeout=min(remaining, 1.0))

    def complete(self, token: str, command_id: str, result: dict[str, Any]) -> tuple[bool, str]:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not self._agent_token or not token or not hmac.compare_digest(str(token), self._agent_token):
                return False, "Нет авторизации Windows-агента."
            self._last_agent_seen = time.monotonic()
            clean_id = str(command_id or "").strip()[:32]
            if not clean_id:
                return False, "Не указан id команды."
            raw = _plain_dict(result)
            clean_result: dict[str, Any] = {"id": clean_id, "ts": round(time.time(), 3)}
            for key in ("status", "message", "output"):
                value = raw.get(key)
                if isinstance(value, (str, int, float, bool)):
                    clean_result[key] = str(value)[:8000] if key in {"message", "output"} else value
            self._result_seq += 1
            clean_result["seq"] = self._result_seq
            self._results.append(clean_result)
            if self._active_test_id == clean_id:
                self._active_test_id = None
            self._lock.notify_all()
            return True, "Результат принят."

    def results_since(self, token: str, since: int = 0) -> tuple[bool, list[dict[str, Any]]]:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not self._viewer_token or not token or not hmac.compare_digest(str(token), self._viewer_token):
                return False, []
            try:
                marker = max(0, int(since))
            except (TypeError, ValueError):
                marker = 0
            return True, [dict(item) for item in self._results if int(item.get("seq") or 0) > marker]

    def close(self, token: str) -> bool:
        with self._lock:
            self._expire_if_needed()
            if self._revoked or not self._viewer_token or not token or not hmac.compare_digest(str(token), self._viewer_token):
                return False
            self._revoked = True
            self._pair_code = None
            self._viewer_token = None
            self._agent_token = None
            self._commands.clear()
            self._active_test_id = None
            self._latest_png = None
            self._metadata = {}
            self._lock.notify_all()
            return True
