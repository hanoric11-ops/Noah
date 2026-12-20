"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any
from noah.paths import app_data_dir


def handle_skills(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type in ("skills.plugins", "skills.reload", "skills.toggle",
                    "skills.install", "skills.uninstall"):
        from noah.skills import _registry as _sk_reg, reload_registry as _sk_reload
        if msg_type == "skills.plugins":
            reg = _sk_reg()
            bus.send({"type": "skills.plugins", "items": reg.list_plugins(),
                      "total_skills": len(reg.list_skills())})
            return
        if msg_type == "skills.reload":
            reg = _sk_reload()
            bus.send({"type": "skills.plugins", "items": reg.list_plugins(),
                      "total_skills": len(reg.list_skills())})
            bus.send({"type": "skills.hotplug_result", "ok": True,
                      "message": f"Реестр навыков перезагружен ({len(reg.list_skills())})."})
            return
        from noah.user_isolation import resolve_memory_scope
        _sk_scope = resolve_memory_scope(
            message,
            default_profile=getattr(core, "_profile", "default"),
            data_dir=app_data_dir(),
        )
        if _sk_scope.tier != "owner":
            bus.send({"type": "skills.hotplug_result", "ok": False,
                      "message": "Управление плагинами навыков доступно только владельцу."})
            return
        reg = _sk_reg()
        ok = False
        msg_out = ""
        if msg_type == "skills.toggle":
            ok, msg_out = reg.set_enabled(
                str(message.get("name", "") or ""),
                bool(message.get("enabled", True)),
                source=str(message["source"]) if message.get("source") else "",
            )
        elif msg_type == "skills.install":
            ok, msg_out = reg.install_plugin(str(message.get("path", "") or ""))
        elif msg_type == "skills.uninstall":
            ok, msg_out = reg.uninstall_plugin(str(message.get("name", "") or ""),
                                                source=str(message.get("source") or ""))
        bus.send({"type": "skills.hotplug_result", "ok": ok, "message": msg_out})
        bus.send({"type": "skills.plugins", "items": reg.list_plugins(),
                  "total_skills": len(reg.list_skills())})
        return
