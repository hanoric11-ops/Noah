"""Действия Ноя для Блока 3: Companion Life и Граф знаний."""
from __future__ import annotations

import json
from typing import Any

from noah import DATA_DIR
from noah.actions import Action, register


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
