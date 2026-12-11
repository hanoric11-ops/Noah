"""Действия Ноя для Блока 3: Companion Life и Граф знаний."""
from __future__ import annotations

import json
from typing import Any

from noah import DATA_DIR
from noah.actions.registry import Action, register


def companion_life_status(action: str = "status", minutes: int = 60) -> str:
    """Проверить или настроить фоновую жизнь ассистента (Companion Life)."""
    from noah.companion_life import CompanionLifeEngine
    from noah import config as cfgmod

    cfg = cfgmod.load()
    engine = CompanionLifeEngine(DATA_DIR, config=cfg.get("companion_life"))
    act = (action or "status").strip().lower()

    if act in ("enable", "on"):
        cfg.setdefault("companion_life", {})["enabled"] = True
        cfgmod.save(cfg)
        engine.update_config(cfg.get("companion_life"))
        return "Companion Life включён (тихие часы и анти-спам бюджет активны)."
    if act in ("disable", "off"):
        cfg.setdefault("companion_life", {})["enabled"] = False
        cfgmod.save(cfg)
        engine.update_config(cfg.get("companion_life"))
        return "Companion Life выключен."
    if act == "dnd":
        mins = max(0, int(minutes or 0))
        st = engine.set_dnd(mins)
        if mins == 0:
            return "Режим «Не беспокоить» для Companion Life снят."
        return f"Режим «Не беспокоить» включён на {mins} мин (до конца паузы осталось {st.get('dnd_remaining_min', mins)} мин)."
    if act in ("evaluate", "pulse", "check"):
        ev = engine.evaluate(force=True)
        if ev:
            return f"{ev.get('title')}: {ev.get('text')}"
        return "Сейчас подходящих фоновых событий нет."

    st = engine.status()
    return json.dumps(
        {
            "enabled": st["enabled"],
            "quiet_now": st["quiet_now"],
            "dnd_active": st["dnd_active"],
            "dnd_remaining_min": st["dnd_remaining_min"],
            "count_today": st["count_today"],
            "daily_limit": st["daily_limit"],
            "last_kind": st["last_kind"],
            "history_count": len(st.get("history") or []),
        },
        ensure_ascii=False,
    )


def knowledge_graph(
    action: str = "stats",
    query: str = "",
    src: str = "",
    dst: str = "",
    relation: str = "связь",
) -> str:
    """Работа с графом знаний Ноя: статистика, поиск сущности, синхронизация и связи."""
    from noah.mind.memory import KnowledgeStore
    from noah.personal import PersonalStore
    from noah.knowledge_graph_view import collect_graph_snapshot, sync_personal_to_graph

    act = (action or "stats").strip().lower()
    ks = KnowledgeStore(DATA_DIR / "mind" / "knowledge.db")
    ps: Any = None
    try:
        ps = PersonalStore(DATA_DIR / "personal.db")
    except Exception:
        ps = None

    try:
        if act == "sync":
            res = sync_personal_to_graph(ks, personal=ps)
            st = ks.graph_stats()
            return (
                f"Граф знаний синхронизирован: добавлено связей {res['added_edges']} "
                f"(просмотрено заметок {res['notes_scanned']}). "
                f"Всего: вершин {st['nodes']}, связей {st['edges']}."
            )
        if act == "link":
            if not src.strip() or not dst.strip():
                return "Для создания связи укажите обе сущности: src и dst."
            ok = ks.graph_link(src.strip(), dst.strip(), (relation or "связь").strip())
            return (
                f"Связь создана: {src.strip()} —[{relation.strip()}]→ {dst.strip()}"
                if ok
                else "Не удалось создать связь (пустое имя сущности)."
            )
        if act == "query":
            q = (query or src).strip()
            if not q:
                return "Укажите имя сущности в параметре query."
            node = ks.graph_node(q)
            if not node:
                snap = collect_graph_snapshot(ks, personal=ps, query=q, max_nodes=12, max_edges=24)
                if not snap["nodes"]:
                    return f"Сущность «{q}» в графе знаний не найдена."
                return json.dumps(snap, ensure_ascii=False)
            return json.dumps(node, ensure_ascii=False)
        if act == "snapshot":
            snap = collect_graph_snapshot(ks, personal=ps, query=query.strip(), auto_sync=True)
            return json.dumps(snap, ensure_ascii=False)

        st = ks.graph_stats()
        return f"Граф знаний Ноя: вершин {st['nodes']}, связей {st['edges']}."
    finally:
        try:
            ks.close()
        except Exception:
            pass
        if ps is not None:
            try:
                ps.close()
            except Exception:
                pass


def _active_profile() -> str:
    try:
        from noah import config as cfgmod
        cfg = cfgmod.load() or {}
        prof = str((cfg.get("profiles") or {}).get("active") or "").strip()
        return prof or "default"
    except Exception:
        return "default"


def park_resume(
    action: str = "list",
    title: str = "",
    context: str = "",
    note: str = "",
    checkpoint_id: str = "",
) -> str:
    """Управление отложенными задачами (Park & Resume): park | resume | list | delete."""
    from noah.home_widgets import HomeWidgetsStore

    store = HomeWidgetsStore(data_dir=DATA_DIR, profile=_active_profile())
    act = str(action or "list").strip().lower()
    if act == "park":
        res = store.park_task(title, context=context, note=note)
        if not res.get("ok"):
            return str(res.get("error") or "Не удалось отложить задачу.")
        it = res.get("item") or {}
        return f"Запарковал задачу «{it.get('title')}» (id={it.get('id')})."
    if act == "resume":
        res = store.resume_task(checkpoint_id)
        if not res.get("ok"):
            return str(res.get("error") or "Отложенных задач пока нет.")
        return str(res.get("summary") or "Задача возобновлена.")
    if act == "delete":
        res = store.delete_parked(checkpoint_id)
        return "Отложенный чекпоинт удалён." if res.get("ok") else str(res.get("error") or "Не найден.")
    items = store.list_parked()
    if not items:
        return "Отложенных задач (Park & Resume) сейчас нет."
    lines = ["🅿 Отложенные задачи (Park & Resume):"]
    for it in items[:15]:
        st = "↩ возобновлена" if it.get("status") == "resumed" else "🅿 ожидает"
        ctx = f" — {it['context']}" if it.get("context") else ""
        lines.append(f"• [{it.get('id')}] {it.get('title')} ({st}){ctx}")
    return "\n".join(lines)


