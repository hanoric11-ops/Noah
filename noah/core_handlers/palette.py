"""Feature handlers for the palette bus domain."""
from __future__ import annotations

from typing import Any


def handle_palette(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "palette.action":
        from noah import DATA_DIR as _data_dir
        from noah.quick_palette import RecentPaletteStore, search_palette_commands

        act = str(message.get("action") or "search").strip().lower()
        store = RecentPaletteStore(_data_dir)
        if act == "record":
            store.record(str(message.get("command_id") or ""))
            bus.send({"type": "palette.result", "ok": True, "action": act, "recent": store.load()})
            return
        q = str(message.get("query") or "")
        try:
            pal_lim = max(1, min(50, int(message.get("limit", 10) or 10)))
        except (TypeError, ValueError):
            pal_lim = 10
        items = search_palette_commands(q, recent_ids=store.load(), limit=pal_lim)
        bus.send({"type": "palette.result", "ok": True, "action": act, "items": items})
        return
