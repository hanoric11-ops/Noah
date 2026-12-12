"""Feature handlers for the dictation bus domain."""
from __future__ import annotations

from typing import Any


def handle_dictation(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "dictation.action":
        from noah.dictation import clean_dictation_text, get_dictation_manager
        act = str(message.get("action") or "status").strip().lower()
        target = str(message.get("target") or "active_window").strip().lower()
        mgr = get_dictation_manager()
        if act == "format_text":
            txt = clean_dictation_text(str(message.get("text") or ""))
            bus.send({"type": "dictation.result", "ok": bool(txt), "action": act, "text": txt})
            return
        if act == "paste_text":
            res = mgr.process_recognized_text(str(message.get("text") or ""), target=target)
            bus.send({"type": "dictation.result", "action": act, **res})
            return
        if act == "history":
            bus.send({"type": "dictation.result", "ok": True, "action": act, "history": mgr.history()})
            return
        if act == "start":
            res = mgr.start(target=target)
            bus.send({"type": "dictation.result", "action": act, **res})
            return
        if act == "stop":
            res = mgr.stop()
            bus.send({"type": "dictation.result", "action": act, **res})
            return
        if act == "toggle":
            res = mgr.toggle(target=target)
            bus.send({"type": "dictation.result", "action": act, **res})
            return
        st = mgr.status()
        bus.send({"type": "dictation.result", "action": act, **st})
        return
