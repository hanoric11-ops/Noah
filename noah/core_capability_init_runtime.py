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
    self._action_execute_confirmed = None
    self._tools_schema = []
    try:
        from noah.actions import execute as action_execute
        from noah.actions import get_tools_schema
        self._action_execute = self._track_action_usage(action_execute)
        self._action_execute_confirmed = getattr(
            self._action_execute, "execute_confirmed", None,
        )
        if not callable(self._action_execute_confirmed):
            self._action_execute_confirmed = lambda name, args: action_execute(
                name, args, confirmed=True,
            )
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


def quick_run(core: Any, name: str, args: dict | None = None) -> dict:
    """Execute a quick action after applying its configured permission risk."""
    self = core
    act_args = dict(args or {})
    try:
        from noah.actions import effective_risk, execute as execute_action
        risk = effective_risk(str(name), act_args, self._config)
        if risk == "deny":
            return {
                "ok": False,
                "action": str(name),
                "args": act_args,
                "quick": True,
                "result": f"Действие «{name}» запрещено настройками разрешений.",
            }
        confirmed = False
        if risk == "confirm":
            requester = getattr(self, "_request_confirm_via_bus", None)
            approved = requester(str(name), act_args) if callable(requester) else None
            if approved is not True:
                message = (
                    f"Пользователь отклонил действие «{name}»."
                    if approved is False
                    else f"Действие «{name}» не выполнено: требуется отдельное подтверждение пользователя."
                )
                return {
                    "ok": False,
                    "action": str(name),
                    "args": act_args,
                    "quick": True,
                    "result": message,
                }
            confirmed = True

        try:
            from noah.actions import REGISTRY
            protected = bool(getattr(REGISTRY.get(str(name)), "enforce_authorization", False))
        except Exception:
            protected = False
        if confirmed and protected:
            authorized_executor = getattr(self, "_action_execute_confirmed", None)
            result = (
                authorized_executor(str(name), act_args)
                if callable(authorized_executor)
                else execute_action(str(name), act_args, confirmed=True)
            )
        else:
            result = execute_action(str(name), act_args)
        result_text = str(result)
        lowered_result = result_text.lower()
        ok = not (
            result_text.startswith((
                "Неизвестное действие", "Ошибка выполнения", "Неверные параметры",
                "Не удалось ", "Ошибка:", "Пути «",
            ))
            or "не найдена:" in lowered_result
            or "не установлен" in lowered_result
        )
        # Typed OS inventories already cap row counts and field lengths. Keep
        # their bounded JSON intact for the UI instead of cutting it mid-string;
        # the legacy 300-character cap remains for all other quick actions.
        result_limit = (
            64_000
            if str(name) == "os_control" and act_args.get("phase") == "inspect"
            else 300
        )
        return {
            "ok": ok,
            "action": str(name),
            "args": act_args,
            "quick": True,
            "result": result_text[:result_limit],
        }
    except Exception as exc:
        return {
            "ok": False,
            "action": str(name),
            "args": act_args,
            "quick": True,
            "result": f"Ошибка: {exc}",
        }
