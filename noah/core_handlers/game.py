"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any
from noah.paths import app_data_dir


def handle_game(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type in ("game.status", "game.connect", "game.command",
                    "game.state", "game.disconnect"):
        from noah.game_bridge import get_bridge as _get_game_bridge
        gb = _get_game_bridge()
        if msg_type == "game.status":
            bus.send({"type": "game.status", "state": gb.status()})
            return
        if msg_type == "game.state":
            st = gb.update_state(message.get("state") or message)
            bus.send({"type": "game.status", "state": st})
            return
        if msg_type == "game.disconnect":
            ok, msg_out = gb.disconnect()
            bus.send({"type": "game.result", "ok": ok, "message": msg_out})
            bus.send({"type": "game.status", "state": gb.status()})
            return
        from noah.user_isolation import resolve_memory_scope
        _g_scope = resolve_memory_scope(
            message,
            default_profile=getattr(core, "_profile", "default"),
            data_dir=app_data_dir(),
        )
        if _g_scope.tier != "owner":
            bus.send({"type": "game.result", "ok": False,
                      "message": "Управление игровым мостом доступно только владельцу."})
            return
        if msg_type == "game.connect":
            ok, msg_out = gb.connect(
                game=str(message.get("game", "minecraft") or "minecraft"),
                host=str(message.get("host", "127.0.0.1") or "127.0.0.1"),
                port=int(message.get("port", 25575) or 25575),
            )
            bus.send({"type": "game.result", "ok": ok, "message": msg_out})
            bus.send({"type": "game.status", "state": gb.status()})
            return
        if msg_type == "game.command":
            ok, msg_out, item = gb.enqueue_command(
                command=str(message.get("command", "") or ""),
                args=message.get("args") if isinstance(message.get("args"), dict) else None,
            )
            bus.send({"type": "game.result", "ok": ok, "message": msg_out, "item": item})
            bus.send({"type": "game.status", "state": gb.status()})
            return
