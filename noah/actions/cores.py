"""Действия статуса ядер Noah (модульный реестр)."""

from __future__ import annotations

from noah.actions.registry import Action, register


def cores_status(probe: bool = False) -> str:
    """Вернуть человекочитаемый статус зарегистрированных ядер Noah."""
    try:
        from noah.cores import core_statuses, cores_report_text

        probe = bool(probe)
        items = core_statuses(probe_health=probe)
        names = ", ".join(str(item.get("name") or "?") for item in items)
        return f"Ядер: {len(items)} ({names})\n\n{cores_report_text(probe_health=probe)}"
    except Exception as e:
        return f"Не удалось получить статус ядер: {e}"


register(
    Action(
        name="cores_status",
        description="Показать статус и состав модульных ядер Noah (main/supervisor/selfdev/usage/remote/index/voice). Можно запросить probe-проверку импортируемости.",
        parameters={
            "type": "object",
            "properties": {
                "probe": {
                    "type": "boolean",
                    "description": "Выполнить лёгкую health-проверку (import probe) для каждого ядра.",
                }
            },
            "required": [],
        },
        risk="safe",
        func=cores_status,
    )
)
