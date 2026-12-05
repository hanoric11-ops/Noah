"""Действие gui_agent (Этап 3: экранный агент UI-TARS-desktop с подтверждением)."""
from __future__ import annotations

import json

from noah.actions import Action, register
from noah.gui_agent import GUIAgent

_GUI_AGENT = GUIAgent()


def gui_agent(action: str = "observe", steps_json: str = "",
              step_json: str = "", dry_run: bool = False,
              question: str = "", target_text: str = "") -> str:
    """Управление GUI-действиями на экране через валидацию и подтверждение владельца."""
    act = str(action or "observe").strip().lower()
    if act == "observe":
        res = _GUI_AGENT.observe(question=question)
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "find_text":
        res = _GUI_AGENT.find_element_by_text(target_text or question)
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "click_text":
        res = _GUI_AGENT.click_text(target_text or question, dry_run=bool(dry_run))
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "plan":
        ok, steps, err = _GUI_AGENT.plan_from_json(steps_json or step_json or "[]")
        if not ok:
            return f"План GUI отклонён: {err}"
        return json.dumps({"ok": True, "steps": [s.to_dict() for s in steps]}, ensure_ascii=False, indent=2)

    if act == "act":
        raw = step_json or steps_json
        if not raw:
            return "Укажите step_json или steps_json для gui_agent(action='act')."
        ok, steps, err = _GUI_AGENT.plan_from_json(
            raw if raw.lstrip().startswith("[") else f"[{raw}]"
        )
        if not ok:
            return f"Шаг GUI отклонён: {err}"
        results = [_GUI_AGENT.execute_step(st, dry_run=bool(dry_run)) for st in steps]
        return json.dumps({"ok": all(r.get("ok") for r in results), "results": results},
                          ensure_ascii=False, indent=2)

    return f"Неизвестное под-действие gui_agent: «{act}». Доступно: observe, plan, act."


def _gui_risk(args: dict) -> str:
    act = str((args or {}).get("action", "observe")).strip().lower()
    if act in ("observe", "plan", "find_text"):
        return "safe"
    if act in ("act", "click_text") and bool((args or {}).get("dry_run", False)):
        return "safe"
    return "confirm"


register(Action(
    name="gui_agent",
    description=(
        "Экранный GUI-агент (UI-TARS-desktop): снимок/состояние экрана (observe), "
        "поиск элемента по тексту OCR/VLM (find_text, click_text), "
        "валидация плана кликов/ввода (plan) и безопасное выполнение с подтверждением (act)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["observe", "find_text", "click_text", "plan", "act"]},
            "steps_json": {"type": "string", "description": "JSON-массив шагов [{op, x, y, text, keys, amount}]."},
            "step_json": {"type": "string", "description": "Один JSON-шаг."},
            "dry_run": {"type": "boolean", "default": False, "description": "Пробный прогон без реального клика/ввода."},
            "question": {"type": "string", "description": "Что найти/проверить на экране при observe."},
            "target_text": {"type": "string", "description": "Текст кнопки/поля для OCR/VLM-наведения."},
        },
        "required": ["action"],
    },
    risk=_gui_risk,
    func=gui_agent,
    details_fn=lambda a: [f"GUI-агент: {a.get('action', 'observe')}"],
))
