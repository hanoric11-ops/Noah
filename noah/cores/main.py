"""Main Noah core (user-facing orchestrator).

Responsibilities: dialog/session orchestration, action dispatch, memory/profile
context, routing to model backends, and coordination of optional cores.
Runs as the primary service process (``python -m noah.core``) in source mode.
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    # Main core health is reported by the running instance; this static probe
    # only confirms the entry module is importable.
    try:
        from noah.core import NoahCore  # noqa: F401

        return {"ok": True, "importable": True}
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="main",
    role="orchestrator",
    description=(
        "Основное ядро Ноя: чат, память, действия, маршрутизация моделей "
        "и координация пользовательских сценариев."
    ),
    process_isolated=True,
    entrypoint="noah.core:main",
    protocol="ws-bus+internal",
    owns=("chat", "memory", "actions", "profiles", "routing", "ui-state"),
    health=_health,
)
