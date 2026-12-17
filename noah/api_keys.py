"""Scoped, revocable API keys for Noah's OpenAI-compatible endpoint.

Only SHA-256 digests are persisted. Generated credentials contain 256 bits of
randomness, so a slow password hash is unnecessary; compare digests in constant
-time. Provider credentials are deliberately outside this store.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()
_PREFIX = "noah_"
_DEFAULT_SCOPES = ["models:read", "chat:complete"]
_RATE_LIMITS: dict[str, list[float]] = {}
_API_REQUESTS_PER_MINUTE = 60
_API_RATE_WINDOW_S = 60.0


def _store_path() -> Path:
    from noah.paths import app_data_dir
    return Path(app_data_dir()) / "private_api_keys.json"


def _read() -> dict[str, Any]:
    path = _store_path()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) and isinstance(obj.get("keys"), list) else {"keys": []}
    except (OSError, ValueError, TypeError):
        return {"keys": []}


def _write(data: dict[str, Any]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _public(item: dict[str, Any]) -> dict[str, Any]:
    return {k: item.get(k) for k in ("id", "name", "prefix", "scopes", "models", "created_at", "expires_at", "last_used_at", "revoked")}


def create_key(name: str, *, scopes: list[str] | None = None, models: list[str] | None = None,
               expires_in: int | None = None) -> dict[str, Any]:
    """Create an API credential. Raw token is returned only in this response."""
    label = str(name or "").strip()[:80]
    if not label:
        raise ValueError("API key name is required")
    allowed_scopes = {"models:read", "chat:complete"}
    requested = list(dict.fromkeys(str(s) for s in (scopes or _DEFAULT_SCOPES)))
    if not requested or not set(requested).issubset(allowed_scopes):
        raise ValueError("Unsupported API key scope")
    model_ids = list(dict.fromkeys(str(m).strip() for m in (models or []) if str(m).strip()))[:100]
    if expires_in is not None:
        expires_in = int(expires_in)
        if not 60 <= expires_in <= 31536000:
            raise ValueError("expires_in must be between 60 seconds and one year")
    now = int(time.time())
    token = _PREFIX + secrets.token_urlsafe(32)
    item = {
        "id": uuid.uuid4().hex,
        "name": label,
        "prefix": token[:14],
        "digest": _digest(token),
        "scopes": requested,
        "models": model_ids,
        "created_at": now,
        "expires_at": now + expires_in if expires_in else None,
        "last_used_at": None,
        "revoked": False,
    }
    with _LOCK:
        data = _read()
        data["keys"].append(item)
        _write(data)
    return {**_public(item), "key": token}


def list_keys() -> list[dict[str, Any]]:
    with _LOCK:
        return [_public(k) for k in _read()["keys"] if isinstance(k, dict)]


def revoke_key(key_id: str) -> bool:
    changed = False
    with _LOCK:
        data = _read()
        for item in data["keys"]:
            if isinstance(item, dict) and hmac.compare_digest(str(item.get("id") or ""), str(key_id or "")):
                item["revoked"] = True
                changed = True
        if changed:
            _write(data)
    return changed


def check_rate_limit(key_id: str, *, limit: int = _API_REQUESTS_PER_MINUTE,
                     window_seconds: float = _API_RATE_WINDOW_S,
                     now: float | None = None) -> bool:
    """Allow at most ``limit`` calls per rolling window for one generated key.

    The bucket is process-local and bounded; a restart clears it, while expiry
    and revocation remain enforced by ``authenticate`` on every request.
    """
    identity = str(key_id or "").strip()
    if not identity:
        return False
    limit = max(1, int(limit))
    window = max(1.0, float(window_seconds))
    timestamp = float(time.monotonic() if now is None else now)
    cutoff = timestamp - window
    with _LOCK:
        # Periodic stale-bucket cleanup keeps this in-memory guard bounded even
        # if clients rotate through many short-lived keys.
        if len(_RATE_LIMITS) > 4096:
            for stale_id in list(_RATE_LIMITS):
                bucket = _RATE_LIMITS[stale_id]
                if not bucket or bucket[-1] <= cutoff:
                    _RATE_LIMITS.pop(stale_id, None)
        bucket = _RATE_LIMITS.setdefault(identity, [])
        while bucket and bucket[0] <= cutoff:
            bucket.pop(0)
        if len(bucket) >= limit:
            return False
        bucket.append(timestamp)
        return True


def authenticate(token: str) -> dict[str, Any] | None:
    """Validate a key and return its safe authorization context."""
    candidate = str(token or "").strip()
    if not candidate.startswith(_PREFIX) or len(candidate) < 40:
        return None
    digest = _digest(candidate)
    now = int(time.time())
    with _LOCK:
        data = _read()
        for item in data["keys"]:
            if not isinstance(item, dict) or item.get("revoked"):
                continue
            exp = item.get("expires_at")
            if exp and now >= int(exp):
                continue
            if hmac.compare_digest(str(item.get("digest") or ""), digest):
                item["last_used_at"] = now
                _write(data)
                return {"id": item.get("id"), "name": item.get("name"),
                        "scopes": list(item.get("scopes") or []),
                        "models": list(item.get("models") or [])}
    return None
