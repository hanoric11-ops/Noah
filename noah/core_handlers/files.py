"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_files(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type in ("files.open", "files.search", "files.smart_search",
                    "files.rescan", "files.status"):
        _r = core._files_action(msg_type, message)
        if msg_type == "files.status":
            bus.send({"type": "files.status", "status": _r.get("status", {})})
        else:
            request_id = message.get("request_id")
            correlation = {"request_id": request_id} if isinstance(request_id, str) and request_id else {}
            bus.send({"type": "files.results", **_r, **correlation})
            if msg_type == "files.rescan":
                bus.send({"type": "files.status", "status": _r.get("status", {})})
                bus.send(core._stats_payload())
        return
