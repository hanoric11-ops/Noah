"""Remote access core.

Responsibilities: web/mobile remote panel, OpenAI-compatible local API,
PC<->phone sync, file sharing, and relay tunnel integration.
Can run as a separate process (``python -m noah.remote``).
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.remote import RemoteServer, DEFAULT_PORT  # noqa: F401

        return {"ok": True, "importable": True, "default_port": DEFAULT_PORT}
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="remote",
    role="remote-access",
    description=(
        "Ядро удалённого доступа: веб-пульт, мобильная синхронизация, "
        "OpenAI-совместимый API и туннель VPS-релея."
    ),
    process_isolated=True,
    entrypoint="noah.remote:main",
    protocol="HTTP/WebSocket + relay tunnel",
    owns=("web-ui", "sync", "file-share", "openai-api", "relay"),
    health=_health,
)
