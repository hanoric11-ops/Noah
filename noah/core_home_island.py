"""Island widgets, timers, clipboard, and avatar actions."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def handle_home_island(
    core: Any,
    message: dict,
    act: str,
    store: Any,
    *,
    clip_store_class: Any,
    time_module: Any,
    enumerate_desktop_windows: Callable[..., Any],
) -> dict | None:
    """Handle island-specific task, clipboard, timer, and avatar actions."""
    self = core
    ClipStore = clip_store_class
    time = time_module
    if act == "park_task":
        r = store.park_task(
            str(message.get("title") or ""),
            context=str(message.get("context") or ""),
            active_window=str(message.get("active_window") or ""),
            open_apps=message.get("open_apps"),
            note=str(message.get("note") or ""),
        )
        return {"action": act, **r}
    if act in ("resume_task", "resume_parked"):
        r = store.resume_task(str(message.get("id") or ""))
        out = {"action": act, **r}
        if r.get("ok"):
            it = r.get("item") if isinstance(r.get("item"), dict) else {}
            out["hud"] = {
                "badge": "▶",
                "title": "Возврат к задаче",
                "text": str(it.get("title") or r.get("summary") or "")[:64],
            }
        return out
    if act == "delete_parked":
        r = store.delete_parked(str(message.get("id") or ""))
        return {"action": act, **r}
    if act == "park_list":
        return {"ok": True, "action": act, "parked": store.list_parked()}
    if act == "keep_awake":
        from noah.island_tools import get_keep_awake_controller
        ctrl = get_keep_awake_controller()
        try:
            mins = max(0, int(message.get("duration_min") or 0))
        except (TypeError, ValueError):
            mins = 0
        if message.get("toggle"):
            res = ctrl.toggle(duration_min=mins, keep_display=True)
        elif message.get("enabled") is True:
            res = ctrl.enable(duration_min=mins, keep_display=True)
        elif message.get("enabled") is False:
            res = ctrl.disable()
        else:
            res = ctrl.status()
        return {
            "action": act,
            **res,
            "hud": {
                "badge": "☕" if res.get("enabled") else "🌙",
                "title": "Не спать: ВКЛ" if res.get("enabled") else "Не спать: ВЫКЛ",
                "text": str(res.get("summary") or "")[:64],
                "accent": "#F59E0B" if res.get("enabled") else "#64748B",
            },
        }
    if act == "telemetry_sample":
        from noah.island_tools import get_telemetry_sampler
        tel = get_telemetry_sampler().sample(include_gpu=bool(message.get("include_gpu", True)))
        return {"ok": True, "action": act, "telemetry": tel}
    if act == "clipboard_list":
        try:
            limit = max(1, min(25, int(message.get("limit") or 15)))
        except (TypeError, ValueError):
            limit = 15
        cpath = getattr(self, "_cliplog_path", None)
        if not cpath:
            from noah.paths import app_data_dir as _app_dd
            cpath = _app_dd() / "cliplog.db"
        items: list[dict] = []
        try:
            st = ClipStore(str(cpath))
            items = st.recent(limit=limit)
            st.close()
        except Exception:
            items = []
        return {"ok": True, "action": act, "clipboard_items": items}
    if act == "clipboard_copy":
        from noah.actions.clip import _clipboard_write
        txt = str(message.get("text") or "")
        if not txt:
            return {"ok": False, "action": act, "error": "Пустой текст."}
        msg_out = _clipboard_write(txt)
        ok_clip = not str(msg_out or "").lower().startswith(("ошибка", "не удалось", "недоступ"))
        return {
            "ok": ok_clip,
            "action": act,
            "message": msg_out,
            "hud": {"badge": "📋", "title": "В буфере обмена" if ok_clip else "Ошибка буфера", "text": txt.replace("\n", " ")[:48], "accent": "#10B981" if ok_clip else "#EF4444"},
        }
    if act in ("timers_list", "timer_start", "timer_toggle", "timer_delete"):
        from noah.island_tools import get_timer_manager
        tmgr = get_timer_manager()
        if act == "timer_start":
            import math as _math
            raw_min = message.get("minutes")
            if isinstance(raw_min, bool):
                return {"ok": False, "action": act, "error": "Некорректная длительность таймера."}
            try:
                mins_f = 5.0 if raw_min is None else float(raw_min)
            except (TypeError, ValueError):
                return {"ok": False, "action": act, "error": "Некорректная длительность таймера."}
            if not _math.isfinite(mins_f):
                return {"ok": False, "action": act, "error": "Некорректная длительность таймера."}
            if mins_f <= 0:
                mins_f = 1.0
            tid_arg = str(message.get("id") or message.get("timer_id") or "").strip() or None
            tm = tmgr.start_timer(
                minutes=mins_f,
                label=str(message.get("label") or "Таймер"),
                timer_id=tid_arg,
            )
            active, finished = tmgr.snapshot()
            return {"ok": True, "action": act, "timer": tm, "timers": active, "finished": finished}
        if act == "timer_toggle":
            tid_arg = str(message.get("id") or message.get("timer_id") or "").strip()
            tm = tmgr.toggle_timer(tid_arg)
            active, finished = tmgr.snapshot()
            return {"ok": tm is not None, "action": act, "timer": tm, "timers": active, "finished": finished}
        if act == "timer_delete":
            tid_arg = str(message.get("id") or message.get("timer_id") or "").strip()
            ok_d = tmgr.remove_timer(tid_arg)
            active, finished = tmgr.snapshot()
            return {"ok": ok_d, "action": act, "timers": active, "finished": finished}
        active, finished = tmgr.snapshot()
        return {"ok": True, "action": act, "timers": active, "finished": finished}
    if act == "park_current":
        active_win = ""
        open_apps: list[str] = []
        try:
            wins = enumerate_desktop_windows(
                exclude_titles=("Ной", "Noah", "NoahIsland", "Noah Avatar", "Аватар Ной"),
            )
            titles = [str(getattr(w, "title", "") or "").strip() for w in wins if str(getattr(w, "title", "") or "").strip()]
            if titles:
                active_win = titles[0][:140]
                open_apps = titles[:6]
        except Exception:
            pass
        title = str(message.get("title") or active_win or f"Контекст от {time.strftime('%H:%M')}")
        r = store.park_task(
            title,
            context="Быстрая парковка из Островка Ноя",
            active_window=active_win,
            open_apps=open_apps,
        )
        out = {"action": act, **r}
        if r.get("ok"):
            out["hud"] = {
                "badge": "📌",
                "title": "Окно запарковано",
                "text": title[:54],
                "accent": "#38BDF8",
            }
        return out
    if act == "avatar_beat":
        import math as _math
        from noah.avatar_effects import compute_audio_beat
        pcm = message.get("pcm")
        if isinstance(pcm, (bytes, bytearray, memoryview)):
            lvl = compute_audio_beat(bytes(pcm))
        else:
            try:
                raw_l = float(message.get("level") or 0.0)
                lvl = max(0.0, min(1.0, raw_l)) if _math.isfinite(raw_l) else 0.0
            except Exception:
                lvl = 0.0
        return {"ok": True, "action": act, "beat_level": lvl}

    return None
