"""Feature handlers for the personal bus domain."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def handle_personal(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
    *,
    app_data_dir: Callable[..., Any],
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "personal.list":
        _kind = str(message.get("kind", "") or "")
        items = core._personal_list(_kind)
        scope = {"profile": getattr(core, "_profile", "default")} if _kind in {"contacts", "projects", "prefs"} else {}
        bus.send({"type": "personal.list", "kind": _kind, "items": items, **scope})
        return

    if msg_type in ("persona.list", "persona.set", "persona.off",
                    "persona.import", "persona.delete"):
        from noah import personas as _personas_mod
        if msg_type == "persona.list":
            bus.send({
                "type": "persona.list",
                "items": _personas_mod.list_personas(),
                "active": _personas_mod.active_slug(),
            })
            return
        from noah.user_isolation import resolve_memory_scope
        _p_scope = resolve_memory_scope(
            message,
            default_profile=getattr(core, "_profile", "default"),
            data_dir=app_data_dir(),
        )
        if _p_scope.tier != "owner":
            bus.send({"type": "persona.result", "ok": False,
                      "message": "Управление личностью доступно только владельцу."})
            return
        ok = False
        msg_out = ""
        if msg_type == "persona.set":
            slug = str(message.get("slug") or message.get("name") or "").strip()
            ok = _personas_mod.set_active(slug)
            msg_out = (f"Личность «{slug}» включена." if ok
                       else f"Личность «{slug}» не найдена.")
        elif msg_type == "persona.off":
            _personas_mod.off()
            ok = True
            msg_out = "Личность сброшена (обычный Ной)."
        elif msg_type == "persona.import":
            fpath = str(message.get("path", "") or "").strip()
            try:
                res = _personas_mod.import_card(fpath)
                ok = True
                msg_out = f"Карточка «{res['name']}» импортирована."
            except Exception as exc:
                ok = False
                msg_out = str(exc)
        elif msg_type == "persona.delete":
            slug = str(message.get("slug") or message.get("name") or "").strip()
            ok = _personas_mod.delete_persona(slug)
            msg_out = ("Карточка удалена." if ok else "Карточка не найдена.")
        if ok:
            try:
                cache = getattr(core, "_answer_cache", None)
                if isinstance(cache, dict):
                    cache.clear()
            except Exception:
                pass
        bus.send({"type": "persona.result", "ok": ok, "message": msg_out,
                  "active": _personas_mod.active_slug()})
        bus.send({
            "type": "persona.list",
            "items": _personas_mod.list_personas(),
            "active": _personas_mod.active_slug(),
        })
        return

    if msg_type in ("prefs.add", "prefs.delete",
                    "contacts.add", "contacts.delete", "contacts.import",
                    "contacts.export",
                    "skills.add", "skills.delete", "skills.run",
                    "projects.add", "projects.delete", "projects.open"):
        scoped_kind = msg_type.split(".", 1)[0]
        scoped = scoped_kind in {"contacts", "projects"}
        profile = getattr(core, "_profile", "default")
        supplied_profile = message.get("profile")
        scope = {"profile": supplied_profile or profile} if scoped else {}
        if scoped and isinstance(message.get("rid"), str):
            scope["rid"] = message["rid"]
        if scoped and supplied_profile and supplied_profile != profile:
            bus.send({"type": "personal.result", "kind": scoped_kind, "ok": False,
                      "message": "Активный профиль изменился.", **scope})
            return
        _r = core._personal_mutate(msg_type, message)
        if scoped:
            _r = {**_r, "kind": scoped_kind}
        bus.send({"type": "personal.result", **_r, **scope})
        _k = str(_r.get("kind") or msg_type.split(".", 1)[0])
        if _k in ("prefs", "contacts", "skills", "projects"):
            bus.send({"type": "personal.list", "kind": _k,
                      "items": core._personal_list(_k),
                      **({"profile": profile} if scoped or _k == "prefs" else {})})
        if msg_type == "skills.run" and core._reminders is not None:
            profile = getattr(core._reminders, "profile", None)
            profile_tag = {"profile": profile} if isinstance(profile, str) and profile else {}
            bus.send({"type": "reminders.list",
                      "items": core._reminders.pending(limit=30), **profile_tag})
        bus.send(core._stats_payload())
        return
