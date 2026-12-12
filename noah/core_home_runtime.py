"""Home action router with injected compatibility and infrastructure ports."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from noah.core_home_island import handle_home_island
from noah.core_home_media import handle_home_media
from noah.core_home_shelf import handle_home_shelf


def dispatch_home_action(
    self: Any,
    message: dict,
    *,
    path_class: Any,
    clip_store_class: Any,
    time_module: Any,
    enumerate_desktop_windows: Callable[..., Any],
) -> dict:
    """Route a home action to widgets, shelf, media, or island behavior."""
    from noah.home_widgets import (
        HomeWidgetsStore,
        build_home_snapshot,
        collect_system_metrics,
        get_home_weather,
        scan_cleanup_summary,
    )
    from noah.media_control import get_media_status, send_media_command
    act = str(message.get("action") or "snapshot").strip().lower()
    prof = str(getattr(self, "_profile", "default") or "default")
    store = HomeWidgetsStore(
        data_dir=getattr(self, "_home_widgets_dir", None),
        profile=prof,
    )
    ui_cfg = (self._config.get("ui") or {}) if isinstance(getattr(self, "_config", None), dict) else {}
    weather_auto = bool(ui_cfg.get("home_weather_auto", False))
    city = str(message.get("city") or "").strip()
    if act in ("snapshot", "refresh"):
        res = build_home_snapshot(
            store=store,
            profile=prof,
            city=city,
            weather_force=bool(message.get("weather_force", False)),
            weather_auto=weather_auto,
            cleanup_force=bool(message.get("cleanup_force", False)),
            include_system=bool(message.get("include_system", True)),
            config=getattr(self, "_config", None),
        )
        res["action"] = act
        return res
    if act == "task_add":
        r = store.add_task(str(message.get("title") or ""))
        return {"action": act, **r}
    if act == "task_toggle":
        r = store.toggle_task(str(message.get("id") or ""))
        return {"action": act, **r}
    if act == "task_delete":
        r = store.delete_task(str(message.get("id") or ""))
        return {"action": act, **r}
    if act == "tasks_clear_done":
        r = store.clear_done_tasks()
        return {"action": act, **r}
    if act == "note_add":
        r = store.add_note(
            str(message.get("text") or ""),
            category=str(message.get("category") or "note"),
        )
        return {"action": act, **r}
    if act == "note_toggle":
        r = store.toggle_note(str(message.get("id") or ""))
        return {"action": act, **r}
    if act == "note_delete":
        r = store.delete_note(str(message.get("id") or ""))
        return {"action": act, **r}
    if act == "weather":
        w = get_home_weather(
            city=city,
            force=bool(message.get("force", True)),
            auto_fetch=True,
            config=getattr(self, "_config", None),
        )
        return {"ok": bool(w.get("ok")), "action": act, "weather": w}
    if act == "cleanup_scan":
        cl = scan_cleanup_summary(force=True)
        sys_m = collect_system_metrics()
        return {"ok": bool(cl.get("ok")), "action": act, "cleanup": cl, "system": sys_m}
    if act == "system":
        return {"ok": True, "action": act, "system": collect_system_metrics()}
    if act == "reminder_done":
        if self._reminders is None:
            return {"ok": False, "action": act, "message": "Напоминания недоступны."}
        rid_raw = message.get("id")
        if rid_raw is None or rid_raw == "":
            rid = None
        else:
            try:
                rid = int(rid_raw)
            except (TypeError, ValueError):
                return {"ok": False, "action": act, "message": "Неверный ID напоминания."}
        if rid is None:
            pending = self._reminders.pending(limit=1)
            if not pending:
                return {"ok": False, "action": act, "message": "Активных напоминаний нет."}
            rid = int(pending[0]["id"])
        item = self._reminders.get(rid)
        if item is None:
            return {"ok": False, "action": act, "reminder_id": rid, "message": "Напоминание не найдено."}
        self._reminders.mark_done(rid)
        return {
            "ok": True,
            "action": act,
            "reminder_id": rid,
            "message": f"Напоминание #{rid} отмечено выполненным.",
        }
    shelf_result = handle_home_shelf(message, act, path_class=path_class)
    if shelf_result is not None:
        return shelf_result

    media_result = handle_home_media(
        message,
        act,
        get_media_status=get_media_status,
        send_media_command=send_media_command,
    )
    if media_result is not None:
        return media_result

    island_result = handle_home_island(
        self,
        message,
        act,
        store,
        clip_store_class=clip_store_class,
        time_module=time_module,
        enumerate_desktop_windows=enumerate_desktop_windows,
    )
    if island_result is not None:
        return island_result

    return {"ok": False, "action": act, "message": f"Неизвестное действие Главной: {act}"}
