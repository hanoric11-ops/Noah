"""Feature handlers for the memory bus domain."""
from __future__ import annotations

from typing import Any


def handle_memory(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "memory.sessions":
        items = core._memory.list_sessions(limit=40)
        bus.send({"type": "memory.sessions", "items": items,
                  "current": core._memory.session})
        return

    if msg_type == "memory.history":
        items = core._memory.context(limit=200)
        bus.send({"type": "memory.history", "items": items})
        return

    if msg_type == "chat.open_session":
        sid = str(message.get("session", "") or "").strip()
        if sid and message.get("switch"):
            try:
                other = (
                    hasattr(core._memory, "session_belongs_to_other_profile")
                    and core._memory.session_belongs_to_other_profile(sid)
                )
                if not other:
                    core._memory.session = sid
            except Exception:
                pass
        items = core._memory.get_history(sid, limit=200) if sid else []
        bus.send({"type": "memory.history", "items": items,
                  "session": sid})
        return

    if msg_type == "memory.session.delete":
        sid = str(message.get("session", "") or "")
        n = core._memory.delete_session(sid) if sid else 0
        if hasattr(core, "_clear_answer_cache"):
            core._clear_answer_cache()
        if sid and sid == getattr(core._memory, "session", ""):
            try:
                core._memory.new_session()
            except Exception:
                pass
        bus.send({"type": "memory.sessions",
                  "items": core._memory.list_sessions(limit=40),
                  "current": core._memory.session,
                  "deleted": n})
        bus.send(core._stats_payload())
        return

    if msg_type == "memory.clear":
        n = core._memory.clear_all()
        if hasattr(core, "_clear_answer_cache"):
            core._clear_answer_cache()
        try:
            core._memory.new_session()
        except Exception:
            pass
        bus.send({"type": "memory.sessions",
                  "items": core._memory.list_sessions(limit=40),
                  "current": core._memory.session,
                  "cleared": n})
        bus.send(core._stats_payload())
        return
