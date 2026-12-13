"""Explicit registry of Noah cores.

The project is being modularized around isolated cores with clear
responsibilities. This package makes the core map visible in code:

- ``main``       — primary orchestrator (chat/actions/memory/routing)
- ``supervisor`` — security guardian (separate process, immutable policy)
- ``selfdev``    — self-development/evolution (separate process, proposal-only)
- ``remote``     — remote access/web API/mobile sync (separate process capable)

Additional cores can be added when a boundary has its own lifecycle, trust
model, or resource profile.
"""
from __future__ import annotations

from .base import CoreDescriptor
from .main import DESCRIPTOR as MAIN_CORE
from .remote import DESCRIPTOR as REMOTE_CORE
from .selfdev import DESCRIPTOR as SELFDEV_CORE
from .supervisor import DESCRIPTOR as SUPERVISOR_CORE
from .usage import DESCRIPTOR as USAGE_CORE

CORE_REGISTRY: dict[str, CoreDescriptor] = {
    MAIN_CORE.name: MAIN_CORE,
    SUPERVISOR_CORE.name: SUPERVISOR_CORE,
    SELFDEV_CORE.name: SELFDEV_CORE,
    USAGE_CORE.name: USAGE_CORE,
    REMOTE_CORE.name: REMOTE_CORE,
}


def all_cores() -> list[CoreDescriptor]:
    """Return core descriptors in stable architectural order."""
    return list(CORE_REGISTRY.values())


def get_core(name: str) -> CoreDescriptor | None:
    return CORE_REGISTRY.get(str(name or "").strip().lower())


def core_statuses(*, probe_health: bool = True) -> list[dict]:
    return [core.status(probe_health=probe_health) for core in all_cores()]


__all__ = [
    "CoreDescriptor",
    "CORE_REGISTRY",
    "MAIN_CORE",
    "SUPERVISOR_CORE",
    "SELFDEV_CORE",
    "USAGE_CORE",
    "REMOTE_CORE",
    "all_cores",
    "get_core",
    "core_statuses",
]
