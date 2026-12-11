"""Действие skill_forge — автосоздание навыков и hot-plug плагинов."""
from __future__ import annotations

import json

from noah.actions.registry import Action, register
from noah.skill_forge import SkillForge
from noah.skills import _registry, reload_registry


def skill_forge(
    action: str = "list_custom",
    name: str = "",
    goal: str = "",
    steps: list[str] | str = "",
    description: str = "",
    rules: list[str] | str = "",
    path: str = "",
    enabled: bool = True,
) -> str:
    """Создать, подключить (hot-plug) или настроить навыки/плагины SKILL.md."""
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

    if act == "suggest":
        ok, draft, err = forge.suggest_from_session(steps or [goal], name_hint=name)
        if not ok or draft is None:
            return f"Авто-предложение навыка: {err}"
        return draft.markdown

    if act == "save":
        ok, _path, msg = forge.save_skill(name, goal, steps, description=description, rules=rules)
        return msg if ok else f"Ошибка сохранения навыка: {msg}"

    if act == "plugins":
        items = _registry().list_plugins()
        return json.dumps(items, ensure_ascii=False, indent=2)

    if act == "reload":
        reg = reload_registry()
        return f"Реестр навыков и плагинов горячо перезагружен (активных навыков: {len(reg.list_skills())})."

    if act == "install":
        ok, msg = _registry().install_plugin(path)
        return msg if ok else f"Ошибка установки плагина: {msg}"

    if act == "toggle":
        ok, msg = _registry().set_enabled(name, bool(enabled))
        return msg if ok else f"Ошибка переключения: {msg}"

    if act == "remove":
        ok, msg = _registry().uninstall_plugin(name)
        return msg if ok else f"Ошибка удаления: {msg}"

    if act == "find":
        from noah.skill_finder import find_skills_for_task
        task_q = str(goal or description or name or "").strip()
        return json.dumps(find_skills_for_task(task_q), ensure_ascii=False, indent=2)

    if act == "find_and_install":
        from noah.skill_finder import find_and_install_skill
        task_q = str(goal or description or name or "").strip()
        return json.dumps(find_and_install_skill(task_q), ensure_ascii=False, indent=2)

    return (
        f"Неизвестное под-действие skill_forge: «{act}». "
        "Доступно: list_custom, draft, suggest, save, plugins, reload, install, toggle, remove, find, find_and_install."
    )


def _forge_risk(args: dict) -> str:
    act = str((args or {}).get("action", "list_custom")).strip().lower()
    if act in ("list_custom", "draft", "suggest", "plugins", "reload", "find"):
        return "safe"
    return "confirm"


register(Action(
    name="skill_forge",
    description=(
        "Автосоздание, подбор под задачу (find / find_and_install) и hot-plug управление "
        "навыками/плагинами SKILL.md (без перезапуска): "
        "list_custom, draft, suggest, save, plugins, reload, install, toggle, remove, find, find_and_install."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list_custom", "draft", "suggest", "save", "plugins", "reload", "install", "toggle", "remove", "find", "find_and_install"]},
            "name": {"type": "string", "description": "Имя навыка/плагина в kebab-case."},
            "goal": {"type": "string", "description": "Назначение и сценарий навыка или описание задачи для find/find_and_install."},
            "steps": {"type": "array", "items": {"type": "string"}, "description": "Пошаговый алгоритм выполнения."},
            "description": {"type": "string", "description": "Краткое описание для frontmatter."},
            "rules": {"type": "array", "items": {"type": "string"}, "description": "Правила безопасности и ограничения."},
            "path": {"type": "string", "description": "Путь к локальной папке плагина/навыка (для install)."},
            "enabled": {"type": "boolean", "description": "Включить (true) или отключить (false) для toggle.", "default": True},
        },
        "required": ["action"],
    },
    risk=_forge_risk,
    func=skill_forge,
    details_fn=lambda a: [f"Навык/плагин: {a.get('name') or a.get('path') or '?'} ({a.get('action', 'draft')})"],
))
