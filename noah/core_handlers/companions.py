"""Feature handler for the companions bus messages."""
from __future__ import annotations

import json
from typing import Any


def handle_companion(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "companion.action":
        comp = str(message.get("companion", "all") or "all").strip().lower()
        act = str(message.get("action", "status") or "status").strip().lower()
        target = str(message.get("target", "") or "").strip().lower()
        from noah import companions as cmp_mod
        from noah.actions.companions import (
            ouroboros as cmp_ouroboros,
            sillytavern as cmp_sillytavern,
            system_informer as cmp_sysinf,
            winhance as cmp_winhance,
        )
        if comp == "system_informer":
            out_txt = cmp_sysinf(
                action=act,
                limit=int(message.get("limit", 12) or 12),
                include_network=bool(message.get("include_network", True)),
                dry_run=bool(message.get("dry_run", False)),
            )
        elif comp == "sillytavern":
            out_txt = cmp_sillytavern(
                action=act,
                port=int(message.get("port", 8000) or 8000),
                target_dir=str(message.get("target_dir", "") or ""),
                direction=str(message.get("direction", "both") or "both"),
                dry_run=bool(message.get("dry_run", False)),
            )
        elif comp == "ouroboros":
            out_txt = cmp_ouroboros(
                action=act,
                prompt=str(message.get("prompt", "") or message.get("query", "") or ""),
                workspace=str(message.get("workspace", "") or message.get("path", "") or ""),
                name=str(message.get("name", "") or ""),
                port=int(message.get("port", cmp_mod.OUROBOROS_DEFAULT_PORT) or cmp_mod.OUROBOROS_DEFAULT_PORT),
                dry_run=bool(message.get("dry_run", False)),
            )
        elif comp == "winhance":
            out_txt = cmp_winhance(
                action=act,
                profile=str(message.get("profile", "balanced") or "balanced"),
                auto_backup=bool(message.get("auto_backup", True)),
                dry_run=bool(message.get("dry_run", False)),
            )
        else:
            out_txt = json.dumps(cmp_mod.list_all_companions_status(), ensure_ascii=False, indent=2)
        bus.send({
            "type": "companion.result",
            "ok": True,
            "companion": comp,
            "action": act,
            "target": target,
            "message": out_txt,
        })
        return
