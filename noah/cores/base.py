"""Core contracts for Noah's modular process architecture.

Noah is split into explicit cores with narrow responsibilities. A core may run
in-process (library mode) or as an isolated OS process with a versioned IPC
contract. This module defines the lightweight descriptor used by the registry.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class CoreDescriptor:
    """Static description of a Noah core."""

    name: str
    role: str
    description: str
    process_isolated: bool
    entrypoint: str
    protocol: str = ""
    owns: tuple[str, ...] = ()
    health: Callable[[], dict[str, Any]] | None = field(default=None, repr=False)

    def status(self, *, probe_health: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "role": self.role,
            "description": self.description,
            "process_isolated": self.process_isolated,
            "entrypoint": self.entrypoint,
            "protocol": self.protocol,
            "owns": list(self.owns),
        }
        if probe_health and self.health is not None:
            try:
                payload["health"] = dict(self.health() or {})
            except Exception as exc:
                payload["health"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return payload
