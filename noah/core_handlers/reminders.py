"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_reminders(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    profile = getattr(core._reminders, "profile", None)
    profile_tag = {"profile": profile} if isinstance(profile, str) and profile else {}
    requested_profile = message.get("profile")
    profile_changed = bool(requested_profile and profile_tag and requested_profile != profile)
    if msg_type == "reminders.list":
        items = core._reminders.pending(limit=30) if core._reminders else []
        bus.send({"type": "reminders.list", "items": items, **profile_tag})
        return

    if msg_type in ("reminders.add", "reminders.update", "reminders.remove"):
        _r = ({"ok": False, "message": "Активный профиль изменился."} if profile_changed
              else core._reminder_mutate(msg_type, message))
        rid = message.get("request_id")
        correlation = {"request_id": rid} if isinstance(rid, str) and rid else {}
        bus.send({"type": "reminders.result", **_r, **profile_tag, **correlation})
        items = core._reminders.pending(limit=30) if core._reminders else []
        bus.send({"type": "reminders.list", "items": items, **profile_tag})
        bus.send(core._stats_payload())
        return

    if msg_type == "notifications.list":
        items = (core._reminders.notifications(limit=60)
                 if core._reminders else [])
        bus.send({"type": "notifications.list", "items": items, **profile_tag})
        return

    if msg_type == "notifications.clear":
        if profile_changed:
            bus.send({"type": "notifications.list", "items": core._reminders.notifications(limit=60), **profile_tag})
            return
        n = core._reminders.clear_notifications() if core._reminders else 0
        bus.send({"type": "notifications.list", "items": [],
                  "cleared": n, **profile_tag})
        return
