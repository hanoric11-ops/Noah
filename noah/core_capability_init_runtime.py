"""System-skill and action capabilities for ``NoahCore``."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def initialize_skills(
    core: Any,
    *,
    skill_registry_factory: Callable[..., Any] | None,
    journal_log_fn: Callable[..., Any],
) -> None:
    """Create the optional system-skill registry, logging isolated failures."""
    self = core
    self._skills = None
    if skill_registry_factory is not None:
        try:
            self._skills = skill_registry_factory()
        except Exception as exc:
            if self._journal_file:
                journal_log_fn(
                    "ядро",
                    "skills_init_error",
                    detail=f"{type(exc).__name__}: {exc}",
                    level="e",
                )
            self._skills = None


def initialize_action_registry(
    core: Any,
    *,
    journal_log_fn: Callable[..., Any],
) -> None:
    """Attach the lazy built-in action executor and its model tool schemas."""
    self = core
    self._action_execute = None
    self._tools_schema = []
    try:
        from noah.actions import execute as action_execute
        from noah.actions import get_tools_schema
        self._action_execute = self._track_action_usage(action_execute)
        self._tools_schema = get_tools_schema()
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "actions_registry_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )


def skills_context(
    core: Any,
    text: str,
    *,
    skill_registry_factory: Callable[..., Any] | None,
) -> str | None:
    """Build the optional system-skill context block when skills are enabled."""
    self = core
    if skill_registry_factory is None or self._skills is None:
        return None
    try:
        return self._skills.context_block(text)
    except Exception:
        return None


def action_registry_entries() -> list:
    """Return registered actions for bus and confirmation-list adapters."""
    try:
        from noah.actions import REGISTRY
        return list(REGISTRY.values())
    except Exception:
        return []
