"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_profiles(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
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
        bus.send({"type": "profiles.edited", **_r})
        if _r.get("ok"):
            bus.send(core._stats_payload())
        return

    if msg_type == "profiles.delete":
        _r = core._delete_profile(str(message.get("name", "") or ""))
        bus.send({"type": "profiles.deleted", **_r})
        if _r.get("ok"):
            bus.send(core._stats_payload())
        return