def companion_mood(action: str = "status", text: str = "") -> str:
    """Прочитать настроение/тон компаньона Ноя или оценить эмоциональный тон фразы."""
    from noah.companion_life import CompanionLifeEngine, detect_user_tone
    from noah import config as cfgmod

    cfg = cfgmod.load()
    engine = CompanionLifeEngine(DATA_DIR, profile=_active_profile(), config=cfg.get("companion_life"))
    act = str(action or "status").strip().lower()
    if act == "detect" and text.strip():
        res = engine.update_mood_from_interaction(text)
        return json.dumps(res, ensure_ascii=False)
    if act == "analyze" and text.strip():
        return json.dumps(detect_user_tone(text), ensure_ascii=False)
    return json.dumps(engine.mood_snapshot(), ensure_ascii=False)


def daily_digest(hours: int = 24) -> str:
    """Собрать дневной/ночной дайджест фактов памяти, отложенных задач и напоминаний."""
    from noah.mind.memory import KnowledgeStore, MemoryConsolidator
    from noah.home_widgets import HomeWidgetsStore
    from noah.reminders import ReminderStore

    prof = _active_profile()
    db_path = DATA_DIR / "mind" / "memory.db"
    if not db_path.is_file() and (DATA_DIR / "mind" / "knowledge.db").is_file():
        db_path = DATA_DIR / "mind" / "knowledge.db"
    ks = KnowledgeStore(db_path, profile=prof)
    rem_store: ReminderStore | None = None
    try:
        hw = HomeWidgetsStore(data_dir=DATA_DIR, profile=prof)
        rems: list[dict] = []
        rem_db = DATA_DIR / "reminders.db"
        if rem_db.is_file():
            rem_store = ReminderStore(rem_db, profile=prof)
            rems = rem_store.pending(limit=10)
        cons = MemoryConsolidator()
        res = cons.build_daily_digest(
            ks,
            parked_tasks=hw.list_parked(),
            reminders=rems,
            hours=max(1, min(168, int(hours or 24))),
        )
        return str(res.get("markdown") or "Дайджест пуст.")
    finally:
        if rem_store is not None:
            try:
                rem_store.close()
            except Exception:
                pass
        try:
            ks.close()
        except Exception:
            pass


register(
    Action(
        name="park_resume",
        description="Отложить текущую задачу с контекстом (Park & Resume) или вернуться к ранее отложенной задаче",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "park", "resume", "delete"], "description": "Действие: park, resume, list, delete"},
                "title": {"type": "string", "description": "Название задачи при action=park"},
                "context": {"type": "string", "description": "Краткий контекст (на чём остановились)"},
                "note": {"type": "string", "description": "Личная пометка к следующему шагу"},
                "checkpoint_id": {"type": "string", "description": "ID чекпоинта для resume или delete"},
            },
            "required": [],
        },
        risk="safe",
        func=park_resume,
    )
)

register(
    Action(
        name="companion_mood",
        description="Получить текущее состояние настроения Ноя или определить эмоциональный тон текста пользователя",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "detect", "analyze"], "description": "Команда: status, detect, analyze"},
                "text": {"type": "string", "description": "Фраза пользователя для оценки тона"},
            },
            "required": [],
        },
        risk="safe",
        func=companion_mood,
    )
)

register(
    Action(
        name="daily_digest",
        description="Собрать вечерний/ночной дайджест по новым фактам памяти и отложенным задачам за N часов",
        parameters={
            "type": "object",
            "properties": {
                "hours": {"type": "integer", "description": "Период дайджеста в часах (по умолчанию 24)"},
            },
            "required": [],
        },
        risk="safe",
        func=daily_digest,
    )
)

register(
    Action(
        name="companion_life_status",
        description="Статус, пауза «не беспокоить» или настройка фоновой проактивной жизни ассистента (Companion Life)",
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Команда: status, enable, disable, dnd, evaluate",
                },
                "minutes": {
                    "type": "integer",
                    "description": "Минуты для режима dnd (0 — снять паузу)",
                },
            },
            "required": [],
        },
        risk="safe",
        func=companion_life_status,
    )
)

register(
    Action(
        name="knowledge_graph",
        description="Поиск связей в графе знаний Ноя, синхронизация с памятью/проектами и создание новых связей",
        parameters={
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Команда: stats, query, sync, link, snapshot",
                },
                "query": {
                    "type": "string",
                    "description": "Имя сущности для поиска или фильтрации графа",
                },
                "src": {
                    "type": "string",
                    "description": "Исходная сущность для action=link",
                },
                "dst": {
                    "type": "string",
                    "description": "Целевая сущность для action=link",
                },
                "relation": {
                    "type": "string",
                    "description": "Название связи для action=link",
                },
            },
            "required": [],
        },
        risk=lambda args: "confirm" if (args or {}).get("action") == "link" else "safe",
        func=knowledge_graph,
    )
)
