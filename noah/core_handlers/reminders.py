"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_reminders(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type == "reminders.list":
        items = core._reminders.pending(limit=30) if core._reminders else []
        bus.send({"type": "reminders.list", "items": items})
        return

    if msg_type in ("reminders.add", "reminders.remove"):
        _r = core._reminder_mutate(msg_type, message)
        bus.send({"type": "reminders.result", **_r})
        items = core._reminders.pending(limit=30) if core._reminders else []
        bus.send({"type": "reminders.list", "items": items})
        bus.send(core._stats_payload())
        return

    if msg_type == "notifications.list":
        items = (core._reminders.notifications(limit=60)
                 if core._reminders else [])
        bus.send({"type": "notifications.list", "items": items})
        return

    if msg_type == "notifications.clear":
        n = core._reminders.clear_notifications() if core._reminders else 0
        bus.send({"type": "notifications.list", "items": [],
                  "cleared": n})
        return
