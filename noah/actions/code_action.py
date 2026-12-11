"""Действие code_action: выполнение изолированного Python-кода поверх песочницы."""
from __future__ import annotations

import json

from noah.actions.registry import Action, register
from noah.code_action import CodeActionExecutor

_EXECUTOR = CodeActionExecutor()


def code_action(action: str = "validate", code: str = "",
                context_json: str = "", timeout: int = 15) -> str:
    """Проверка по AST (safe) и запуск безопасного Python-скрипта в песочнице (confirm)."""
    act = str(action or "validate").strip().lower()
    if act == "validate":
        res = _EXECUTOR.validate(code)
        if res.ok:
            return "Code-as-action: AST-проверка пройдена (код безопасен для запуска в песочнице)."
        return "Code-as-action отклонён: " + res.error

    if act == "run":
        ctx = {}
        if str(context_json or "").strip():
            try:
                ctx = json.loads(str(context_json))
            except Exception as exc:
                return f"Code-as-action: некорректный context_json ({exc})."
        try:
            to = int(timeout or 15)
        except (TypeError, ValueError):
            to = 15
        res = _EXECUTOR.run(code, context=ctx, timeout=to)
        if res.ok:
            return f"Code-as-action выполнен (OK, {res.elapsed_s} с):\n{res.output}"
        return f"Code-as-action ошибка ({res.elapsed_s} с):\n{res.error}"

    return f"Неизвестное под-действие code_action: «{act}». Доступно: validate, run."


def _code_action_risk(args: dict) -> str:
    act = str((args or {}).get("action", "validate")).strip().lower()
    return "confirm" if act == "run" else "safe"


register(Action(
    name="code_action",
    description=(
        "Code-as-action: AST-проверка и запуск короткого Python-скрипта для вычислений "
        "и обработки данных в изолированной песочнице (run требует подтверждения)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["validate", "run"],
                "description": "validate — только AST-проверка (safe), run — выполнить в песочнице (confirm).",
            },
            "code": {"type": "string", "description": "Python-код (доступна переменная NOAH_CONTEXT)."},
            "context_json": {"type": "string", "description": "Необязательный JSON с входными данными."},
            "timeout": {"type": "integer", "description": "Тайм-аут выполнения (1–60 с).", "default": 15},
        },
        "required": ["action", "code"],
    },
    risk=_code_action_risk,
    func=code_action,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'validate')}", f"Код: {str(a.get('code', ''))[:200]}"],
))
