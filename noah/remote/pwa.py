"""PWA-оболочка и мобильный Пульт управления Блоками 1–5 (Медиа, Виджеты, Сценарии, Коуч)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from noah import __version__
from noah.paths import app_data_dir

PWA_ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">'
    '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0%" stop-color="#06b6d4"/>'
    '<stop offset="100%" stop-color="#4f46e5"/>'
    '</linearGradient></defs>'
    '<rect width="128" height="128" rx="28" fill="#070b12"/>'
    '<circle cx="64" cy="64" r="44" fill="url(#g)" opacity="0.22"/>'
    '<path d="M40 88V40l48 48V40" fill="none" stroke="url(#g)" '
    'stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)


def build_pwa_manifest(start_url: str = "/") -> dict[str, Any]:
    """Сформировать Web App Manifest (PWA) для установки Ноя на экран телефона/ПК."""
    return {
        "name": "Ассистент Ной — Мобильный пульт",
        "short_name": "Ной",
        "description": "Локальный ИИ-помощник: чат, голос, медиа-пульт, виджеты, сценарии и PairDrop.",
        "start_url": start_url or "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "theme_color": "#070b12",
        "background_color": "#070b12",
        "icons": [
            {
                "src": "/icon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any maskable",
            }
        ],
    }


def build_service_worker_js() -> str:
    """Service Worker с безопасным кэшированием статики (без кэширования приватных /api/*)."""
    ver = str(__version__ or "1.0").replace('"', "")
    return f"""const CACHE_NAME = "noah-pwa-{ver}";
const STATIC_URLS = ["/manifest.webmanifest", "/icon.svg"];

self.addEventListener("install", (event) => {{
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_URLS)).catch(() => null)
  );
  self.skipWaiting();
}});

self.addEventListener("activate", (event) => {{
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
}});

self.addEventListener("fetch", (event) => {{
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/v1/")) {{
    return;
  }}
  if (STATIC_URLS.includes(url.pathname)) {{
    event.respondWith(
      fetch(req)
        .then((resp) => {{
          if (resp && resp.ok) {{
            const clone = resp.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, clone)).catch(() => null);
          }}
          return resp;
        }})
        .catch(() => caches.match(req))
    );
  }}
}});
"""


def _active_profile_pwa() -> str:
    try:
        from noah import config as cfgmod
        cfg = cfgmod.load() or {}
        profs = (cfg.get("profiles") or {}) if isinstance(cfg, dict) else {}
        return str(profs.get("active") or "default").strip() or "default"
    except Exception:
        return "default"


def build_remote_deck_snapshot(data_dir: str | Path | None = None, profile: str = "") -> dict[str, Any]:
    """Единый срез Блоков 1–5 для вкладки «Пульт» на телефоне и в PWA."""
    ddir = Path(data_dir) if data_dir else Path(app_data_dir())
    prof = str(profile or "").strip() or _active_profile_pwa()

    media_info: dict[str, Any] = {"ok": False, "title": "", "artist": "", "status": "idle"}
    try:
        from noah.media_control import get_now_playing
        np_d = get_now_playing()
        if isinstance(np_d, dict):
            media_info = np_d
    except Exception:
        pass

    home_info: dict[str, Any] = {"tasks": [], "notes": [], "tasks_summary": "0 из 0"}
    try:
        from noah.home_widgets import HomeWidgetsStore
        home_info = HomeWidgetsStore(ddir, profile=prof).snapshot()
    except Exception:
        pass

    workflows: list[dict[str, Any]] = []
    try:
        from noah.workflow_builder import WorkflowEngine
        workflows = [
            {"id": item["id"], "name": item["name"], "trigger_type": item["trigger_type"],
             "enabled": item["enabled"], "step_count": len(item["steps"])}
            for item in WorkflowEngine(ddir).list_workflows()
        ]
    except Exception:
        pass

    life_info: dict[str, Any] = {}
    try:
        from noah.companion_life import CompanionLifeEngine
        life_info = CompanionLifeEngine(ddir, profile=prof).status()
    except Exception:
        pass

    game_info: dict[str, Any] = {}
    try:
        from noah.game_coach import GameCoachEngine
        game_info = GameCoachEngine(ddir).session_summary()
    except Exception:
        pass

    return {
        "ok": True,
        "media": media_info,
        "home": home_info,
        "workflows": workflows,
        "companion_life": life_info,
        "game": game_info,
    }


def _strict_bool_pwa(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on", "да"):
        return True
    if s in ("0", "false", "no", "off", "нет", ""):
        return False
    return default


def execute_remote_deck_action(
    path: str,
    body: dict[str, Any],
    *,
    data_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Выполнить POST-команду мобильного пульта (медиа, виджеты, workflow, коуч, тишина)."""
    ddir = Path(data_dir) if data_dir else Path(app_data_dir())
    prof = str(body.get("profile") or "").strip() or _active_profile_pwa()

    if path == "/api/media":
        from noah.media_control import control_media, get_now_playing
        cmd = str(body.get("command") or "play_pause").strip().lower()
        ok, msg = control_media(cmd)
        return (200 if ok else 400), {"ok": ok, "message": msg, "media": get_now_playing()}

    if path == "/api/home":
        from noah.home_widgets import HomeWidgetsStore
        store = HomeWidgetsStore(ddir, profile=prof)
        act = str(body.get("action") or "snapshot").strip().lower()
        if act == "task_add":
            r = store.add_task(str(body.get("title") or ""))
            return (200 if r.get("ok") else 400), {**r, "home": store._build_snapshot(r)}
        if act == "task_toggle":
            r = store.toggle_task(str(body.get("id") or ""))
            return (200 if r.get("ok") else 404), {**r, "home": store._build_snapshot(r)}
        if act == "task_delete":
            r = store.delete_task(str(body.get("id") or ""))
            return (200 if r.get("ok") else 404), {**r, "home": store._build_snapshot(r)}
        if act == "tasks_clear_done":
            r = store.clear_done_tasks()
            return 200, {**r, "home": store._build_snapshot(r)}
        if act == "note_add":
            r = store.add_note(str(body.get("text") or ""), category=str(body.get("category") or "note"))
            return (200 if r.get("ok") else 400), {**r, "home": store._build_snapshot(r)}
        if act == "note_toggle":
            r = store.toggle_note(str(body.get("id") or ""))
            return (200 if r.get("ok") else 404), {**r, "home": store._build_snapshot(r)}
        if act == "note_delete":
            r = store.delete_note(str(body.get("id") or ""))
            return (200 if r.get("ok") else 404), {**r, "home": store._build_snapshot(r)}
        return 200, {"ok": True, "home": store.snapshot()}

    if path == "/api/workflows/run":
        from noah.workflow_builder import WorkflowEngine
        wf_id = str(body.get("id") or "").strip()
        if not wf_id:
            return 400, {"ok": False, "error": "Укажите id сценария."}
        res = WorkflowEngine(ddir).run_workflow(wf_id, safe_only=True)
        status = {"not_found": 404, "busy": 409, "store_unavailable": 503}.get(res.get("status"), 200)
        return status, res

    if path == "/api/coach":
        mode = str(body.get("mode") or "coach").strip().lower()
        router = None
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from noah import config as cfgmod
                from noah.brains import Router
                cfg = cfgmod.load() or {}
                brains_cfg = cfg.get("brains") if isinstance(cfg, dict) else None
                if isinstance(brains_cfg, dict) and brains_cfg:
                    router = Router(
                        brains_cfg=brains_cfg,
                        privacy_cfg=cfg.get("privacy") if isinstance(cfg, dict) else None,
                    )
            except Exception:
                router = None
        if mode == "translate_screen":
            from noah.screen_translator import translate_screen
            tr = translate_screen(
                target_lang=str(body.get("target_lang") or "ru"),
                router=router,
                data_dir=ddir,
            )
            return 200, {"ok": bool(tr.get("ok", True)), "mode": mode, **tr}
        from noah.game_coach import GameCoachEngine
        eng = GameCoachEngine(ddir)
        res = eng.coach_from_screen(
            question=str(body.get("question") or ""),
            game_hint=str(body.get("game_hint") or ""),
            ocr_text=body.get("ocr_text"),
            router=router,
        )
        return 200, {"ok": bool(res.get("ok", True)), "mode": "coach", **res}

    if path == "/api/companion_life":
        from noah.companion_life import CompanionLifeEngine
        eng = CompanionLifeEngine(ddir, profile=prof)
        act = str(body.get("action") or "status").strip().lower()
        if act in ("pulse_now", "evaluate"):
            metrics = None
            open_tasks = 0
            top_task_title = ""
            parked_title = ""
            pending_reminders = 0
            upcoming_reminder = None
            try:
                from noah.home_widgets import HomeWidgetsStore, collect_system_metrics
                metrics = collect_system_metrics()
                hw = HomeWidgetsStore(ddir, profile=prof).snapshot()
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
            try:
                from noah.reminders import ReminderStore
                pend = ReminderStore(ddir / "reminders.db").pending(limit=20)
                pending_reminders = len(pend or [])
                if pend and isinstance(pend[0], dict):
                    upcoming_reminder = dict(pend[0])
            except Exception:
                pass
            ev = eng.evaluate(
                metrics=metrics,
                pending_reminders=pending_reminders,
                upcoming_reminder=upcoming_reminder,
                open_tasks=open_tasks,
                top_task_title=top_task_title,
                parked_title=parked_title,
                force=_strict_bool_pwa(body.get("force"), default=True),
            )
            return 200, {"ok": True, "event": ev, "mood_state": eng.mood_snapshot(), "status": eng.status()}
        if act == "feedback":
            kind = str(body.get("kind") or "").strip()
            accepted = _strict_bool_pwa(body.get("accepted"), default=True)
            st = eng.record_feedback(kind, accepted)
            return 200, {"ok": True, "mood_state": eng.mood_snapshot(), "status": st}
        if act == "set_dnd":
            raw_mins = body.get("minutes", 60)
            if isinstance(raw_mins, bool):
                return 400, {"ok": False, "error": "Некорректное значение minutes."}
            try:
                import math as _math
                if raw_mins is None:
                    mins = 0
                else:
                    f_mins = float(raw_mins)
                    if not _math.isfinite(f_mins):
                        return 400, {"ok": False, "error": "Некорректное значение minutes."}
                    mins = int(round(f_mins))
            except (TypeError, ValueError, OverflowError):
                return 400, {"ok": False, "error": "Некорректное значение minutes."}
            st = eng.set_dnd(mins)
            return 200, {"ok": True, "status": st}
        if act in ("enable", "disable", "toggle"):
            cur = bool(eng.status().get("enabled", True))
            nxt = True if act == "enable" else (False if act == "disable" else (not cur))
            st = eng.set_enabled(nxt)
            return 200, {"ok": True, "status": st}
        return 200, {"ok": True, "status": eng.status()}

    return 404, {"ok": False, "error": f"Неизвестная команда пульта: {json.dumps(path)}"}
