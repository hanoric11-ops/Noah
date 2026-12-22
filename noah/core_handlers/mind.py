"""Bus-message handlers for one application feature boundary."""
from __future__ import annotations

from typing import Any


def handle_mind(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message without importing the UI or core module."""
    msg_type = str(message.get("type", ""))
    profile = getattr(core, "_profile", "default")
    # ---- v0.33.13: панель «Разум» — память/идеи/модули ----
    if msg_type == "mind.status":
        if core._mind is None:
            bus.send({"type": "mind.status", "ok": False,
                      "message": "Разум недоступен"})
        else:
            _r = core._mind.mind_action("status")
            # явный флаг саморазвития — для переключателя на панели
            try:
                _r["evolve"] = bool(core._mind.evolution.evolve_enabled())
            except Exception:
                _r["evolve"] = False
            bus.send({"type": "mind.status", "ok": True, "data": _r})
        return
    if msg_type == "mind.list":
        kind = str(message.get("kind", "") or "").lower()
        if core._mind is None:
            bus.send({"type": "mind.list", "kind": kind, "ok": False,
                      "items": [], "profile": profile, "message": "Разум недоступен"})
        else:
            _r = core._mind.mind_action("status")
            _items = []
            if kind in ("notes", "memory"):
                _items = core._mind.knowledge.notes(limit=int(message.get("limit", 100)))
            elif kind == "ideas":
                _items = core._mind.evolution.ideas(
                    status=message.get("status"),
                    limit=int(message.get("limit", 50)))
            elif kind == "reflections":
                _items = core._mind.knowledge.reflections(
                    limit=int(message.get("limit", 10)))
            elif kind == "modules":
                _items = core._mind.modules.list_modules()
            bus.send({"type": "mind.list", "kind": kind, "ok": True,
                      "items": _items, "summary": _r, "profile": profile})
        return
    if msg_type == "mind.action":
        action = str(message.get("action", "") or "").lower()
        expected = message.get("expected_profile")
        meta = {"profile": profile}
        if isinstance(message.get("rid"), str):
            meta["rid"] = message["rid"]
        if expected and expected != profile:
            bus.send({"type": "mind.result", "action": action, "ok": False,
                      "result": {"message": "Активный профиль изменился."},
                      **{**meta, "profile": expected}})
            return
        if core._mind is None:
            bus.send({"type": "mind.result", "action": action, "ok": False,
                      "message": "Разум недоступен", **meta})
        elif action in ("graph_snapshot", "graph_sync"):
            from noah.knowledge_graph_view import (
                collect_graph_snapshot,
                sync_personal_to_graph,
            )
            q = str(message.get("query") or message.get("name") or "").strip()
            personal = getattr(core, "_personal", None)
            semantic = getattr(core._mind, "semantic", None)
            sync_res = {"added_edges": 0, "notes_scanned": 0}
            if action == "graph_sync":
                sync_res = sync_personal_to_graph(
                    core._mind.knowledge, personal=personal, semantic=semantic
                )
            snap = collect_graph_snapshot(
                core._mind.knowledge,
                personal=personal,
                semantic=semantic,
                query=q,
                auto_sync=(action == "graph_snapshot"),
            )
            if action == "graph_sync":
                snap["synced"] = sync_res
            bus.send({
                "type": "mind.result",
                "action": action,
                "ok": True,
                "result": {"status": "ok", "snapshot": snap},
                **meta,
            })
        else:
            # передаём аргументы Разума (без action/type/origin/kind)
            kw = {k: v for k, v in message.items()
                  if k not in ("type", "origin", "action", "expected_profile", "rid")}
            if action == "daily_digest":
                try:
                    from noah.home_widgets import HomeWidgetsStore
                    hw = HomeWidgetsStore(
                        data_dir=getattr(core, "_home_widgets_dir", None),
                        profile=str(getattr(core, "_profile", "default") or "default"),
                    )
                    kw.setdefault("parked_tasks", hw.list_parked())
                except Exception:
                    pass
                if getattr(core, "_reminders", None) is not None:
                    try:
                        kw.setdefault("reminders", core._reminders.pending(limit=10))
                    except Exception:
                        pass
            if action == "review_now" or (action == "run_module" and kw.get("confirmed")):
                kw.setdefault("sync", True)
            _r = core._mind.mind_action(action, **kw)
            # Сразу освежаем состояние, заметки и идеи для панели Разума
            # (до mind.result, чтобы последним сообщением шины всегда был mind.result)
            if action in ("remember", "edit", "forget", "idea_add", "approve_idea",
                          "done_idea", "reject_idea", "evolve_on", "evolve_off",
                          "review_now", "run_module"):
                try:
                    _st = core._mind.mind_action("status")
                    try:
                        _st["evolve"] = bool(core._mind.evolution.evolve_enabled())
                    except Exception:
                        _st["evolve"] = False
                    bus.send({"type": "mind.status", "ok": True, "data": _st})
                    bus.send({"type": "mind.list", "kind": "notes", "ok": True,
                              "items": core._mind.knowledge.notes(limit=100),
                              "summary": _st, "profile": profile})
                    bus.send({"type": "mind.list", "kind": "ideas", "ok": True,
                              "items": core._mind.evolution.ideas(limit=50),
                              "summary": _st, "profile": profile})
                    bus.send({"type": "mind.list", "kind": "modules", "ok": True,
                              "items": core._mind.modules.list_modules(),
                              "summary": _st, "profile": profile})
                except Exception:
                    pass
            bus.send({"type": "mind.result", "action": action,
                      "ok": _r.get("status") == "ok", "result": _r, **meta})
        return
