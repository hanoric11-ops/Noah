"""Feature handlers for the companion life bus domain."""
from __future__ import annotations

from typing import Any


def handle_companion_life(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "companion_life.action":
        from noah import DATA_DIR as _data_dir
        from noah.companion_life import CompanionLifeEngine
        act = str(message.get("action") or "status").strip().lower()
        cfg = getattr(core, "_config", None) or {}
        life_cfg = cfg.get("companion_life") if isinstance(cfg, dict) else {}
        engine = CompanionLifeEngine(
            _data_dir,
            profile=getattr(core, "_active_profile", lambda: "default")(),
            config=life_cfg,
        )
        if act in ("evaluate", "pulse_now"):
            ctx = (
                core._collect_proactive_context()
                if hasattr(core, "_collect_proactive_context")
                else {}
            )
            metrics = ctx.get("metrics")
            if metrics is None:
                try:
                    from noah.home_widgets import collect_system_metrics
                    metrics = collect_system_metrics()
                except Exception:
                    metrics = None
            pending_cnt = int(ctx.get("pending_reminders", 0) or 0)
            if not pending_cnt:
                try:
                    if getattr(core, "_reminders", None):
                        pending_cnt = len(core._reminders.pending(limit=20) or [])
                except Exception:
                    pass
            ev = engine.evaluate(
                metrics=metrics,
                pending_reminders=pending_cnt,
                upcoming_reminder=ctx.get("upcoming_reminder"),
                open_tasks=int(ctx.get("open_tasks", 0) or 0),
                top_task_title=str(ctx.get("top_task_title") or ""),
                parked_title=str(ctx.get("parked_title") or ""),
                screen_activity=ctx.get("screen_activity"),
                peak_hour=ctx.get("peak_hour"),
                user_name=str(ctx.get("user_name") or ""),
                force=bool(message.get("force", True)),
            )
            bus.send({
                "type": "companion_life.result",
                "ok": True,
                "action": act,
                "event": ev,
                "mood_state": engine.mood_snapshot(),
                "status": engine.status(),
            })
            return
        if act == "feedback":
            kind = str(message.get("kind") or "").strip()
            accepted = bool(message.get("accepted", True))
            st = engine.record_feedback(kind, accepted)
            bus.send({
                "type": "companion_life.result",
                "ok": True,
                "action": act,
                "mood_state": engine.mood_snapshot(),
                "status": st,
            })
            return
        if act == "set_dnd":
            try:
                mins = int(message.get("minutes", 60) or 0)
            except (TypeError, ValueError):
                bus.send({
                    "type": "companion_life.result",
                    "ok": False,
                    "action": act,
                    "error": "Некорректное значение minutes.",
                })
                return
            st = engine.set_dnd(mins)
            bus.send({
                "type": "companion_life.result",
                "ok": True,
                "action": act,
                "mood_state": engine.mood_snapshot(),
                "status": st,
            })
            return
        if act in ("enable", "disable", "toggle"):
            cur_on = bool((life_cfg or {}).get("enabled", True))
            new_on = True if act == "enable" else (False if act == "disable" else (not cur_on))
            try:
                from noah import config as cfgmod
                fresh = cfgmod.load()
                fresh.setdefault("companion_life", {})["enabled"] = new_on
                cfgmod.save(fresh)
                if isinstance(getattr(core, "_config", None), dict):
                    core._config.setdefault("companion_life", {})["enabled"] = new_on
                engine.update_config(fresh.get("companion_life"))
            except Exception:
                engine.set_enabled(new_on)
            bus.send({
                "type": "companion_life.result",
                "ok": True,
                "action": act,
                "mood_state": engine.mood_snapshot(),
                "status": engine.status(),
            })
            return
        if act == "reset_today":
            st = engine.reset_today()
            bus.send({
                "type": "companion_life.result",
                "ok": True,
                "action": act,
                "mood_state": engine.mood_snapshot(),
                "status": st,
            })
            return
        bus.send({
            "type": "companion_life.result",
            "ok": True,
            "action": act,
            "mood_state": engine.mood_snapshot(),
            "status": engine.status(),
        })
        return
