"""Действие agent_plan (Этап 2: планировщик и пул под-агентов Ноя)."""
from __future__ import annotations

from noah.actions import Action, register
from noah.agents import AgentBudget, get_agent_pool


def agent_plan(action: str = "status", goal: str = "",
               task_id: str = "", max_steps: int = 0,
               allow_confirm: bool = False) -> str:
    """Управление планировщиком и пулом под-агентов Ноя."""
    pool = get_agent_pool()
    act = str(action or "status").strip().lower()

    if act == "status":
        snap = pool.status_snapshot(limit=0)
        c = snap["counts"]
        lines = [
            f"Пул агентов (роли: {', '.join(snap['roles'].keys())}): "
            f"задач={c['total']}, в работе={c['running']}, "
            f"ожидают подтверждения={c['waiting_confirm']}, завершено={c['done']}"
        ]
        for t in snap["tasks"][:20]:
            lines.append(
                f"- {t['task_id']} [{t['status']}] ({len(t['steps'])} шаг., {t['elapsed_s']}с): "
                f"{t['goal'][:80]}"
            )
        return "\n".join(lines)

    if act == "plan":
        if not str(goal or "").strip():
            return "Укажите цель (goal) для декомпозиции."
        try:
            ms = max(0, int(max_steps or 0))
        except (TypeError, ValueError):
            ms = 0
        task = pool.create_plan(goal, max_steps=ms, use_llm=True)
        lines = [f"План {task.task_id} ({len(task.steps)} шагов) для «{task.goal}»:"]
        for s in task.steps:
            deps = f" [после {', '.join(s.depends_on)}]" if s.depends_on else ""
            lines.append(f"  {s.step_id}. [{s.role}]{deps} {s.goal}")
        return "\n".join(lines)

    if act == "run":
        if not str(goal or "").strip():
            return "Укажите цель (goal) для запуска пула агентов."
        try:
            ms = max(0, int(max_steps or 0))
        except (TypeError, ValueError):
            ms = 0
        task = pool.run_task(
            goal,
            budget=AgentBudget(max_steps=ms, allow_confirm_actions=bool(allow_confirm)),
            use_llm=True,
        )
        lines = [f"Пул агентов {task.task_id} завершён: статус={task.status} ({task.elapsed_s}с)"]
        for s in task.steps:
            lines.append(f"  • {s.step_id} [{s.role}] -> {s.status}: {s.output[:140]}")
        if task.final_answer:
            lines.append("Итог:\n" + task.final_answer[:1200])
        return "\n".join(lines)

    if act == "cancel":
        tid = str(task_id or "").strip()
        if not tid:
            return "Укажите task_id для отмены."
        ok = pool.cancel_task(tid)
        return f"Задача {tid} отменена." if ok else f"Задача {tid} не найдена."

    return f"Неизвестное под-действие agent_plan: «{act}». Доступно: status, plan, run, cancel."


def _agent_risk(args: dict) -> str:
    act = str((args or {}).get("action", "status")).strip().lower()
    if act in ("run", "cancel"):
        return "confirm"
    return "safe"


register(Action(
    name="agent_plan",
    description=(
        "Планировщик и пул под-агентов Ноя (Этап 2): декомпозиция задачи (plan), "
        "запуск под-агентов (run), статус пула (status) и отмена (cancel)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "plan", "run", "cancel"],
                "description": "Под-действие планировщика/пула агентов.",
            },
            "goal": {"type": "string", "description": "Цель задачи."},
            "task_id": {"type": "string", "description": "ID задачи для отмены."},
            "max_steps": {"type": "integer", "description": "Необязательный лимит шагов (0 — без ограничений).", "default": 0},
            "allow_confirm": {"type": "boolean", "default": False},
        },
        "required": ["action"],
    },
    risk=_agent_risk,
    func=agent_plan,
))
