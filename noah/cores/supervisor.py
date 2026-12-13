"""Supervisor/guardian core.

Responsibilities: immutable security policy enforcement, allowlist/DLP guards,
process/network observation, and isolated IPC control surface.
Runs as a separate OS process (``python -m noah.supervisor_worker``).
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.supervisor import Supervisor  # noqa: F401
        from noah.supervisor_worker import IPC_PROTOCOL, IPC_PROTOCOL_VERSION

        return {
            "ok": True,
            "importable": True,
            "protocol": IPC_PROTOCOL,
            "protocol_version": IPC_PROTOCOL_VERSION,
        }
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="supervisor",
    role="guardian",
    description=(
        "Надзиратель: изолированный процесс безопасности с HMAC IPC, "
        "неизменяемой политикой, DLP и контролем сетевых/файловых рисков."
    ),
    process_isolated=True,
    entrypoint="noah.supervisor_worker:main",
    protocol="noah.supervisor:v1 (HMAC JSON over localhost TCP)",
    owns=("allowlist", "dlp", "process-watch", "security-audit"),
    health=_health,
)
