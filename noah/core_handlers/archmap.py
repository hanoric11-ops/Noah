"""Bus-message handlers for one application feature boundary."""
from __future__ import annotations

import os
from typing import Any


def handle_archmap(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message without importing the UI or core module."""
    msg_type = str(message.get("type", ""))
    if msg_type == "archmap.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        from noah.actions.archmap import archmap_generate, archmap_status
        if act == "generate":
            msg_out = archmap_generate(
                fmt=str(message.get("fmt", "svg") or "svg"),
                repo_path=str(message.get("repo_path", "") or ""),
                description=str(message.get("description", "") or ""),
            )
        else:
            msg_out = archmap_status()
        from noah.actions.archmap import _out_dir
        out_dir = _out_dir()
        arch_ok = not ("ошибка" in msg_out.lower())
        bus.send({
            "type": "archmap.result",
            "ok": arch_ok,
            "action": act,
            "message": msg_out,
            "svg_path": os.path.join(out_dir, "archmap.svg"),
            "html_path": os.path.join(out_dir, "archmap.html"),
        })
        return
