"""Действия Ной: адаптивный мозг (оптимизация §6).

Выбор модели по типу задачи (план §6 «Оптимизация модели»):
простые задачи → glm, сложные → qwen, код → llama3. Реализация —
в Router.routes (brains.routes в config.json). Действие
`brain_route` — просмотр/применение адаптивной ротации.
"""
from noah.actions import Action, register


def _router():
    from noah.brains import Router
    return Router()


def brain_route(task: str, apply: bool = False) -> str:
    """Адаптивный выбор модели по типу задачи (safe).

    Показывает, какая модель подошла бы для задачи (task), и
    (при apply=True) переключает локальную модель. routes из
    brains.routes: {simple: ..., complex: ..., code: ...}.
    """
    router = _router()
    sel = router.model_for_task(str(task or ""))
    lines = [f"Мозг-адаптер: задача — {sel['task']}, модель — "
             f"{sel['model'] or 'не определена'} (источник: {sel['source']})."]
    if router.routes:
        lines.append("routes: " + ", ".join(
            f"{k}→{v}" for k, v in sorted(router.routes.items())))
    if apply and sel["source"] == "routes":
        lines.append(router.route_task(str(task or "")))
    return "\n".join(lines)


def brain_info() -> str:
    """Информация о мозгах: модель, роли, routes (safe)."""
    router = _router()
    info = router.info()
    lines = [f"Мозг: локальная модель — {info['local_model'] or 'не задана'}, "
             f"чат — {info['chat_model'] or '—'}, route_mode — {info['route_mode']}."]
    if info["routes"]:
        lines.append("routes: " + ", ".join(
            f"{k}→{v}" for k, v in sorted(info["routes"].items())))
    if info["roles"]:
        lines.append("роли: " + ", ".join(
            f"{k}→{v}" for k, v in sorted(info["roles"].items())))
    return "\n".join(lines)


register(Action(
    name="brain_route",
    description="Адаптивный выбор модели мозга по типу задачи (план §6).",
    parameters={
        "type": "object",
        "properties": {
            "task": {"type": "string", "description": "Текст задачи/запроса."},
            "apply": {"type": "boolean", "description": "Переключить модель (по routes).", "default": False},
        },
        "required": ["task"],
    },
    risk="safe",
    func=brain_route,
))

register(Action(
    name="brain_info",
    description="Информация о мозге: модель, роли, адаптивные routes.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=brain_info,
))
