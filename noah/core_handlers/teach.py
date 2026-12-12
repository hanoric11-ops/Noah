"""Feature handlers for the teach bus domain."""
from __future__ import annotations

from typing import Any


def handle_teach(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "teach.action":
        from noah.teach_overlay import get_teach_engine

        eng = get_teach_engine()
        core._teach_engine = eng
        act = str(message.get("action") or "status").strip().lower()
        _cfg_obj = getattr(core, "_config", None)
        _ui_lang = str(
            message.get("lang")
            or ((_cfg_obj.get("ui") or {}).get("language") if isinstance(_cfg_obj, dict) else "ru")
            or "ru"
        ).strip().lower()
        if act == "list":
            bus.send({"type": "teach.state", "ok": True, "action": act, "recipes": eng.list_recipes(lang=_ui_lang), **eng.snapshot()})
            return
        if act == "start":
            payload = message.get("steps") or str(message.get("recipe") or message.get("topic") or "first_run")
            st = eng.start_guide(payload, title=str(message.get("title") or ""), lang=_ui_lang)
            bus.send({"type": "teach.state", "action": act, **st})
            return
        if act == "next":
            bus.send({"type": "teach.state", "action": act, **eng.next_step()})
            return
        if act == "prev":
            bus.send({"type": "teach.state", "action": act, **eng.prev_step()})
            return
        if act == "stop":
            bus.send({"type": "teach.state", "action": act, **eng.stop_guide()})
            return
        bus.send({"type": "teach.state", "action": act, **eng.snapshot()})
        return
