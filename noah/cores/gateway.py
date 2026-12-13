"""Messaging gateway core/service.

Responsibilities: route inbound/outbound messages across Telegram/Discord/etc.
and bridge external channels into the main core.
Runs as an in-process lifecycle service.
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.gateway import GatewayDaemon  # noqa: F401

        return {"ok": True, "importable": True}
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="gateway",
    role="messaging-gateway",
    description=(
        "Шлюз сообщений: маршрутизация Telegram/Discord/внешних каналов "
        "и мост во входящие события основного ядра (in-process сервис)."
    ),
    process_isolated=False,
    entrypoint="noah.gateway:GatewayDaemon",
    protocol="in-process Python API + external messengers",
    owns=("telegram-bridge", "discord-bridge", "inbound-routing"),
    health=_health,
)
