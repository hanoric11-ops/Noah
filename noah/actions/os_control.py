"""Typed, preview-first gateway for narrowly scoped operating-system changes.

The first write operation is a reversible, per-user appearance preference;
read-only application and service inventories and selected built-in protection
status are also available. This module has
no arbitrary command/shell interface: each OS capability enters the catalog
with its own typed parameters, adapter, risk classification, and audit behavior.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Protocol

from noah import atomic_io
from noah.actions.registry import Action, register, runtime_authorized
from . import system_os


class OSOperationError(ValueError):
    """A typed operation is invalid, unavailable, or no longer applicable."""


@dataclass(frozen=True)
class OSOperationSpec:
    operation_id: str
    title: str
    category: str
    scope: str
    risk: str
    reversible: bool
    platforms: tuple[str, ...]
    required_privilege: str
    read_only: bool = False


@dataclass(frozen=True)
class ThemeParameters:
    theme: str


@dataclass(frozen=True)
class ApplicationInventoryParameters:
    limit: int | None = None


@dataclass(frozen=True)
class ServiceInventoryParameters:
    limit: int | None = None


@dataclass(frozen=True)
class OperationPlan:
    plan_id: str
    operation_id: str
    title: str
    category: str
    scope: str
    risk: str
    reversible: bool
    platform: str
    required_privilege: str
    before: dict[str, str]
    after: dict[str, str]


class ThemeAdapter(Protocol):
    """Platform port for the reversible user-theme operation."""

    platform_id: str

    def read_theme(self) -> str: ...

    def set_theme(self, theme: str) -> dict: ...


class ApplicationInventoryAdapter(Protocol):
    """Read-only platform port returning installed app display records."""

    platform_id: str
    coverage: str

    def list_applications(self, limit: int | None = None) -> list[dict]: ...


class SecurityStatusAdapter(Protocol):
    """Read-only platform port exposing a small allowlisted protection status."""

    platform_id: str
    coverage: str

    def read_status(self) -> list[dict]: ...


class ServiceInventoryAdapter(Protocol):
    """Read-only platform port returning service names and coarse states."""

    platform_id: str
    coverage: str

    def list_services(self, limit: int | None = None) -> list[dict]: ...


@dataclass(frozen=True)
class _SystemThemeAdapter:
    platform_id: str

    def read_theme(self) -> str:
        state = system_os.read_os_state()
        theme = str((state or {}).get("theme") or "").strip().lower()
        if theme not in ("dark", "light"):
            raise OSOperationError("Текущую тему ОС нельзя достоверно прочитать; изменение остановлено.")
        return theme

    def set_theme(self, theme: str) -> dict:
        return system_os._apply_theme_os(theme)


@dataclass(frozen=True)
class _SystemApplicationInventoryAdapter:
    platform_id: str
    coverage: str

    def list_applications(self, limit: int | None = None) -> list[dict]:
        return system_os.collect_installed_apps(limit=limit)


@dataclass(frozen=True)
class _SystemSecurityStatusAdapter:
    platform_id: str
    coverage: str

    def read_status(self) -> list[dict]:
        return system_os.collect_protection_status()


@dataclass(frozen=True)
class _SystemServiceInventoryAdapter:
    platform_id: str
    coverage: str

    def list_services(self, limit: int | None = None) -> list[dict]:
        return system_os.collect_services(limit=limit)


_APPLY_LOCK = threading.RLock()


OPERATIONS: dict[str, OSOperationSpec] = {
    "user.display.theme": OSOperationSpec(
        operation_id="user.display.theme",
        title="Изменить тему интерфейса текущего пользователя",
        category="user_preferences",
        scope="current_user",
        risk="low",
        reversible=True,
        platforms=("windows_current_user", "gnome_current_user"),
        required_privilege="current_user; no elevation",
    ),
    "system.applications.inventory": OSOperationSpec(
        operation_id="system.applications.inventory",
        title="Посмотреть список установленных приложений",
        category="applications",
        scope="machine_and_current_user_read",
        risk="confirm",
        reversible=False,
        platforms=("windows_registry_read", "linux_desktop_entries"),
        required_privilege="current_user; no elevation",
        read_only=True,
    ),
    "system.security.protection_status": OSOperationSpec(
        operation_id="system.security.protection_status",
        title="Проверить состояние встроенных средств защиты ОС",
        category="security",
        scope="machine_protection_status_read",
        risk="confirm",
        reversible=False,
        platforms=("windows_builtin_protection_read", "linux_firewall_controllers_read"),
        required_privilege="current_user; read-only, no elevation",
        read_only=True,
    ),
    "system.services.inventory": OSOperationSpec(
        operation_id="system.services.inventory",
        title="Посмотреть перечень служб ОС",
        category="system_services",
        scope="machine_services_inventory_read",
        risk="confirm",
        reversible=False,
        platforms=("windows_service_inventory_read", "linux_systemd_services_read"),
        required_privilege="current_user; read-only, no elevation",
        read_only=True,
    ),
}


def get_theme_adapter() -> ThemeAdapter | None:
    """Resolve only a supported native user-session backend; never shell out freely."""
    if os.name == "nt":
        return _SystemThemeAdapter("windows_current_user")
    if sys.platform.startswith("linux") and system_os._trusted_linux_command("gsettings"):
        return _SystemThemeAdapter("gnome_current_user")
    return None


def get_application_inventory_adapter() -> ApplicationInventoryAdapter | None:
    """Resolve read-only inventory sources; do not invoke package managers."""
    if os.name == "nt":
        return _SystemApplicationInventoryAdapter(
            "windows_registry_read", "Windows Uninstall registry keys"
        )
    if sys.platform.startswith("linux"):
        return _SystemApplicationInventoryAdapter(
            "linux_desktop_entries", "system and current-user .desktop launchers"
        )
    return None


def get_security_status_adapter() -> SecurityStatusAdapter | None:
    """Resolve only fixed, read-only queries for selected built-in protections."""
    if os.name == "nt":
        return _SystemSecurityStatusAdapter(
            "windows_builtin_protection_read",
            "Microsoft Defender Antivirus and Windows Defender Firewall profiles; third-party products are not inspected",
        )
    if sys.platform.startswith("linux"):
        return _SystemSecurityStatusAdapter(
            "linux_firewall_controllers_read",
            "UFW and firewalld controller status only; nftables/iptables rules and antivirus packages are not inspected",
        )
    return None


def get_service_inventory_adapter() -> ServiceInventoryAdapter | None:
    """Resolve read-only Windows SCM or trusted systemd inventory providers."""
    if os.name == "nt":
        return _SystemServiceInventoryAdapter(
            "windows_service_inventory_read",
            "Windows Service Control Manager names and coarse states only",
        )
    if sys.platform.startswith("linux") and system_os._trusted_linux_command("systemctl"):
        return _SystemServiceInventoryAdapter(
            "linux_systemd_services_read",
            "Loaded systemd service unit names and coarse active states only",
        )
    return None


def _parse_parameters(operation_id: str, value: object) -> ThemeParameters:
    if operation_id != "user.display.theme":
        raise OSOperationError(f"Операция «{operation_id[:80]}» не зарегистрирована.")
    if not isinstance(value, dict):
        raise OSOperationError("parameters должен быть объектом с точной схемой операции.")
    if set(value) != {"theme"}:
        raise OSOperationError("Для user.display.theme разрешён только параметр theme.")
    theme = value.get("theme")
    if not isinstance(theme, str) or theme not in ("dark", "light"):
        raise OSOperationError("theme должен быть строго 'dark' или 'light'.")
    return ThemeParameters(theme=theme)


def _parse_inventory_parameters(value: object) -> ApplicationInventoryParameters:
    if not isinstance(value, dict) or set(value) - {"limit"}:
        raise OSOperationError("Для inventory разрешён только необязательный целочисленный параметр limit.")
    limit = value.get("limit")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise OSOperationError("limit должен быть положительным целым числом; без limit выводятся все записи.")
    return ApplicationInventoryParameters(limit=limit)


def _parse_service_inventory_parameters(value: object) -> ServiceInventoryParameters:
    if not isinstance(value, dict) or set(value) - {"limit"}:
        raise OSOperationError("Для services inventory разрешён только необязательный параметр limit.")
    limit = value.get("limit")
    if limit is not None and (type(limit) is not int or limit < 1):
        raise OSOperationError("limit служб должен быть положительным целым числом; без limit выводятся все записи.")
    return ServiceInventoryParameters(limit=limit)


def _parse_security_status_parameters(value: object) -> dict:
    if not isinstance(value, dict) or value:
        raise OSOperationError("Для проверки средств защиты параметры должны быть пустым объектом.")
    return {}


def _canonical_plan_payload(
    spec: OSOperationSpec,
    params: ThemeParameters,
    platform_id: str,
    before_theme: str,
) -> dict:
    return {
        "operation_id": spec.operation_id,
        "parameters": asdict(params),
        "platform": platform_id,
        "before": {"theme": before_theme},
        "after": {"theme": params.theme},
    }


def build_plan(operation_id: str, parameters: object) -> OperationPlan:
    """Read current state and return a stable digest-bound preview, without writes."""
    spec = OPERATIONS.get(str(operation_id or ""))
    if spec is None:
        raise OSOperationError(f"Операция «{str(operation_id or '')[:80]}» не зарегистрирована.")
    if spec.read_only:
        raise OSOperationError("Для read-only операции используйте phase='inspect'.")
    params = _parse_parameters(spec.operation_id, parameters)
    adapter = get_theme_adapter()
    if adapter is None:
        raise OSOperationError("Для этой платформы пока нет поддерживаемого адаптера темы.")
    if adapter.platform_id not in spec.platforms:
        raise OSOperationError("Операция не разрешена для выбранного платформенного адаптера.")
    before_theme = adapter.read_theme()
    payload = _canonical_plan_payload(spec, params, adapter.platform_id, before_theme)
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]
    return OperationPlan(
        plan_id=f"osplan_{digest}",
        operation_id=spec.operation_id,
        title=spec.title,
        category=spec.category,
        scope=spec.scope,
        risk=spec.risk,
        reversible=spec.reversible,
        platform=adapter.platform_id,
        required_privilege=spec.required_privilege,
        before={"theme": before_theme},
        after={"theme": params.theme},
    )


def _is_auto_allowlistable(spec: OSOperationSpec) -> bool:
    """A single source of truth for operations eligible for user-configured autonomy."""
    return bool(
        spec.risk == "low"
        and spec.reversible
        and spec.scope == "current_user"
        and spec.required_privilege == "current_user; no elevation"
        and not spec.read_only
    )


def auto_allowlist_options() -> tuple[OSOperationSpec, ...]:
    """Return only narrowly scoped, reversible, non-privileged operations for UI."""
    return tuple(spec for spec in OPERATIONS.values() if _is_auto_allowlistable(spec))


def configure_autonomy_policy(
    cfg: dict | None,
    mode: object,
    selected_operation_ids: object,
) -> dict:
    """Copy config while restricting autonomy settings to catalogue-approved IDs."""
    result = dict(cfg) if isinstance(cfg, dict) else {}
    raw_os_cfg = result.get("os_control")
    os_cfg = dict(raw_os_cfg) if isinstance(raw_os_cfg, dict) else {}
    mode_value = str(mode or "").strip().lower()
    if mode_value not in {"bounded", "confirm_only"}:
        mode_value = "confirm_only"
    selected_values = (
        selected_operation_ids
        if isinstance(selected_operation_ids, (list, tuple, set))
        else ()
    )
    allowed_ids = {spec.operation_id for spec in auto_allowlist_options()}
    allowlist = sorted({
        operation_id.strip()
        for operation_id in selected_values
        if isinstance(operation_id, str) and operation_id.strip() in allowed_ids
    })
    os_cfg["autonomy_mode"] = mode_value
    os_cfg["auto_allowlist"] = allowlist
    result["os_control"] = os_cfg
    return result


def _auto_allowed(spec: OSOperationSpec, cfg: dict | None) -> bool:
    """Only an explicit low-risk reversible operation ID can use bounded auto mode."""
    if not _is_auto_allowlistable(spec):
        return False
    policy = cfg if isinstance(cfg, dict) else {}
    os_cfg = policy.get("os_control") or {}
    if not isinstance(os_cfg, dict):
        return False
    if str(os_cfg.get("autonomy_mode") or "bounded").strip().lower() != "bounded":
        return False
    allowlist = os_cfg.get("auto_allowlist") or []
    return (
        isinstance(allowlist, (list, tuple, set))
        and spec.operation_id in {str(item).strip() for item in allowlist}
    )


def os_operation_risk(args: dict | None, cfg: dict | None) -> str:
    """Config-aware risk policy; malformed requests always fail closed to confirmation."""
    request = args if isinstance(args, dict) else {}
    phase = str(request.get("phase") or "").strip().lower()
    if phase == "preview":
        return "safe"
    if phase == "inspect":
        spec = OPERATIONS.get(str(request.get("operation_id") or ""))
        if spec is None or not spec.read_only:
            return "confirm"
        return "confirm" if spec.risk == "confirm" else "safe"
    if phase != "apply":
        return "confirm"
    spec = OPERATIONS.get(str(request.get("operation_id") or ""))
    if spec is not None and _auto_allowed(spec, cfg):
        return "safe"
    return "confirm"


def _load_config() -> dict:
    try:
        from noah.config import load
        cfg = load()
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        # Missing/unreadable policy must never grant automatic execution.
        return {}


def _audit(event: str, operation_id: str, result: str, plan_id: str = "") -> None:
    """Write privacy-minimal OS-operation audit entries to Noah's durable journal."""
    detail = (
        f"operation={str(operation_id or 'unknown')[:80]}; "
        f"result={str(result or 'unknown')[:40]}"
    )
    if plan_id:
        detail += f"; plan={str(plan_id)[:40]}"
    try:
        from noah.journal import log
        log("операционная система", str(event)[:80], detail=detail)
    except Exception:
        pass


