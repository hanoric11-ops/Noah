"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_quick_action(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type == "quick.run":
        _r = core._quick_run(str(message.get("name", "") or ""),
                             message.get("args") if isinstance(message.get("args"), dict) else None)
        bus.send({"type": "action.executed", **_r})
        return
