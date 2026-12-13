"""Usage-patterns core.

Responsibilities: opt-in aggregation of Noah function usage and foreground app
activity into local daily buckets (no raw content/arguments/windows/URLs).
Runs as a separate OS process (``python -m noah.selfdev_worker``).
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.selfdev_core import SelfDevCoreClient  # noqa: F401
        from noah.selfdev_protocol import PROTOCOL, PROTOCOL_VERSION

        return {
            "ok": True,
            "importable": True,
            "protocol": PROTOCOL,
            "protocol_version": PROTOCOL_VERSION,
        }
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="usage",
    role="usage-patterns",
    description=(
        "Ядро паттернов использования: изолированный процесс для opt-in сбора "
        "агрегатов использования функций Ноя и активных приложений (без контента)."
    ),
    process_isolated=True,
    entrypoint="noah.selfdev_worker:main",
    protocol="noah.selfdev:v1 (bounded JSONL stdio)",
    owns=("usage-aggregates", "app-activity", "retention"),
    health=_health,
)
