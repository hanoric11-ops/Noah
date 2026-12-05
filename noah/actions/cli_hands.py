"""Действие cli_hands (Этап 3: управление приложениями в стиле cli-anything)."""
from __future__ import annotations

import json

from noah.actions import Action, register
from noah.cli_hands import CLIHands, is_safe_cli_invocation

_HANDS = CLIHands()


def cli_hands(action: str = "list_apps", app: str = "",
              args: list[str] | str = "", cwd: str = "",
              timeout: int = 20) -> str:
    """Единый CLI-адаптер для поддерживаемых утилит (без shell=True)."""
    act = str(action or "list_apps").strip().lower()
    if act == "list_apps":
        rows = _HANDS.list_apps()
        lines = [f"CLI-адаптер (профилей: {len(rows)}):"]
        for r in rows:
            mark = "OK" if r["available"] else "не найден"
            lines.append(f"- {r['app']} [{mark}]: {r['description']}")
        return "\n".join(lines)

    if act == "describe":
        d = _HANDS.describe_app(app)
        if not d:
            return f"CLI-профиль «{app}» не найден."
        return json.dumps(d, ensure_ascii=False, indent=2)

    if act == "discover":
        rows = _HANDS.discover_installed_clis()
        return json.dumps(rows, ensure_ascii=False, indent=2)

    if act == "inspect_help":
        if not app:
            return "Укажите имя CLI-приложения (app) для inspect_help."
        res = _HANDS.inspect_cli_help(app)
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "run":
        if not app:
            return "Укажите имя CLI-приложения (app)."
        try:
            to = int(timeout or 20)
        except (TypeError, ValueError):
            to = 20
        res = _HANDS.run(app, args, cwd=(cwd or None), timeout=to)
        if res.ok:
            return f"CLI {res.app} выполнен (OK, {res.elapsed_s} с):\n{res.output or '(пуст)'}"
        return f"CLI {res.app} ошибка ({res.error}):\n{res.output}".strip()

    return f"Неизвестное под-действие cli_hands: «{act}». Доступно: list_apps, describe, run."


def _cli_risk(args: dict) -> str:
    act = str((args or {}).get("action", "list_apps")).strip().lower()
    if act in ("list_apps", "describe", "discover", "inspect_help"):
        return "safe"
    if act == "run" and is_safe_cli_invocation(args.get("app", ""), args.get("args", [])):
        return "safe"
    return "confirm"


register(Action(
    name="cli_hands",
    description=(
        "CLI-управление приложениями (cli-anything): список и схемы профилей "
        "(list_apps, describe, discover, inspect_help) и безопасный запуск утилит без shell (run)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list_apps", "describe", "discover", "inspect_help", "run"]},
            "app": {"type": "string", "description": "Имя профиля (git, python, gh, ollama, ffmpeg, docker, node, npm, code)."},
            "args": {"type": "array", "items": {"type": "string"}, "description": "Список аргументов CLI."},
            "cwd": {"type": "string", "description": "Рабочий каталог (необязательно)."},
            "timeout": {"type": "integer", "default": 20},
        },
        "required": ["action"],
    },
    risk=_cli_risk,
    func=cli_hands,
    details_fn=lambda a: [f"CLI: {a.get('app', '?')} {a.get('args', [])}"],
))
