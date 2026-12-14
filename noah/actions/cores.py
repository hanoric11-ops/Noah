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
                        for k in ("running", "ready", "enabled", "source", "pid", "uptime_s", "restart_count", "last_error"):
                            if k in snap and snap.get(k) is not None and snap.get(k) != "":
                                parts.append(f"{k}={snap.get(k)}")
                        lines.append("- " + ", ".join(parts))

                # Health report (backoff/last_ok/last_error), non-secret.
                try:
                    health = km.health_report()
                    kernels = (health or {}).get("kernels") if isinstance(health, dict) else None
                    if isinstance(kernels, dict) and kernels:
                        lines.append("")
                        lines.append("Health (manager):")
                        for name, h in kernels.items():
                            if not isinstance(h, dict):
                                continue
                            parts = [name]
                            for k in ("failures", "backoff_s", "last_ok_ts", "last_error"):
                                v = h.get(k)
                                if v is not None and v != "" and v != 0 and v != 0.0:
                                    parts.append(f"{k}={v}")
                            if len(parts) == 1:
                                parts.append("ok")
                            lines.append("- " + ", ".join(parts))
                except Exception:
                    pass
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


def cores_health(tick: bool = False) -> str:
    """Показать health-report manager'а; опционально выполнить безопасный health-tick."""
    try:
        from noah.core_kernel_runtime import get_current_kernel_manager
        km = get_current_kernel_manager()
        if km is None:
            return "Kernel manager недоступен."
        if bool(tick):
            res = km.health_tick(["supervisor", "selfdev", "usage"])
            results = (res or {}).get("results", {}) if isinstance(res, dict) else {}
            lines = ["Health tick (safe, backoff-limited):"]
            for name, r in (results.items() if isinstance(results, dict) else []):
                if not isinstance(r, dict):
                    lines.append(f"- {name}: {r}")
                    continue
                parts = [name]
                for k in ("ok", "already_running", "noop", "skipped", "backoff_s", "error", "reason"):
                    v = r.get(k)
                    if v is not None and v != "" and v is not False:
                        parts.append(f"{k}={v}")
                if len(parts) == 1:
                    parts.append("ok" if r.get("ok") else "fail")
                lines.append("- " + ", ".join(parts))
            return "\n".join(lines)
        rep = km.health_report()
        kernels = (rep or {}).get("kernels", {}) if isinstance(rep, dict) else {}
        lines = ["Health report (manager):"]
        for name, h in (kernels.items() if isinstance(kernels, dict) else []):
            if not isinstance(h, dict):
                continue
            parts = [name]
            for k in ("failures", "backoff_s", "last_attempt_ts", "last_ok_ts", "last_error"):
                v = h.get(k)
                if v is not None and v != "" and v != 0 and v != 0.0:
                    parts.append(f"{k}={v}")
            if len(parts) == 1:
                parts.append("ok")
            lines.append("- " + ", ".join(parts))
        return "\n".join(lines) if len(lines) > 1 else "Health report пуст."
    except Exception as e:
        return f"Не удалось получить health report: {e}"


register(
    Action(
        name="cores_health",
        description="Показать health-report ядер (supervisor/selfdev/usage) или выполнить безопасный health-tick (ensure_running с backoff). Owner-only.",
        parameters={
            "type": "object",
            "properties": {
                "tick": {
                    "type": "boolean",
                    "description": "Если true — выполнить безопасный health-tick (без агрессивных циклов).",
                }
            },
            "required": [],
        },
        risk="medium",
        func=cores_health,
    )
)
