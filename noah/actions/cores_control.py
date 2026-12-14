"""Действия управления жизненным циклом ядер Noah (owner-only)."""

from __future__ import annotations

from noah.actions.registry import Action, register


_ALLOWED_NAMES = ("main", "supervisor", "selfdev", "usage", "gateway", "index", "voice", "remote")
_ALLOWED_OPS = ("status", "start", "stop", "restart", "ensure_running")


def cores_control(name: str, op: str = "status") -> str:
    """Управление ядром Noah (status/start/stop/restart) через kernel manager."""
    name_n = str(name or "").strip().lower()
    op_n = str(op or "status").strip().lower()
    if name_n not in _ALLOWED_NAMES:
        return f"Неизвестное ядро: {name_n}. Доступно: {', '.join(_ALLOWED_NAMES)}"
    if op_n not in _ALLOWED_OPS:
        return f"Неизвестная операция: {op_n}. Доступно: {', '.join(_ALLOWED_OPS)}"
    try:
        from noah.core_kernel_runtime import get_current_kernel_manager

        km = get_current_kernel_manager()
        if km is None:
            return "Kernel manager недоступен (ядро не инициализировано в этом процессе)."
        res = km.control_kernel(name_n, op_n)
        ok = bool(res.get("ok")) if isinstance(res, dict) else False
        if op_n == "status":
            snap = (res or {}).get("snapshot") if isinstance(res, dict) else None
            if not isinstance(snap, dict):
                return f"Статус ядра {name_n}: недоступен."
            parts = [f"ядро={name_n}", f"op=status", f"ok={ok}"]
            for k in ("running", "pid", "pid_alive", "source", "kind", "profile", "start_failures", "restart_pending"):
                if k in snap and snap.get(k) is not None:
                    parts.append(f"{k}={snap.get(k)}")
            return "Статус ядра: " + ", ".join(parts)
        # start/stop/restart/ensure_running
        detail = []
        for k in ("op", "ok", "error", "already_running", "noop", "reason"):
            if isinstance(res, dict) and k in res and res.get(k) is not None:
                detail.append(f"{k}={res.get(k)}")
        if isinstance(res, dict) and isinstance(res.get("start"), dict):
            s = res["start"]
            detail.append(f"start.ok={s.get('ok')}")
            if s.get("error"):
                detail.append(f"start.error={s.get('error')}")
        if isinstance(res, dict) and isinstance(res.get("stop"), dict):
            s = res["stop"]
            detail.append(f"stop.ok={s.get('ok')}")
            if s.get("error"):
                detail.append(f"stop.error={s.get('error')}")
        return f"Ядро {name_n}: " + (", ".join(detail) if detail else str(res))
    except Exception as e:
        return f"Не удалось выполнить {op_n} для ядра {name_n}: {e}"


register(
    Action(
        name="cores_control",
        description="Управление lifecycle ядра Noah (status/start/stop/restart/ensure_running) для main/supervisor/selfdev/usage/gateway/index/voice/remote. Опасные операции ограничены и owner-only.",
        parameters={
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Имя ядра: main, supervisor, selfdev, usage, gateway, index, voice, remote.",
                },
                "op": {
                    "type": "string",
                    "description": "Операция: status, start, stop, restart, ensure_running.",
                },
            },
            "required": ["name"],
        },
        risk="medium",
        func=cores_control,
    )
)
