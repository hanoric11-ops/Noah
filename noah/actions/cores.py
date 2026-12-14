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
        lines = [f"Ядер: {len(items)} ({names})", "", cores_report_text(probe_health=probe)]

        # Add live component snapshots (non-secret, best-effort).
        try:
            from noah.core_kernel_runtime import get_current_kernel_manager
            km = get_current_kernel_manager()
            if km is not None:
                comps = km.component_snapshots()
                if comps:
                    lines.append("")
                    lines.append(f"Компоненты: {len(comps)} ({', '.join(comps.keys())})")
                    for name, snap in comps.items():
                        parts = [name]
                        for k in ("running", "ready", "enabled", "source", "pid"):
                            if k in snap and snap.get(k) is not None:
                                parts.append(f"{k}={snap.get(k)}")
                        lines.append("- " + ", ".join(parts))
        except Exception:
            pass
        return "\n".join(lines)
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
