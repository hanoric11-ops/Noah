"""Self-development core.

Responsibilities: profile-scoped self-analysis/evolution cycles, proposal
generation and review orchestration in an isolated worker process.
Runs as a separate OS process (``python -m noah.selfdev_evolution_worker``).
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient  # noqa: F401
        from noah.selfdev_evolution_protocol import (
            EVOLUTION_PROTOCOL,
            EVOLUTION_PROTOCOL_VERSION,
        )

        return {
            "ok": True,
            "importable": True,
            "protocol": EVOLUTION_PROTOCOL,
            "protocol_version": EVOLUTION_PROTOCOL_VERSION,
        }
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="selfdev",
    role="self-development",
    description=(
        "Ядро саморазвития: изолированный процесс EvolutionEngine для анализа, "
        "плановых циклов и предложений по улучшению (без автоприменения патчей в живой код)."
    ),
    process_isolated=True,
    entrypoint="noah.selfdev_evolution_worker:main",
    protocol="noah.selfdev.evolution:v1 (bounded JSONL stdio)",
    owns=("evolution", "self-analysis", "proposals", "usage-pattern-review"),
    health=_health,
)
