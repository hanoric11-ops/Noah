"""Мультипользовательский мессенджер-шлюз и A2A-протокол Ноя (Этапы 2 и 5).

Объединяет две задачи дорожной карты (`ИНТЕГРАЦИЯ_И_РАЗВИТИЕ.md`):
  1. **Единый шлюз входящих каналов** (Telegram / Discord / OpenClaw-адаптер /
     внешние мосты) поверх ``user_isolation.resolve_memory_scope()``:
       • владелец (``owner``), проверенные (``verified``) и гости (``unverified``)
         маршрутизируются в изолированные профили памяти и разума;
       • внешние запросы никогда не могут поднять себе ``tier``;
       • скользящий rate-limit на пару ``(channel, sender_id)`` защищает
         локальный GPU/LLM от флуда;
       • исходящие ответы для не-владельцев дополнительно фильтруются через
         ``supervisor.inspect_outgoing_text()`` и ``redact_sensitive_text()``.
  2. **A2A (Agent-to-Agent) протокол** (паттерн google/ax):
       • обмен задачами между узлами Ноя через подписанные HMAC-SHA256
         конверты (``sign_a2a_envelope`` / ``verify_a2a_envelope``) с окном
         свежести (анти-replay);
       • приём входящей A2A-задачи (``handle_a2a_envelope``) и отправка на
         разрешённый узел (``send_a2a_task``, только ``localhost``/``127.0.0.1``
         или ``ALLOWED_HOSTS`` + DLP-контроль).
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from noah.access_tiers import OWNER, UNVERIFIED, VERIFIED
from noah.supervisor import inspect_outgoing_text, is_host_allowed
from noah.user_isolation import resolve_memory_scope

DEFAULT_RATE_LIMITS: dict[str, int] = {
    OWNER: 60,
    VERIFIED: 20,
    UNVERIFIED: 5,
}

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}\b"),
    re.compile(r"\b\d{8,11}:[A-Za-z0-9_\-]{20,}\b"),  # Telegram bot token
)


def redact_sensitive_text(text: str) -> str:
    """Замаскировать явные ключи/токены в исходящем тексте шлюза."""
    out = str(text or "")
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[СКРЫТО]", out)
    return out


class GatewayRateLimiter:
    """Потокобезопасный rate-limiter со скользящим окном на (channel, sender)."""

    def __init__(self, limits: dict[str, int] | None = None, window_s: float = 60.0):
        self._limits = dict(DEFAULT_RATE_LIMITS)
        if limits:
            self._limits.update({k: int(v) for k, v in limits.items()})
        self._window_s = max(1.0, float(window_s))
        self._buckets: dict[tuple[str, str], collections.deque[float]] = {}
        self._lock = threading.Lock()

    def allow(
        self,
        channel: str,
        sender_id: str,
        tier: str,
        *,
        now: float | None = None,
    ) -> tuple[bool, int, int]:
        """Проверить и учесть запрос. Возвращает (allowed, remaining, limit)."""
        ts = float(now if now is not None else time.time())
        limit = int(self._limits.get(tier, self._limits[UNVERIFIED]))
        key = (str(channel or "local").lower(), str(sender_id or "<anon>"))
        cutoff = ts - self._window_s
        with self._lock:
            dq = self._buckets.setdefault(key, collections.deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False, 0, limit
            dq.append(ts)
            remaining = max(0, limit - len(dq))
            return True, remaining, limit

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "window_s": self._window_s,
                "limits": dict(self._limits),
                "active_buckets": len(self._buckets),
            }


def _gateway_state_path(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        base = Path(data_dir)
    else:
        from noah.paths import app_data_dir
        base = Path(app_data_dir())
    return base / "gateway" / "state.json"


class GatewayRouter:
    """Маршрутизатор входящих сообщений внешних каналов и A2A."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        rate_limiter: GatewayRateLimiter | None = None,
    ):
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._limiter = rate_limiter or GatewayRateLimiter()
        self._lock = threading.Lock()
        self._stats = self._load_stats()

    def _state_file(self) -> Path:
        return _gateway_state_path(self._data_dir)

    def _load_stats(self) -> dict:
        try:
            raw = json.loads(self._state_file().read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw.setdefault("channels", {})
                raw.setdefault("blocked_rate_limit", 0)
                raw.setdefault("blocked_dlp", 0)
                raw.setdefault("total_dispatched", 0)
                raw.setdefault("recent", [])
                return raw
        except Exception:
            pass
        return {
            "channels": {},
            "blocked_rate_limit": 0,
            "blocked_dlp": 0,
            "total_dispatched": 0,
            "recent": [],
        }

    def _save_stats(self) -> None:
        p = self._state_file()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self._stats, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _record_event(
        self,
        channel: str,
        sender_id: str,
        tier: str,
        outcome: str,
    ) -> None:
        ch = str(channel or "local").lower()
        sid_hash = hashlib.sha1(str(sender_id or "").encode("utf-8")).hexdigest()[:8] if sender_id else "anon"
        with self._lock:
            self._stats["total_dispatched"] = int(self._stats.get("total_dispatched", 0)) + 1
            ch_map = self._stats.setdefault("channels", {})
            ch_map[ch] = int(ch_map.get(ch, 0)) + 1
            if outcome == "rate_limit":
                self._stats["blocked_rate_limit"] = int(self._stats.get("blocked_rate_limit", 0)) + 1
            elif outcome == "dlp_blocked":
                self._stats["blocked_dlp"] = int(self._stats.get("blocked_dlp", 0)) + 1
            recent = list(self._stats.get("recent") or [])
            recent.append({
                "ts": round(time.time(), 2),
                "channel": ch,
                "sender_ref": sid_hash,
                "tier": tier,
                "outcome": outcome,
            })
            self._stats["recent"] = recent[-25:]
            self._save_stats()

    def dispatch_incoming(
        self,
        channel: str,
        sender_id: str,
        text: str,
        *,
        core=None,
        profile: str = "",
        chat_id: str = "",
        data_dir: str | Path | None = None,
        now: float | None = None,
    ) -> dict:
        """Маршрутизировать входящее сообщение через user_isolation и ядро."""
        ch = str(channel or "external").strip().lower() or "external"
        sid = str(sender_id or "").strip()
        clean_text = str(text or "").strip()
        if not clean_text:
            return {
                "ok": False,
                "blocked": True,
                "reason": "empty",
                "channel": ch,
                "tier": UNVERIFIED,
                "reply": "Пустое сообщение проигнорировано.",
            }

        eff_dir = data_dir if data_dir is not None else self._data_dir
        scope = resolve_memory_scope(
            {
                "channel": ch,
                "sender_id": sid,
                "profile": profile,
            },
            data_dir=eff_dir,
        )

        allowed_rl, remaining, limit = self._limiter.allow(
            ch, sid or chat_id or "anon", scope.tier, now=now,
        )
        if not allowed_rl:
            self._record_event(ch, sid, scope.tier, "rate_limit")
            return {
                "ok": False,
                "blocked": True,
                "reason": "rate_limit",
                "channel": ch,
                "tier": scope.tier,
                "profile": scope.profile,
                "limit": limit,
                "remaining": 0,
                "reply": "Превышен лимит сообщений для этого канала. Повторите позже.",
            }

        reply_text = ""
        outcome = "dry_run"
        if core is not None and hasattr(core, "handle_message"):
            req = {
                "type": "chat",
                "content": clean_text,
                "channel": ch,
                "sender_id": sid,
                "tier": scope.tier,
                "profile": scope.profile,
                "origin": f"gateway:{ch}",
            }
            if chat_id:
                req["chat_id"] = str(chat_id)
            res = core.handle_message(req) or {}
            reply_text = str(res.get("text") or res.get("reply") or "").strip()
            outcome = "ok"
        else:
            reply_text = (
                f"[{ch}] Маршрут проверен: tier={scope.tier}, "
                f"profile={scope.profile}, долговременная память="
                f"{'да' if scope.can_read_long_term else 'нет'}."
            )

        # Защита исходящего ответа: не-owner не должен получать секреты/персоналии
        if reply_text:
            reply_text = redact_sensitive_text(reply_text)
            if scope.tier != OWNER:
                dlp_ok, _why = inspect_outgoing_text(reply_text)
                if not dlp_ok:
                    self._record_event(ch, sid, scope.tier, "dlp_blocked")
                    return {
                        "ok": False,
                        "blocked": True,
                        "reason": "dlp_blocked",
                        "channel": ch,
                        "tier": scope.tier,
                        "profile": scope.profile,
                        "remaining": remaining,
                        "reply": "Ответ скрыт политикой безопасности Ноя (DLP).",
                    }

        self._record_event(ch, sid, scope.tier, outcome)
        return {
            "ok": True,
            "blocked": False,
            "reason": outcome,
            "channel": ch,
            "tier": scope.tier,
            "profile": scope.profile,
            "can_read_long_term": scope.can_read_long_term,
            "can_write_long_term": scope.can_write_long_term,
            "remaining": remaining,
            "reply": reply_text,
        }

    def poll_telegram_once(self, core=None, limit: int = 5) -> dict:
        """Безопасно забрать новые сообщения из Telegram Bot API (если настроен)."""
        try:
            from noah.actions import telegram as tg
        except Exception as exc:
            return {"ok": False, "skipped": True, "reason": str(exc), "processed": 0}

        cfg = tg._cfg()
        if not cfg.get("token"):
            return {"ok": True, "skipped": True, "reason": "telegram.bot_token не задан", "processed": 0}

        ok, data = tg._api(cfg, "GET", "/getUpdates", params={"limit": max(1, min(int(limit), 20)), "timeout": 1})
        if not ok:
            return {"ok": False, "skipped": False, "reason": str(data.get("error") or data), "processed": 0}

        updates = data.get("result") or []
        results = []
        for upd in updates:
            msg = upd.get("message") or upd.get("edited_message") or {}
            text = str(msg.get("text") or "").strip()
            sender = str((msg.get("from") or {}).get("id") or "")
            chat_id = str((msg.get("chat") or {}).get("id") or "")
            if not text or not sender:
                continue
            r = self.dispatch_incoming("telegram", sender, text, core=core, chat_id=chat_id)
            results.append({"update_id": upd.get("update_id"), "tier": r.get("tier"), "ok": r.get("ok")})
        return {"ok": True, "skipped": False, "processed": len(results), "items": results}

    def status(self) -> dict:
        with self._lock:
            st = dict(self._stats)
        st["rate_limiter"] = self._limiter.snapshot()
        return st


# ---------------------------------------------------------------------------
# A2A (Agent-to-Agent) подписанные конверты
# ---------------------------------------------------------------------------

def _canonical_a2a_body(envelope: dict) -> bytes:
    body = {
        "a2a_version": str(envelope.get("a2a_version") or "1.0"),
        "msg_id": str(envelope.get("msg_id") or ""),
        "ts": round(float(envelope.get("ts") or 0.0), 3),
        "nonce": str(envelope.get("nonce") or ""),
        "from_node": str(envelope.get("from_node") or ""),
        "kind": str(envelope.get("kind") or ""),
        "payload": envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {},
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _default_a2a_secret() -> str:
    env_sec = str(os.environ.get("NOAH_A2A_SECRET") or "").strip()
    if env_sec:
        return env_sec
    try:
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
        sec = str(((cfg.get("gateway") or {}).get("a2a_secret")) or "").strip()
        if sec:
            return sec
    except Exception:
        pass
    try:
        from noah.remote import _read_or_create_token
        return str(_read_or_create_token() or "")
    except Exception:
        return ""


def sign_a2a_envelope(
    payload: dict,
    secret: str,
    *,
    from_node: str = "noah-local",
    kind: str = "task.request",
    msg_id: str | None = None,
    ts: float | None = None,
    nonce: str | None = None,
) -> dict:
    """Сформировать и подписать HMAC-SHA256 конверт протокола A2A."""
    sec = str(secret or "").encode("utf-8")
    if not sec:
        raise ValueError("Секрет A2A не может быть пустым.")
    env = {
        "a2a_version": "1.0",
        "msg_id": msg_id or uuid.uuid4().hex[:16],
        "ts": round(float(ts if ts is not None else time.time()), 3),
        "nonce": nonce or uuid.uuid4().hex[:12],
        "from_node": str(from_node or "noah-local").strip(),
        "kind": str(kind or "task.request").strip(),
        "payload": dict(payload or {}),
    }
    sig = hmac.new(sec, _canonical_a2a_body(env), hashlib.sha256).hexdigest()
    env["sig"] = sig
    return env


def verify_a2a_envelope(
    envelope: dict,
    secret: str,
    *,
    max_age_s: int = 300,
    now: float | None = None,
) -> tuple[bool, str]:
    """Проверить формат, срок свежести и HMAC-SHA256 подпись A2A-конверта."""
    if not isinstance(envelope, dict):
        return False, "Конверт A2A должен быть JSON-объектом."
    sec = str(secret or "").encode("utf-8")
    if not sec:
        return False, "Отсутствует локальный секрет A2A для проверки подписи."
    for req in ("msg_id", "ts", "from_node", "kind", "sig"):
        if not envelope.get(req):
            return False, f"В конверте A2A отсутствует обязательное поле '{req}'."
    try:
        ts_val = float(envelope.get("ts"))
    except (TypeError, ValueError):
        return False, "Некорректная метка времени ts."
    cur = float(now if now is not None else time.time())
    if abs(cur - ts_val) > max(10, int(max_age_s)):
        return False, "Конверт A2A просрочен (окно анти-replay)."
    expected = hmac.new(sec, _canonical_a2a_body(envelope), hashlib.sha256).hexdigest()
    got = str(envelope.get("sig") or "")
    if not hmac.compare_digest(expected, got):
        return False, "Неверная HMAC-подпись конверта A2A."
    return True, ""


_A2A_SEEN_NONCES: dict[str, float] = {}
_A2A_NONCE_LOCK = threading.Lock()


def _check_and_record_a2a_nonce(envelope: dict, data_dir: str | Path | None = None, ttl_s: float = 360.0) -> bool:
    nonce = str(envelope.get("nonce") or envelope.get("msg_id") or "").strip()
    if not nonce:
        return True
    scope = str(Path(data_dir).resolve()) if data_dir is not None else "global"
    key = f"{scope}:{nonce}"
    now = time.time()
    with _A2A_NONCE_LOCK:
        stale = [k for k, exp in _A2A_SEEN_NONCES.items() if exp <= now]
        for k in stale:
            _A2A_SEEN_NONCES.pop(k, None)
        if key in _A2A_SEEN_NONCES:
            return False
        _A2A_SEEN_NONCES[key] = now + max(30.0, float(ttl_s))
        if len(_A2A_SEEN_NONCES) > 4096:
            oldest = sorted(_A2A_SEEN_NONCES.items(), key=lambda kv: kv[1])[:1024]
            for k, _ in oldest:
                _A2A_SEEN_NONCES.pop(k, None)
        return True


def handle_a2a_envelope(
    envelope: dict,
    *,
    secret: str | None = None,
    core=None,
    node_name: str = "noah-local",
    data_dir: str | Path | None = None,
    gateway: GatewayRouter | None = None,
) -> dict:
    """Проверить и исполнить входящее A2A-сообщение от другого узла Ноя."""
    sec = str(secret if secret is not None else _default_a2a_secret())
    ok, why = verify_a2a_envelope(envelope, sec)
    if not ok:
        return {"ok": False, "error": why, "kind": "error"}
    if not _check_and_record_a2a_nonce(envelope, data_dir=data_dir):
        return {"ok": False, "error": "Повторный nonce A2A-конверта (replay).", "kind": "error"}

    kind = str(envelope.get("kind") or "").strip()
    from_node = str(envelope.get("from_node") or "peer").strip()
    payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}

    if kind == "ping":
        return sign_a2a_envelope(
            {"pong": True, "reply_to": envelope.get("msg_id"), "peer": from_node},
            sec,
            from_node=node_name,
            kind="pong",
        )

    if kind == "task.request":
        task_text = str(payload.get("task") or payload.get("text") or "").strip()
        gw = gateway or get_gateway(data_dir=data_dir)
        res = gw.dispatch_incoming(
            channel="a2a",
            sender_id=from_node,
            text=task_text,
            core=core,
            profile=str(payload.get("profile") or ""),
            data_dir=data_dir,
        )
        return sign_a2a_envelope(
            {
                "reply_to": envelope.get("msg_id"),
                "ok": bool(res.get("ok")),
                "tier": res.get("tier"),
                "blocked": bool(res.get("blocked")),
                "reason": res.get("reason", ""),
                "reply": str(res.get("reply") or ""),
            },
            sec,
            from_node=node_name,
            kind="task.response",
        )

    return {"ok": False, "error": f"Неподдерживаемый тип A2A-сообщения: {kind}", "kind": "error"}


def _is_a2a_url_allowed(url: str) -> tuple[bool, str, str]:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme not in ("http", "https"):
        return False, "Разрешены только http/https адреса узлов A2A.", ""
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "В URL узла A2A отсутствует хост.", ""
    if host in ("127.0.0.1", "localhost", "::1") or is_host_allowed(host):
        return True, "", host
    return False, f"Хост '{host}' не разрешён (разрешены localhost/127.0.0.1 или ALLOWED_HOSTS).", host


def send_a2a_task(
    url: str,
    *,
    payload: dict,
    from_node: str = "noah-local",
    kind: str = "task.request",
    secret: str | None = None,
    timeout: int = 10,
) -> tuple[bool, str, dict]:
    """Подписать и отправить A2A-задачу на разрешённый узел Ноя."""
    url_ok, why, host = _is_a2a_url_allowed(url)
    if not url_ok:
        return False, why, {}

    sec = str(secret if secret is not None else _default_a2a_secret())
    if not sec:
        return False, "Не задан секрет A2A (NOAH_A2A_SECRET / gateway.a2a_secret / токен пульта).", {}

    # DLP-контроль исходящего payload до отправки по сети
    payload_str = json.dumps(payload or {}, ensure_ascii=False)
    dlp_ok, dlp_why = inspect_outgoing_text(payload_str)
    if not dlp_ok:
        return False, f"DLP заблокировал отправку A2A: {dlp_why}", {}

    env = sign_a2a_envelope(dict(payload or {}), sec, from_node=from_node, kind=kind)
    try:
        import requests
        r = requests.post(url, json=env, timeout=max(2, int(timeout)))
        if r.status_code >= 400:
            return False, f"Узел {host} вернул HTTP {r.status_code}: {r.text[:200]}", {}
        try:
            body = r.json()
        except Exception:
            body = {"raw": r.text[:400]}
        return True, f"A2A-сообщение ({kind}) доставлено на {host}.", body
    except Exception as exc:
        return False, f"Не удалось связаться с узлом {host}: {exc}", {}


_DEFAULT_GATEWAY: GatewayRouter | None = None
_GATEWAY_LOCK = threading.Lock()


def get_gateway(data_dir: str | Path | None = None) -> GatewayRouter:
    global _DEFAULT_GATEWAY
    if data_dir is not None:
        return GatewayRouter(data_dir=data_dir)
    with _GATEWAY_LOCK:
        if _DEFAULT_GATEWAY is None:
            _DEFAULT_GATEWAY = GatewayRouter()
        return _DEFAULT_GATEWAY
