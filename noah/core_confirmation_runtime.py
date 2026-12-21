"""Human-in-the-loop confirmation and chat-cancellation runtime."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def handle_early_bus_message(core: Any, message: dict) -> None:
    """Handle cancellation and confirmation before normal bus dispatch."""
    self = core
    if not isinstance(message, dict):
        return
    message_type = str(message.get("type", "") or "")
    if message_type == "chat.cancel":
        self.cancel_chat()
    elif message_type == "action.confirm_response":
        self._resolve_confirm_response(message)


def resolve_confirm_response(core: Any, message: dict) -> bool:
    """Resolve one pending request from a bus/UI response."""
    self = core
    if not isinstance(message, dict):
        return False
    request_id = message.get("id")
    approved = message.get("approved")
    if not isinstance(request_id, str) or not request_id or type(approved) is not bool:
        return False
    with self._confirm_lock:
        entry = self._pending_confirms.get(request_id)
        if entry is None or entry.get("approved") is not None or entry["event"].is_set():
            return False
        clock = entry.get("clock")
        if clock is not None and clock() >= entry["deadline"]:
            return False
        if self._chat_cancel_event.is_set():
            return False
        entry["approved"] = approved
        entry["remember"] = message.get("remember") is True and entry.get("rememberable", True)
        entry["event"].set()
        return True


def list_pending_confirms(core: Any) -> list[dict]:
    """Return unresolved confirmation requests for remote clients."""
    self = core
    with self._confirm_lock:
        pending = []
        for request_id, entry in self._pending_confirms.items():
            if entry.get("approved") is not None:
                continue
            pending.append({
                "id": request_id,
                "action": str(entry.get("action") or ""),
                "args": str(entry.get("args") or ""),
                "ts": float(entry.get("ts") or 0.0),
            })
        return pending


def save_action_override_to_config(
    name: str,
    approved: bool,
    *,
    load_config_fn: Callable[..., Any],
    save_config_fn: Callable[..., Any],
) -> dict:
    """Persist a raw 'safe'/'deny' action policy into config.json.

    Unlike :func:`save_action_override` this writes the override without
    registry or policy-locked checks — it is the historical module-level
    helper kept importable from ``noah.core``.
    """
    cfg = load_config_fn()
    cfg.setdefault("actions", {}).setdefault("overrides", {})[str(name)] = "safe" if approved else "deny"
    save_config_fn(cfg)
    return cfg


def save_action_override(
    core: Any,
    name: str,
    policy: str,
    *,
    load_config_fn: Callable[..., Any],
    save_config_fn: Callable[..., Any],
) -> None:
    """Persist a remembered allow/deny decision and refresh connected clients."""
    self = core
    if not name or policy not in ("safe", "deny"):
        return
    try:
        try:
            from noah.actions import REGISTRY
            action = REGISTRY.get(str(name))
        except Exception:
            action = None
        if policy == "safe" and bool(getattr(action, "policy_locked", False)):
            # Для operation-level risk policy разрешение задаётся отдельным
            # allowlist ID, а не общим override всего action.
            return
        cfg = load_config_fn()
        cfg.setdefault("actions", {}).setdefault("overrides", {})[str(name)] = policy
        save_config_fn(cfg)
        self._config = cfg
        bus = getattr(self, "_bus", None)
        if bus is not None:
            items = []
            overrides = (cfg.get("actions") or {}).get("overrides") or {}
            for action in (self._actions_registry() or []):
                risk = action.risk_for({}) if hasattr(action, "risk_for") else action.risk
                items.append({
                    "name": action.name,
                    "description": action.description,
                    "risk": risk if isinstance(risk, str) else "динамический",
                    "policy": str(overrides.get(action.name, "auto") or "auto"),
                    "policy_locked": bool(getattr(action, "policy_locked", False)),
                })
            bus.send({"type": "actions.list", "items": items})
            bus.send({"type": "config.updated", "from": "core"})
    except Exception:
        pass


def request_confirm_via_bus(
    core: Any,
    name: str,
    args: dict,
    *,
    threading_module: Any,
    time_module: Any,
) -> bool | None:
    """Request a decision from a connected UI, waiting for decision/cancel/timeout."""
    self = core
    threading = threading_module
    time = time_module
    bus = getattr(self, "_bus", None)
    if bus is None or not getattr(self, "_ui_bus_seen", False):
        return None
    import json as _json
    import uuid as _uuid

    request_id = f"conf_{_uuid.uuid4().hex}"
    event = threading.Event()
    args_preview = _json.dumps(args or {}, ensure_ascii=False)[:280]
    title = f"Разрешить действие «{name}»?"
    details = [f"Действие: {name}", f"Параметры: {args_preview}"]
    rememberable = True
    try:
        from noah.actions import REGISTRY
        action_spec = REGISTRY.get(str(name))
        if action_spec is not None:
            title = str(action_spec.title(args or {}))
            details = [str(row)[:300] for row in action_spec.details(args or {})[:12]]
            rememberable = bool(getattr(action_spec, "rememberable", True))
    except Exception:
        pass
    timeout_s = float(getattr(self, "_confirm_timeout_s", 45.0) or 45.0)
    deadline = time.monotonic() + timeout_s
    entry = {
        "event": event,
        "clock": time.monotonic,
        "deadline": deadline,
        "approved": None,
        "remember": False,
        "rememberable": rememberable,
        "action": str(name),
        "args": args_preview,
        "ts": time.time(),
    }
    with self._confirm_lock:
        self._pending_confirms[request_id] = entry
    try:
        bus.send({
            "type": "chat.status",
            "state": "waiting_confirm",
            "detail": f"жду подтверждения: {name}",
        })
        bus.send({
            "type": "action.confirm_request",
            "id": request_id,
            "action": str(name),
            "title": title,
            "details": details,
            "allow_remember": rememberable,
        })
        while not event.is_set():
            remaining = deadline - time.monotonic()
            if self._chat_cancel_event.is_set() or remaining <= 0:
                break
            event.wait(timeout=min(0.15, remaining))
        with self._confirm_lock:
            self._pending_confirms.pop(request_id, None)
            if self._chat_cancel_event.is_set():
                return False
            approved = entry.get("approved")
        if entry.get("remember") and entry.get("rememberable", True) and approved is not None:
            self._save_action_override(str(name), "safe" if approved else "deny")
        return approved
    except Exception:
        return None
    finally:
        with self._confirm_lock:
            self._pending_confirms.pop(request_id, None)


def cancel_chat(core: Any) -> None:
    """Interrupt active chat and release all outstanding confirmation waits."""
    self = core
    self._chat_seq += 1
    self._chat_cancel_event.set()
    with self._confirm_lock:
        for entry in self._pending_confirms.values():
            if entry.get("approved") is None:
                entry["approved"] = False
            entry["event"].set()
