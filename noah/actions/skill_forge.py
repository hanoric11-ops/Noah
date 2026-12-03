"""Действие skill_forge (Этап 3: автосоздание навыков в стиле hermes-agent)."""
from __future__ import annotations

import json

from noah.actions import Action, register
from noah.skill_forge import SkillForge


def skill_forge(
    action: str = "list_custom",
    name: str = "",
    goal: str = "",
    steps: list[str] | str = "",
    description: str = "",
    rules: list[str] | str = "",
) -> str:
    """Создать, просмотреть или перечислить пользовательские навыки SKILL.md."""
    act = str(action or "list_custom").strip().lower()
    forge = SkillForge()

    if act == "list_custom":
        items = forge.list_custom()
        if not items:
            return "Пользовательских навыков в data/skills пока нет."
        return json.dumps(items, ensure_ascii=False, indent=2)

    if act == "draft":
        ok, draft, err = forge.build_draft(name, goal, steps, description=description, rules=rules)
        if not ok or draft is None:
            return f"Не удалось собрать черновик навыка: {err}"
        return draft.markdown

    if act == "save":
        ok, _path, msg = forge.save_skill(name, goal, steps, description=description, rules=rules)
        return msg if ok else f"Ошибка сохранения навыка: {msg}"

    return f"Неизвестное под-действие skill_forge: «{act}». Доступно: list_custom, draft, save."


def _forge_risk(args: dict) -> str:
    act = str((args or {}).get("action", "list_custom")).strip().lower()
    if act in ("list_custom", "draft"):
        return "safe"
    return "confirm"


register(Action(
    name="skill_forge",
    description=(
        "Автосоздание и управление пользовательскими навыками SKILL.md (hermes-agent): "
        "черновик (draft), сохранение в data/skills/ с перезагрузкой реестра (save) и список (list_custom)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list_custom", "draft", "save"]},
            "name": {"type": "string", "description": "Имя навыка в kebab-case (латиница/дефисы)."},
            "goal": {"type": "string", "description": "Назначение и сценарий навыка."},
            "steps": {"type": "array", "items": {"type": "string"}, "description": "Пошаговый алгоритм выполнения."},
            "description": {"type": "string", "description": "Краткое описание для frontmatter."},
            "rules": {"type": "array", "items": {"type": "string"}, "description": "Правила безопасности и ограничения."},
        },
        "required": ["action"],
    },
    risk=_forge_risk,
    func=skill_forge,
    details_fn=lambda a: [f"Навык: {a.get('name', '?')} ({a.get('action', 'draft')})"],
))
