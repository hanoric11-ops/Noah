"""Feature handlers for the home bus domain."""
from __future__ import annotations

from typing import Any


def handle_home(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "home.action":
        res = core._home_action(message)
        bus.send({"type": "home.widgets", **res})
        if res.get("beat_level") is not None:
            bus.send({"type": "audio.beat", "level": float(res.get("beat_level") or 0.0)})
        if str(res.get("action") or "") == "reminder_done" and res.get("ok"):
            items = core._reminders.pending(limit=30) if core._reminders else []
            profile = getattr(core._reminders, "profile", None)
            profile_tag = {"profile": profile} if isinstance(profile, str) and profile else {}
            bus.send({"type": "reminders.list", "items": items, **profile_tag})
            bus.send(core._stats_payload())
        return
