"""Proactive context collection and background polling services."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def collect_proactive_context(core: Any, *, fullscreen_probe: Callable[[], bool]) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    from noah import DATA_DIR as _data_dir

    prof = self._active_profile()
    fullscreen_active = False
    try:
        fullscreen_active = bool(fullscreen_probe())
    except Exception:
        pass

    metrics = None
    try:
        from noah.home_widgets import collect_system_metrics
        metrics = collect_system_metrics()
        self._last_proactive_metrics = metrics
    except Exception:
        pass

    pending_cnt = 0
    upcoming_reminder = None
    try:
        if getattr(self, "_reminders", None) is not None:
            pend_items = self._reminders.pending(limit=20) or []
            pending_cnt = len(pend_items)
            if pend_items and isinstance(pend_items[0], dict):
                upcoming_reminder = dict(pend_items[0])
    except Exception:
        pass

    open_tasks = 0
    top_task_title = ""
    parked_title = ""
    try:
        from noah.home_widgets import HomeWidgetsStore
        hw = HomeWidgetsStore(_data_dir, profile=prof).snapshot()
        open_tasks = max(0, int(hw.get("tasks_total", 0) or 0) - int(hw.get("tasks_done", 0) or 0))
        for tk in (hw.get("tasks") or []):
            if isinstance(tk, dict) and not tk.get("done") and tk.get("title"):
                top_task_title = str(tk.get("title") or "")
                break
        for pk in (hw.get("parked") or []):
            if isinstance(pk, dict) and str(pk.get("status") or "parked") == "parked" and pk.get("title"):
                parked_title = str(pk.get("title") or "")
                break
    except Exception:
        pass

    screen_activity = None
    try:
        if getattr(self, "_screenwatcher", None) is not None and hasattr(self._screenwatcher, "activity_profile"):
            screen_activity = self._screenwatcher.activity_profile()
    except Exception:
        pass

    peak_hour = None
    try:
        if getattr(self, "_syswatch", None) is not None and hasattr(self._syswatch, "habits_report"):
            hr = self._syswatch.habits_report(prof)
            hrs = hr.get("hours") or {}
            if int(hr.get("total", 0) or 0) >= 5 and hrs:
                peak_hour = int(max(hrs.items(), key=lambda kv: kv[1])[0])
    except Exception:
        pass

    uname = ""
    try:
        uname = str(self._profile_user_name() or "")
    except Exception:
        uname = ""

    return {
        "metrics": metrics,
        "fullscreen_active": fullscreen_active,
        "pending_reminders": pending_cnt,
        "upcoming_reminder": upcoming_reminder,
        "open_tasks": open_tasks,
        "top_task_title": top_task_title,
        "parked_title": parked_title,
        "screen_activity": screen_activity,
        "peak_hour": peak_hour,
        "user_name": uname,
        "user_busy": bool(getattr(self, "_chat_busy", False)),
    }


def poll_due_reminders(core: Any, bus: Any, *, journal_log: Callable[..., Any]) -> None:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    if self._reminders is None or bus is None:
        return
    try:
        due_items = self._reminders.due()
    except Exception:
        return
    if not due_items:
        return
    for r in due_items:
        rid = r.get("id")
        rtext = str(r.get("text", "") or "").strip()
        rprof = str(r.get("profile", "") or "")
        try:
            self._reminders.mark_done(int(rid))
        except Exception:
            pass
        try:
            self._reminders.notify("Напоминание", rtext, profile=rprof)
        except Exception:
            pass
        journal_log("напоминания", "triggered", detail=f"#{rid}: {rtext[:80]}")
        bus.send({
            "type": "notify.show",
            "title": "Напоминание",
            "text": rtext,
            "id": rid,
            "profile": rprof,
        })
    try:
        bus.send({"type": "reminders.list",
                  "items": self._reminders.pending(limit=30)})
        bus.send({"type": "notifications.list",
                  "items": self._reminders.notifications(limit=60)})
        bus.send(self._stats_payload())
    except Exception:
        pass


def poll_companion_life(core: Any, bus: Any, *, journal_log: Callable[..., Any], os_module: Any, threading_module: Any, time_module: Any) -> None:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    os = os_module
    threading = threading_module
    time = time_module
    if bus is None or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        cfg = getattr(self, "_config", None) or {}
        life_cfg = cfg.get("companion_life") if isinstance(cfg, dict) else {}
        if not isinstance(life_cfg, dict) or not bool(life_cfg.get("enabled", True)):
            return

        from noah import DATA_DIR as _data_dir
        from noah.companion_life import CompanionLifeEngine
        engine = CompanionLifeEngine(
            _data_dir,
            profile=self._active_profile(),
            config=life_cfg,
        )
        ctx = self._collect_proactive_context()
        ev = engine.evaluate(
            metrics=ctx.get("metrics"),
            fullscreen_active=bool(ctx.get("fullscreen_active", False)),
            pending_reminders=int(ctx.get("pending_reminders", 0) or 0),
            upcoming_reminder=ctx.get("upcoming_reminder"),
            user_busy=bool(ctx.get("user_busy", False)),
            open_tasks=int(ctx.get("open_tasks", 0) or 0),
            top_task_title=str(ctx.get("top_task_title") or ""),
            parked_title=str(ctx.get("parked_title") or ""),
            screen_activity=ctx.get("screen_activity"),
            peak_hour=ctx.get("peak_hour"),
            user_name=str(ctx.get("user_name") or ""),
            force=False,
        )
        if ev:
            journal_log("жизнь", "companion_pulse", detail=f"{ev.get('kind')}: {ev.get('title')}")
            bus.send({
                "type": "companion_life.pulse",
                "event": ev,
                "mood_state": engine.mood_snapshot(),
                "status": engine.status(),
            })
        # Фоновый проактивный самоанализ (если пользователь включил evolve и сейчас не занят)
        if (
            not ctx.get("user_busy")
            and not ctx.get("fullscreen_active")
            and getattr(self, "_mind", None) is not None
            and hasattr(self._mind, "evolution")
            and not getattr(self, "_proactive_evo_running", False)
        ):
            evo = self._mind.evolution
            if evo.evolve_enabled():
                self._proactive_evo_running = True

                def _bg_evo() -> None:
                    try:
                        res = evo.pulse(user_busy=bool(getattr(self, "_chat_busy", False)))
                        if isinstance(res, dict) and bus is not None:
                            journal_log("разум", "proactive_evolution_pulse", detail=str(res.get("mode") or "bg"))
                            new_cnt = int(res.get("new_ideas_count", 0) or 0)
                            idea_ttl = str(res.get("latest_idea_title") or "").strip()
                            st_cur = engine.status()
                            if (
                                new_cnt > 0
                                and not st_cur.get("quiet_now")
                                and not st_cur.get("dnd_active")
                            ):
                                ev_idea = {
                                    "kind": "selfdev_idea",
                                    "title": f"Новая идея саморазвития ({new_cnt})" if new_cnt > 1 else "Новая идея саморазвития",
                                    "text": (
                                        f"В фоновом самоанализе родилась идея: «{idea_ttl}»."
                                        if idea_ttl
                                        else "Фоновый самоанализ подготовил предложения по улучшению в разделе «Разум»."
                                    ),
                                    "emotion": "curious",
                                    "ts": time.time(),
                                    "suggested_action": {
                                        "label": "Открыть Разум",
                                        "action_type": "switch_page",
                                        "payload": {"page": "mind"},
                                    },
                                }
                                bus.send({
                                    "type": "companion_life.pulse",
                                    "event": ev_idea,
                                    "mood_state": engine.mood_snapshot(),
                                    "status": st_cur,
                                })
                    except Exception:
                        pass
                    finally:
                        self._proactive_evo_running = False

                threading.Thread(target=_bg_evo, daemon=True, name="noah-proactive-evo").start()
    except Exception:
        pass


def poll_workflows(core: Any, bus: Any, *, journal_log: Callable[..., Any], os_module: Any, threading_module: Any) -> None:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    os = os_module
    threading = threading_module
    if bus is None or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    if getattr(self, "_workflows_polling", False):
        return
    self._workflows_polling = True

    def _run_wf_poll() -> None:
        try:
            from noah import DATA_DIR as _data_dir
            from noah.workflow_builder import WorkflowEngine

            eng = WorkflowEngine(_data_dir)
            wfs = eng.list_workflows()
            if not wfs:
                return
            metrics = None
            try:
                from noah.home_widgets import collect_system_metrics
                metrics = collect_system_metrics()
            except Exception:
                pass
            runs = eng.poll_triggers(metrics=metrics)
            for r in runs:
                journal_log("сценарии", "workflow_triggered", detail=f"{r.get('wf_name')}: ok={r.get('ok')}")
                bus.send({
                    "type": "automation.result",
                    "ok": bool(r.get("ok")),
                    "action": "wf_trigger",
                    "message": f"Авто-сценарий «{r.get('wf_name')}» ({r.get('trigger')}): шагов {r.get('steps_done')}.",
                    "workflows": eng.list_workflows(),
                    "last_run": r,
                })
        except Exception:
            pass
        finally:
            self._workflows_polling = False

    threading.Thread(target=_run_wf_poll, daemon=True, name="noah-workflows-poll").start()