def _plan_dict(plan: OperationPlan) -> dict:
    return asdict(plan)


def _json_result(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _make_operation_backup(plan: OperationPlan) -> str:
    """Persist the minimum pre-change value in the existing OS backup catalog."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", plan.operation_id)[:48]
    filename = f"os_typed_{stamp}_{safe_id}.json"
    target = system_os.os_backups_dir() / filename
    payload = {
        "name": filename,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tag": f"typed:{plan.operation_id}",
        "state": dict(plan.before),
        "reg_files": [],
        "operation": {
            "operation_id": plan.operation_id,
            "plan_id": plan.plan_id,
            "platform": plan.platform,
            "scope": plan.scope,
        },
    }
    atomic_io.atomic_write_json(target, payload)
    return filename


def _restore_theme(adapter: ThemeAdapter, theme: str) -> bool:
    try:
        result = adapter.set_theme(theme)
        return bool(
            isinstance(result, dict)
            and result.get("ok")
            and adapter.read_theme() == theme
        )
    except Exception:
        return False


def _clean_inventory_value(value: object, max_chars: int | None = None) -> str:
    text = "".join(char for char in str(value or "") if char.isprintable()).strip()
    return text if max_chars is None else text[:max_chars]


_ALLOWED_PROTECTION_COMPONENTS = frozenset({
    "Windows Defender Firewall",
    "Windows Defender Firewall / Domain",
    "Windows Defender Firewall / Private",
    "Windows Defender Firewall / Public",
    "Microsoft Defender Antivirus",
    "UFW",
    "firewalld",
})
_ALLOWED_PROTECTION_STATES = frozenset({"enabled", "disabled", "unknown", "not_detected"})


def _inspect_protection_status(parameters: object, spec: OSOperationSpec) -> str:
    """Expose only known component names and coarse status labels."""
    try:
        _parse_security_status_parameters(parameters)
        adapter = get_security_status_adapter()
        if adapter is None or adapter.platform_id not in spec.platforms:
            raise OSOperationError("Для этой платформы нет адаптера статуса средств защиты.")
        raw_rows = adapter.read_status()
        if not isinstance(raw_rows, list):
            raise OSOperationError("Адаптер статуса защиты вернул некорректный формат.")
    except Exception as exc:
        _audit("os_protection_status_failed", spec.operation_id, type(exc).__name__)
        error = (
            str(exc)[:200]
            if isinstance(exc, OSOperationError)
            else "Не удалось безопасно получить статусы средств защиты ОС."
        )
        return _json_result({
            "ok": False,
            "phase": "inspect",
            "error": error,
        })

    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in raw_rows[:12]:
        if not isinstance(row, dict):
            continue
        component = _clean_inventory_value(row.get("component"), 100)
        if component not in _ALLOWED_PROTECTION_COMPONENTS or component.casefold() in seen:
            continue
        seen.add(component.casefold())
        state = row.get("state")
        item = {
            "component": component,
            "state": state if isinstance(state, str) and state in _ALLOWED_PROTECTION_STATES else "unknown",
        }
        realtime = row.get("realtime_protection")
        if component == "Microsoft Defender Antivirus":
            item["realtime_protection"] = (
                realtime if isinstance(realtime, str) and realtime in _ALLOWED_PROTECTION_STATES
                else "unknown"
            )
        rows.append(item)
    if not rows:
        _audit("os_protection_status_failed", spec.operation_id, "no_allowlisted_rows")
        return _json_result({
            "ok": False,
            "phase": "inspect",
            "error": "Адаптер не вернул ни одного поддерживаемого статуса защиты.",
        })

    _audit("os_protection_status_completed", spec.operation_id, f"components={len(rows)}")
    return _json_result({
        "ok": True,
        "phase": "inspect",
        "operation_id": spec.operation_id,
        "platform": adapter.platform_id,
        "coverage": _clean_inventory_value(adapter.coverage, 240),
        "shown": len(rows),
        "protections": rows,
        "privacy_note": "Возвращаются только названия проверяемых компонентов и их общие статусы; правила firewall, пути и сетевые адреса не передаются.",
    })


_ALLOWED_SERVICE_STATES = frozenset({
    "running", "stopped", "paused", "failed", "transitioning", "unknown",
})


def _inspect_service_inventory(parameters: object, spec: OSOperationSpec) -> str:
    """Expose the full service inventory by default and only coarse states."""
    try:
        parsed = _parse_service_inventory_parameters(parameters)
        adapter = get_service_inventory_adapter()
        if adapter is None or adapter.platform_id not in spec.platforms:
            raise OSOperationError("Для этой платформы нет адаптера инвентаризации служб.")
        requested_limit = parsed.limit + 1 if parsed.limit is not None else None
        raw_rows = adapter.list_services(requested_limit)
        if not isinstance(raw_rows, list):
            raise OSOperationError("Адаптер служб вернул некорректный формат списка.")
    except Exception as exc:
        _audit("os_service_inventory_failed", spec.operation_id, type(exc).__name__)
        error = (
            str(exc)[:200]
            if isinstance(exc, OSOperationError)
            else "Не удалось безопасно получить перечень служб ОС."
        )
        return _json_result({"ok": False, "phase": "inspect", "error": error})

    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        name = _clean_inventory_value(row.get("name"))
        if not name or not all(char.isalnum() or char in "._@-" for char in name):
            continue
        if name.casefold() in seen:
            continue
        seen.add(name.casefold())
        raw_state = row.get("status")
        state = raw_state if isinstance(raw_state, str) and raw_state in _ALLOWED_SERVICE_STATES else "unknown"
        rows.append({"name": name, "status": state})

    if not rows:
        _audit("os_service_inventory_failed", spec.operation_id, "no_allowlisted_rows")
        return _json_result({
            "ok": False,
            "phase": "inspect",
            "error": "Адаптер не вернул поддерживаемых служб.",
        })

    if parsed.limit is None:
        shown = rows
        has_more = False
    else:
        has_more = len(raw_rows) > parsed.limit or len(rows) > parsed.limit
        shown = rows[:parsed.limit]
    _audit("os_service_inventory_completed", spec.operation_id, f"shown={len(shown)};more={int(has_more)}")
    return _json_result({
        "ok": True,
        "phase": "inspect",
        "operation_id": spec.operation_id,
        "platform": adapter.platform_id,
        "coverage": _clean_inventory_value(adapter.coverage, 200),
        "shown": len(shown),
        "has_more": has_more,
        "services": shown,
        "privacy_note": "Возвращаются только имена служб и грубые статусы; описания, пути и командные строки не включены.",
    })


def _inspect_os_control(
    operation_id: str,
    parameters: object,
    runtime_authorized: bool,
) -> str:
    """Run a read-only inventory only after its policy gate succeeds."""
    op_id = str(operation_id or "").strip()
    spec = OPERATIONS.get(op_id)
    if spec is None or not spec.read_only:
        _audit("os_inventory_rejected", op_id, "not_read_only")
        return _json_result({
            "ok": False,
            "phase": "inspect",
            "error": "Неизвестная или не read-only операция инвентаризации.",
        })
    risk = os_operation_risk(
        {"phase": "inspect", "operation_id": op_id},
        _load_config(),
    )
    if risk == "confirm" and runtime_authorized is not True:
        _audit("os_inventory_authorization_missing", op_id, "blocked")
        return _json_result({
            "ok": False,
            "phase": "inspect",
            "error": "Инвентаризация не выполнена: требуется отдельное подтверждение пользователя.",
        })
    if op_id == "system.security.protection_status":
        return _inspect_protection_status(parameters, spec)
    if op_id == "system.services.inventory":
        return _inspect_service_inventory(parameters, spec)

    try:
        parsed = _parse_inventory_parameters(parameters)
        adapter = get_application_inventory_adapter()
        if adapter is None or adapter.platform_id not in spec.platforms:
            raise OSOperationError("Для этой платформы нет адаптера инвентаризации приложений.")
        requested_limit = parsed.limit + 1 if parsed.limit is not None else None
        raw_rows = adapter.list_applications(requested_limit)
        if not isinstance(raw_rows, list):
            raise OSOperationError("Адаптер вернул некорректный формат списка приложений.")
    except Exception as exc:
        _audit("os_inventory_failed", op_id, type(exc).__name__)
        return _json_result({"ok": False, "phase": "inspect", "error": str(exc)[:200]})

    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        name = _clean_inventory_value(row.get("name"))
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        item = {"name": name}
        version = _clean_inventory_value(row.get("version"))
        if version:
            item["version"] = version
        rows.append(item)

    if parsed.limit is None:
        shown = rows
        has_more = False
    else:
        has_more = len(raw_rows) > parsed.limit or len(rows) > parsed.limit
        shown = rows[:parsed.limit]
    _audit("os_inventory_completed", op_id, f"shown={len(shown)};more={int(has_more)}")
    return _json_result({
        "ok": True,
        "phase": "inspect",
        "operation_id": op_id,
        "platform": adapter.platform_id,
        "coverage": _clean_inventory_value(adapter.coverage, 200),
        "shown": len(shown),
        "has_more": has_more,
        "applications": shown,
        "privacy_note": "Возвращаются только имена и версии; локальные пути и издатели не включены.",
    })


def _apply_os_control(
    operation_id: str,
    parameters: dict | None,
    plan_id: str,
    runtime_authorized: bool,
) -> str:
    """Validate the exact approved plan and apply while holding the local OS lock."""
    op_id = str(operation_id or "").strip()
    try:
        # Re-read state only after serializing applies; a plan can go stale while
        # another Noah operation is waiting on this lock.
        plan = build_plan(op_id, parameters)
    except Exception as exc:
        _audit("os_operation_preflight_failed", op_id, type(exc).__name__)
        return _json_result({"ok": False, "phase": "apply", "error": str(exc)[:240]})

    risk = os_operation_risk(
        {"phase": "apply", "operation_id": op_id},
        _load_config(),
    )
    if risk == "deny":
        _audit("os_operation_policy_denied", op_id, "blocked", plan.plan_id)
        return _json_result({"ok": False, "phase": "apply", "error": "Операция запрещена политикой пользователя."})
    if risk == "confirm" and runtime_authorized is not True:
        _audit("os_operation_authorization_missing", op_id, "blocked", plan.plan_id)
        return _json_result({
            "ok": False,
            "phase": "apply",
            "error": "Операция не выполнена: требуется отдельное подтверждение пользователя.",
            "plan_id": plan.plan_id,
        })

    supplied_plan_id = str(plan_id or "").strip()
    valid_plan_id = bool(re.fullmatch(r"osplan_[0-9a-f]{24}", supplied_plan_id))
    if not valid_plan_id or not hmac.compare_digest(supplied_plan_id, plan.plan_id):
        _audit("os_operation_stale_plan", op_id, "blocked", plan.plan_id)
        return _json_result({
            "ok": False,
            "phase": "apply",
            "error": "План отсутствует или устарел. Сначала запросите новый preview.",
            "plan_id": plan.plan_id,
        })
    if plan.before == plan.after:
        _audit("os_operation_noop", op_id, "no_change", plan.plan_id)
        return _json_result({"ok": True, "phase": "apply", "changed": False, "plan_id": plan.plan_id})

    adapter = get_theme_adapter()
    if adapter is None or adapter.platform_id != plan.platform:
        _audit("os_operation_adapter_changed", op_id, "blocked", plan.plan_id)
        return _json_result({"ok": False, "phase": "apply", "error": "Платформенный адаптер изменился; запросите новый preview."})
    try:
        backup_name = _make_operation_backup(plan)
    except Exception as exc:
        _audit("os_operation_backup_failed", op_id, type(exc).__name__, plan.plan_id)
        return _json_result({
            "ok": False,
            "phase": "apply",
            "error": "Изменение отменено: не удалось надёжно сохранить точку отката.",
            "plan_id": plan.plan_id,
        })

    try:
        state_is_current = adapter.read_theme() == plan.before["theme"]
    except Exception:
        state_is_current = False
    if not state_is_current:
        _audit("os_operation_stale_plan", op_id, "blocked_after_backup", plan.plan_id)
        return _json_result({
            "ok": False,
            "phase": "apply",
            "error": "Состояние изменилось после preview; изменение отменено. Запросите новый preview.",
            "backup": backup_name,
            "plan_id": plan.plan_id,
        })

    write_ok = False
    try:
        result = adapter.set_theme(plan.after["theme"])
        write_ok = bool(isinstance(result, dict) and result.get("ok"))
    except Exception:
        pass
    if write_ok:
        try:
            write_ok = adapter.read_theme() == plan.after["theme"]
        except Exception:
            write_ok = False

    if not write_ok:
        rolled_back = _restore_theme(adapter, plan.before["theme"])
        _audit("os_operation_postcheck_failed", op_id, "rolled_back" if rolled_back else "rollback_failed", plan.plan_id)
        return _json_result({
            "ok": False,
            "phase": "apply",
            "error": "Проверка после изменения не пройдена; исходная тема восстановлена." if rolled_back
                     else "Проверка после изменения не пройдена; автоматический откат не удался.",
            "backup": backup_name,
            "rollback_attempted": True,
            "rolled_back": rolled_back,
            "plan_id": plan.plan_id,
        })

    _audit("os_operation_applied", op_id, "ok", plan.plan_id)
    return _json_result({
        "ok": True,
        "phase": "apply",
        "changed": True,
        "operation_id": op_id,
        "before": dict(plan.before),
        "after": dict(plan.after),
        "backup": backup_name,
        "plan_id": plan.plan_id,
    })


def os_control(
    phase: str = "preview",
    operation_id: str = "",
    parameters: dict | None = None,
    plan_id: str = "",
) -> str:
    """Preview or apply one catalogued operation; apply is fail-closed and recoverable."""
    mode = str(phase or "").strip().lower()
    op_id = str(operation_id or "").strip()
    if mode == "preview":
        try:
            plan = build_plan(op_id, parameters)
        except Exception as exc:
            _audit("os_operation_preflight_failed", op_id, type(exc).__name__)
            return _json_result({"ok": False, "phase": mode, "error": str(exc)[:240]})
        risk = os_operation_risk({"phase": mode, "operation_id": op_id}, _load_config())
        _audit("os_operation_preview", op_id, "ok", plan.plan_id)
        return _json_result({"ok": True, "phase": "preview", "risk": risk, "plan": _plan_dict(plan)})
    if mode == "inspect":
        return _inspect_os_control(op_id, parameters, runtime_authorized("os_control"))
    if mode != "apply":
        _audit("os_operation_preflight_failed", op_id, "invalid_phase")
        return _json_result({"ok": False, "phase": mode, "error": "phase должен быть 'preview', 'inspect' или 'apply'."})
    with _APPLY_LOCK:
        return _apply_os_control(op_id, parameters, plan_id, runtime_authorized("os_control"))


def _confirmation_details(args: dict) -> list[str]:
    request = args if isinstance(args, dict) else {}
    operation_id = str(request.get("operation_id") or "")
    spec = OPERATIONS.get(operation_id)
    details = [f"Операция: {spec.title if spec else 'неизвестная операция'}"]
    details.append(f"Фаза: {str(request.get('phase') or 'не задана')[:24]}")
    if spec is not None:
        details.extend([
            f"Область: {spec.scope}",
            f"Категория / риск: {spec.category} / {spec.risk}",
            f"Обратимость: {'да' if spec.reversible else 'нет'}; права: {spec.required_privilege}.",
        ])
    if spec is not None and spec.read_only:
        if operation_id == "system.security.protection_status":
            try:
                _parse_security_status_parameters(request.get("parameters"))
                adapter = get_security_status_adapter()
                if adapter is None or adapter.platform_id not in spec.platforms:
                    raise OSOperationError("платформенный адаптер недоступен")
                details.append(f"Источник: {_clean_inventory_value(adapter.coverage, 240)}.")
                details.append(
                    "В текущий ответ попадут только общие статусы; полный вывод firewall-команд и сетевые адреса не передаются."
                )
            except Exception as exc:
                details.append(f"Предварительная проверка: недоступна ({type(exc).__name__}).")
            details.append("Статусы защиты попадут в текущий ответ модели; выполнение только после этого подтверждения.")
            return details[:8]
        if operation_id == "system.services.inventory":
            try:
                parsed = _parse_service_inventory_parameters(request.get("parameters"))
                adapter = get_service_inventory_adapter()
                if adapter is None or adapter.platform_id not in spec.platforms:
                    raise OSOperationError("платформенный адаптер недоступен")
                details.append(f"Источник: {_clean_inventory_value(adapter.coverage, 240)}.")
                inventory_scope = (
                    f"не более {parsed.limit} записей"
                    if parsed.limit is not None
                    else "все доступные записи"
                )
                details.append(
                    f"Будут показаны имена служб и грубые статусы ({inventory_scope}); описания, пути и командные строки не включаются."
                )
            except Exception as exc:
                details.append(f"Предварительная проверка: недоступна ({type(exc).__name__}).")
            details.append("Имена служб попадут в текущий ответ модели; выполнение только после этого подтверждения.")
            return details[:8]
        try:
            parsed = _parse_inventory_parameters(request.get("parameters"))
            adapter = get_application_inventory_adapter()
            if adapter is None or adapter.platform_id not in spec.platforms:
                raise OSOperationError("платформенный адаптер недоступен")
            details.append(f"Источник: {_clean_inventory_value(adapter.coverage, 200)}.")
            inventory_scope = (
                f"не более {parsed.limit} записей"
                if parsed.limit is not None
                else "все доступные записи"
            )
            details.append(
                f"Будут показаны имена и версии приложений ({inventory_scope}); пути и издатели не передаются."
            )
        except Exception as exc:
            details.append(f"Предварительная проверка: недоступна ({type(exc).__name__}).")
        details.append("Имена приложений попадут в текущий ответ модели; выполнение только после этого подтверждения.")
        return details[:8]
    try:
        plan = build_plan(operation_id, request.get("parameters"))
        details.append(f"План: {plan.before.get('theme')} → {plan.after.get('theme')} ({plan.platform}).")
        provided = str(request.get("plan_id") or "")
        if provided and not hmac.compare_digest(provided, plan.plan_id):
            details.append("Внимание: preview устарел; повторите его до выполнения.")
        details.append(f"Идентификатор preview: {plan.plan_id}.")
    except Exception as exc:
        details.append(f"Предварительная проверка: недоступна ({type(exc).__name__}).")
    details.append("Подтверждение действует только для этой операции; повышать права Noah не будет.")
    return details[:8]


def _base_risk(args: dict) -> str:
    return os_operation_risk(args, {})


register(Action(
    name="os_control",
    description="Типизированные операции ОС: тема, полные по умолчанию инвентаризации приложений и служб, статусы встроенной защиты. Необязательный limit позволяет запросить только часть записей.",
    parameters={
        "type": "object",
        "properties": {
            "phase": {"type": "string", "enum": ["preview", "inspect", "apply"]},
            "operation_id": {
                "type": "string",
                "enum": [
                    "user.display.theme",
                    "system.applications.inventory",
                    "system.security.protection_status",
                    "system.services.inventory",
                ],
            },
            "parameters": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string", "enum": ["dark", "light"]},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Необязательное ограничение результата; если не задано, вернуть все записи.",
                    },
                },
                "additionalProperties": False,
            },
            "plan_id": {"type": "string", "description": "plan_id из непосредственно предшествующего preview; обязателен для apply"},
        },
        "required": ["phase", "operation_id", "parameters"],
        "additionalProperties": False,
    },
    risk=_base_risk,
    func=os_control,
    details_fn=_confirmation_details,
    risk_policy=os_operation_risk,
    policy_locked=True,
    enforce_authorization=True,
    rememberable=False,
))
