"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any
from noah.paths import app_data_dir


def handle_gateway(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type in ("gateway.status", "gateway.inbound", "a2a.message"):
        from noah.gateway import get_gateway as _get_gw, handle_a2a_envelope as _handle_a2a
        gw = _get_gw(data_dir=app_data_dir())
        if msg_type == "gateway.status":
            bus.send({"type": "gateway.status", "state": gw.status()})
            return
        if msg_type == "gateway.inbound":
            res = gw.dispatch_incoming(
                channel=str(message.get("channel") or "external"),
                sender_id=str(message.get("sender_id") or ""),
                text=str(message.get("text") or message.get("content") or ""),
                core=core,
                profile=str(message.get("profile") or ""),
                chat_id=str(message.get("chat_id") or ""),
                data_dir=app_data_dir(),
            )
            bus.send({"type": "gateway.reply", **res})
            return
        if msg_type == "a2a.message":
            env = message.get("envelope") if isinstance(message.get("envelope"), dict) else message
            sec = message.get("secret")
            res = _handle_a2a(
                env,
                secret=str(sec) if sec is not None else None,
                core=core,
                data_dir=app_data_dir(),
                gateway=gw,
            )
            bus.send({"type": "a2a.reply", **res})
            return
