"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_profiles(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    locks = (getattr(core, "_chat_lock", None), getattr(core, "_profile_chat_lock", None))
    acquired = []
    for lock in locks:
        if lock is None:
            continue
        if lock.acquire(blocking=False):
            acquired.append(lock)
            continue
        for held in reversed(acquired):
            held.release()
        profile = core._active_profile()
        response_type = {
            "profile.switch": "profile.changed",
            "profiles.edit": "profiles.edited",
            "profiles.delete": "profiles.deleted",
        }[msg_type]
        bus.send({"type": response_type, "ok": False, "busy": True,
                  "profile": profile, "active": profile,
                  "known": core._profiles_known(), "user_name": core._profile_user_name(),
                  "message": "Завершите или остановите текущий ответ, затем повторите операцию с профилем."})
        return
    try:
        _apply_profile_message(core, bus, message, msg_type)
    finally:
        for lock in reversed(acquired):
            lock.release()


def _apply_profile_message(core: Any, bus: Any, message: dict, msg_type: str) -> None:
    if msg_type == "profile.switch":
        _r = core._switch_profile(str(message.get("name", "") or ""))
        if hasattr(core, "_clear_answer_cache"):
            core._clear_answer_cache()
        bus.send({"type": "profile.changed", **_r})
        if getattr(core, "_memory", None) is not None:
            try:
                bus.send({"type": "memory.sessions",
                          "items": core._memory.list_sessions(limit=40),
                          "current": core._memory.session})
            except Exception:
                pass
        return

    if msg_type == "profiles.edit":
        _r = core._edit_profile(message)
        bus.send({"type": "profiles.edited", **_r,
                  "old": str(message.get("old") or ""),
                  "new": str(message.get("new") or "").strip()})
        if _r.get("ok"):
            bus.send(core._stats_payload())
        return

    if msg_type == "profiles.delete":
        _r = core._delete_profile(str(message.get("name", "") or ""))
        bus.send({"type": "profiles.deleted", **_r,
                  "name": str(message.get("name") or "").strip()})
        if _r.get("ok"):
            bus.send(core._stats_payload())
        return
