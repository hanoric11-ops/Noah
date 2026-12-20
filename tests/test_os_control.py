"""Tests for the preview-first typed operating-system operation gateway."""
from __future__ import annotations

import json

import pytest


def _request(phase="preview", *, theme="dark", plan_id=""):
    return {
        "phase": phase,
        "operation_id": "user.display.theme",
        "parameters": {"theme": theme},
        **({"plan_id": plan_id} if plan_id else {}),
    }


class _FakeThemeAdapter:
    platform_id = "windows_current_user"

    def __init__(self, state="light", *, lie_after_write=False):
        self.state = state
        self.calls = []
        self.lie_after_write = lie_after_write

    def read_theme(self):
        return self.state

    def set_theme(self, theme):
        self.calls.append(theme)
        if self.lie_after_write and theme == "dark":
            self.state = "light"
        else:
            self.state = theme
        return {"ok": True}


class _FakeApplicationsAdapter:
    platform_id = "windows_registry_read"
    coverage = "fake uninstall records"

    def __init__(self):
        self.calls = []
        self.rows = [
            {"name": "Editor\nOne", "version": "1.2", "source": "C:/private/path"},
            {"name": "Browser", "version": "2.0", "source": "C:/private/other"},
            {"name": "More App", "version": "3.0", "source": "C:/private/more"},
        ]

    def list_applications(self, limit: int | None = None):
        self.calls.append(limit)
        return self.rows[:limit]


class _FakeServiceInventoryAdapter:
    platform_id = "windows_service_inventory_read"
    coverage = "fake service control manager data"

    def __init__(self):
        self.calls = []
        self.rows = [
            {"name": "AlphaSvc", "status": "running", "path": "C:/private/alpha.exe"},
            {"name": "Beta-Service", "status": "stopped", "command_line": "secret"},
            {"name": "unsafe/name", "status": "failed"},
            {"name": "GammaSvc", "status": "failed"},
        ]

    def list_services(self, limit: int | None = None):
        self.calls.append(limit)
        return self.rows[:limit]


class _FakeSecurityStatusAdapter:
    platform_id = "windows_builtin_protection_read"
    coverage = "fake built-in protection providers"

    def __init__(self):
        self.calls = 0
        self.rows = [
            {
                "component": "Microsoft Defender Antivirus",
                "state": "enabled",
                "realtime_protection": "disabled",
                "path": "C:/private/defender",
            },
            {
                "component": "Windows Defender Firewall / Public",
                "state": "enabled",
                "rules": ["private rule data"],
            },
            {"component": "unlisted third-party product", "state": "enabled"},
        ]

    def read_status(self):
        self.calls += 1
        return self.rows


def _install_fake(
    monkeypatch,
    tmp_path,
    adapter,
    inventory_adapter=None,
    security_adapter=None,
    service_adapter=None,
):
    from types import SimpleNamespace
    from noah.actions import os_control
    from noah.supervisor_worker import SupervisorIpcClient

    monkeypatch.setattr(SupervisorIpcClient, "from_data_dir", lambda *args, **kwargs:
                        SimpleNamespace(ping=lambda: {"ok": True}))
    monkeypatch.setattr(os_control, "get_theme_adapter", lambda: adapter)
    monkeypatch.setattr(
        os_control, "get_application_inventory_adapter", lambda: inventory_adapter,
    )
    monkeypatch.setattr(
        os_control, "get_security_status_adapter", lambda: security_adapter,
    )
    monkeypatch.setattr(
        os_control, "get_service_inventory_adapter", lambda: service_adapter,
    )
    monkeypatch.setattr(os_control, "_load_config", lambda: {})
    monkeypatch.setattr(os_control, "_audit", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        os_control.system_os,
        "os_backups_dir",
        lambda: tmp_path / "os_backups",
    )
    return os_control


def test_os_control_preview_is_typed_exact_and_read_only(tmp_path, monkeypatch):
    adapter = _FakeThemeAdapter("light")
    os_control = _install_fake(monkeypatch, tmp_path, adapter)

    preview = json.loads(os_control.os_control(**_request()))

    assert preview["ok"] is True
    assert preview["phase"] == "preview"
    assert preview["risk"] == "safe"
    assert preview["plan"]["operation_id"] == "user.display.theme"
    assert preview["plan"]["before"] == {"theme": "light"}
    assert preview["plan"]["after"] == {"theme": "dark"}
    assert preview["plan"]["reversible"] is True
    assert preview["plan"]["scope"] == "current_user"
    assert preview["plan"]["required_privilege"] == "current_user; no elevation"
    assert preview["plan"]["plan_id"].startswith("osplan_")
    assert adapter.calls == []
    assert not (tmp_path / "os_backups").exists()

    invalid_op = json.loads(os_control.os_control(
        phase="preview",
        operation_id="user.system.run_shell",
        parameters={"command": "echo unsafe"},
    ))
    extra_param = json.loads(os_control.os_control(
        phase="preview",
        operation_id="user.display.theme",
        parameters={"theme": "dark", "command": "echo unsafe"},
    ))
    assert invalid_op["ok"] is False
    assert extra_param["ok"] is False
    assert adapter.calls == []


def test_application_inventory_is_confirmed_and_optional_limit_redacts_paths(tmp_path, monkeypatch):
    from noah.actions import effective_risk, execute

    theme_adapter = _FakeThemeAdapter("light")
    inventory_adapter = _FakeApplicationsAdapter()
    os_control = _install_fake(monkeypatch, tmp_path, theme_adapter, inventory_adapter)
    request = {
        "phase": "inspect",
        "operation_id": "system.applications.inventory",
        "parameters": {"limit": 2},
    }

    blocked = json.loads(os_control.os_control(**request))
    assert blocked["ok"] is False
    assert "подтверждение" in blocked["error"].lower()
    assert inventory_adapter.calls == []

    result = json.loads(execute("os_control", request, confirmed=True))

    assert result["ok"] is True
    assert result["shown"] == 2
    assert result["has_more"] is True
    assert result["coverage"] == "fake uninstall records"
    assert result["applications"] == [
        {"name": "EditorOne", "version": "1.2"},
        {"name": "Browser", "version": "2.0"},
    ]
    assert "source" not in result["applications"][0]
    assert "C:/private" not in json.dumps(result)
    from noah.actions import REGISTRY
    confirmation_details = REGISTRY["os_control"].details(request)
    assert any("имена и версии" in row for row in confirmation_details)
    assert any("текущий ответ модели" in row for row in confirmation_details)
    assert inventory_adapter.calls == [3]
    assert theme_adapter.calls == []
    assert not (tmp_path / "os_backups").exists()
    assert effective_risk("os_control", request, {}) == "confirm"
    assert effective_risk("os_control", request, {
        "os_control": {
            "autonomy_mode": "bounded",
            "auto_allowlist": ["system.applications.inventory"],
        },
        "actions": {"overrides": {"os_control": "safe"}},
    }) == "confirm"

    bad_limit = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.applications.inventory",
            "parameters": {"limit": True},
        },
        confirmed=True,
    ))
    extra_param = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.applications.inventory",
            "parameters": {"limit": 2, "command": "whoami"},
        },
        confirmed=True,
    ))
    assert bad_limit["ok"] is False
    assert extra_param["ok"] is False
    assert inventory_adapter.calls == [3]


def test_application_inventory_defaults_to_all_rows_and_has_no_hard_limit(tmp_path, monkeypatch):
    from noah.actions import execute

    inventory_adapter = _FakeApplicationsAdapter()
    long_name = "App" + "x" * 180
    long_version = "v" * 100
    inventory_adapter.rows = [
        {"name": long_name, "version": long_version, "source": "C:/private/app"},
        *[
            {"name": f"Application {index}", "version": str(index)}
            for index in range(1, 125)
        ],
    ]
    _install_fake(monkeypatch, tmp_path, _FakeThemeAdapter(), inventory_adapter)

    all_rows = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.applications.inventory",
            "parameters": {},
        },
        confirmed=True,
    ))

    assert inventory_adapter.calls == [None]
    assert all_rows["shown"] == 125
    assert all_rows["has_more"] is False
    assert len(all_rows["applications"]) == 125
    assert all_rows["applications"][0] == {"name": long_name, "version": long_version}
    assert "C:/private" not in json.dumps(all_rows)

    inventory_adapter.calls.clear()
    requested_page = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.applications.inventory",
            "parameters": {"limit": 120},
        },
        confirmed=True,
    ))
    assert inventory_adapter.calls == [121]
    assert requested_page["shown"] == 120
    assert requested_page["has_more"] is True


def test_security_status_is_read_only_allowlisted_and_requires_confirmation(tmp_path, monkeypatch):
    from noah.actions import effective_risk, execute, REGISTRY

    security_adapter = _FakeSecurityStatusAdapter()
    os_control = _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=security_adapter,
    )
    request = {
        "phase": "inspect",
        "operation_id": "system.security.protection_status",
        "parameters": {},
    }

    assert effective_risk("os_control", request, {}) == "confirm"
    assert effective_risk("os_control", request, {
        "os_control": {
            "autonomy_mode": "bounded",
            "auto_allowlist": ["system.security.protection_status"],
        },
        "actions": {"overrides": {"os_control": "safe"}},
    }) == "confirm"

    blocked = json.loads(os_control.os_control(**request))
    assert blocked["ok"] is False
    assert "подтверждение" in blocked["error"].lower()
    assert security_adapter.calls == 0

    details = REGISTRY["os_control"].details(request)
    assert any("общие статусы" in row for row in details)
    assert any("Статусы защиты попадут" in row for row in details)
    assert security_adapter.calls == 0

    result = json.loads(execute("os_control", request, confirmed=True))
    assert result["ok"] is True
    assert result["shown"] == 2
    assert result["protections"] == [
        {
            "component": "Microsoft Defender Antivirus",
            "state": "enabled",
            "realtime_protection": "disabled",
        },
        {
            "component": "Windows Defender Firewall / Public",
            "state": "enabled",
        },
    ]
    assert "C:/private" not in json.dumps(result)
    assert "private rule data" not in json.dumps(result)
    assert "unlisted third-party product" not in json.dumps(result)
    assert security_adapter.calls == 1

    bad_parameters = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.security.protection_status",
            "parameters": {"command": "whoami"},
        },
        confirmed=True,
    ))
    assert bad_parameters["ok"] is False
    assert security_adapter.calls == 1


def test_service_inventory_is_confirmed_and_optional_limit_filters_private_fields(tmp_path, monkeypatch):
    from noah.actions import effective_risk, execute, REGISTRY

    service_adapter = _FakeServiceInventoryAdapter()
    os_control = _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        service_adapter=service_adapter,
    )
    request = {
        "phase": "inspect",
        "operation_id": "system.services.inventory",
        "parameters": {"limit": 2},
    }

    assert effective_risk("os_control", request, {}) == "confirm"
    assert effective_risk("os_control", request, {
        "os_control": {
            "autonomy_mode": "bounded",
            "auto_allowlist": ["system.services.inventory"],
        },
        "actions": {"overrides": {"os_control": "safe"}},
    }) == "confirm"

    blocked = json.loads(os_control.os_control(**request))
    assert blocked["ok"] is False
    assert "подтверждение" in blocked["error"].lower()
    assert service_adapter.calls == []

    details = REGISTRY["os_control"].details(request)
    assert any("имена служб" in row for row in details)
    assert any("попадут в текущий ответ модели" in row for row in details)
    assert service_adapter.calls == []

    result = json.loads(execute("os_control", request, confirmed=True))
    assert result["ok"] is True
    assert result["shown"] == 2
    assert result["has_more"] is True
    assert result["services"] == [
        {"name": "AlphaSvc", "status": "running"},
        {"name": "Beta-Service", "status": "stopped"},
    ]
    assert "C:/private" not in json.dumps(result)
    assert "secret" not in json.dumps(result)
    assert "unsafe/name" not in json.dumps(result)
    assert service_adapter.calls == [3]

    bad_parameters = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.services.inventory",
            "parameters": {"limit": 0},
        },
        confirmed=True,
    ))
    assert bad_parameters["ok"] is False
    assert service_adapter.calls == [3]


def test_service_inventory_defaults_to_all_rows_and_preserves_long_names(tmp_path, monkeypatch):
    from noah.actions import execute

    service_adapter = _FakeServiceInventoryAdapter()
    long_name = "S" * 200
    service_adapter.rows = [
        {"name": long_name, "status": "running", "path": "C:/private/service.exe"},
        *[
            {"name": f"Service{index}.service", "status": "stopped"}
            for index in range(1, 141)
        ],
    ]
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        service_adapter=service_adapter,
    )

    result = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.services.inventory",
            "parameters": {},
        },
        confirmed=True,
    ))

    assert service_adapter.calls == [None]
    assert result["shown"] == 141
    assert result["has_more"] is False
    assert len(result["services"]) == 141
    assert result["services"][0] == {"name": long_name, "status": "running"}
    assert "C:/private" not in json.dumps(result)

    service_adapter.calls.clear()
    requested_page = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.services.inventory",
            "parameters": {"limit": 120},
        },
        confirmed=True,
    ))
    assert service_adapter.calls == [121]
    assert requested_page["shown"] == 120
    assert requested_page["has_more"] is True


def test_protection_status_hides_adapter_error_details(tmp_path, monkeypatch):
    from noah import config
    from noah.actions import execute

    class _BrokenAdapter:
        platform_id = "windows_builtin_protection_read"
        coverage = "test"

        def read_status(self):
            raise RuntimeError("C:/Users/private/security-state.json")

    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=_BrokenAdapter(),
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})

    result = json.loads(execute(
        "os_control",
        {
            "phase": "inspect",
            "operation_id": "system.security.protection_status",
            "parameters": {},
        },
        confirmed=True,
    ))

    assert result["ok"] is False
    assert result["error"] == "Не удалось безопасно получить статусы средств защиты ОС."
    assert "C:/Users" not in json.dumps(result)


def test_os_control_apply_requires_confirmation_and_digest_bound_fresh_plan(tmp_path, monkeypatch):
    from noah.actions import execute

    adapter = _FakeThemeAdapter("light")
    os_control = _install_fake(monkeypatch, tmp_path, adapter)
    preview = json.loads(os_control.os_control(**_request()))

    no_approval = json.loads(os_control.os_control(
        **_request("apply", plan_id=preview["plan"]["plan_id"]),
    ))
    assert no_approval["ok"] is False
    assert "подтверждение" in no_approval["error"].lower()
    assert adapter.calls == []
    assert not (tmp_path / "os_backups").exists()

    # State changes after preview: matching operation arguments do not authorize a stale plan.
    adapter.state = "dark"
    stale = json.loads(execute(
        "os_control",
        _request("apply", plan_id=preview["plan"]["plan_id"]),
        confirmed=True,
    ))
    assert stale["ok"] is False
    assert "устарел" in stale["error"]
    assert adapter.calls == []
    assert not (tmp_path / "os_backups").exists()


def test_registry_enforces_hard_confirmation_and_applies_with_prebackup(tmp_path, monkeypatch):
    from noah import config
    from noah.actions import effective_risk, execute

    adapter = _FakeThemeAdapter("light")
    os_control = _install_fake(monkeypatch, tmp_path, adapter)
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    preview = json.loads(os_control.os_control(**_request()))
    apply_args = _request("apply", plan_id=preview["plan"]["plan_id"])

    assert effective_risk("os_control", apply_args, {}) == "confirm"
    blocked = execute("os_control", apply_args)
    assert "требуется отдельное подтверждение" in blocked.lower()
    forged = execute("os_control", {**apply_args, "_runtime_authorized": True})
    assert "требуется отдельное подтверждение" in forged.lower()
    assert adapter.calls == []

    applied = json.loads(execute("os_control", apply_args, confirmed=True))
    assert applied["ok"] is True
    assert applied["changed"] is True
    assert applied["before"] == {"theme": "light"}
    assert applied["after"] == {"theme": "dark"}
    assert adapter.state == "dark"
    assert adapter.calls == ["dark"]

    backup_path = tmp_path / "os_backups" / applied["backup"]
    backup = json.loads(backup_path.read_text(encoding="utf-8"))
    assert backup["state"] == {"theme": "light"}
    assert backup["operation"]["plan_id"] == applied["plan_id"]
    assert os_control.system_os.list_os_backups()[0]["name"] == applied["backup"]


def test_chat_tool_round_routes_approved_os_change_through_authorized_executor(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah import config
    from noah.actions import execute
    from noah.core_chat_tools import run_tool_rounds

    adapter = _FakeThemeAdapter("light")
    os_control = _install_fake(monkeypatch, tmp_path, adapter)
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    preview = json.loads(os_control.os_control(**_request()))
    apply_args = _request("apply", plan_id=preview["plan"]["plan_id"])
    confirmations = []
    router_calls = []

    class _Router:
        def chat(self, **kwargs):
            router_calls.append(kwargs)
            return ("Готово", [])

    core = SimpleNamespace(
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved executor must not run"),
        _action_execute_confirmed=lambda name, args: execute(name, args, confirmed=True),
        _config={},
        _request_confirm_via_bus=lambda name, args: confirmations.append((name, dict(args))) or True,
        _router=_Router(),
    )
    trace = []
    result = run_tool_rounds(
        core,
        messages=[{"role": "user", "content": "set dark theme"}],
        tools=[],
        text_response="",
        tcs=[{"id": "os-call-1", "name": "os_control", "args": apply_args}],
        _allowed_names=None,
        scope_profile=None,
        scope_tier=None,
        bus=None,
        _cancel_ev=None,
        _chat_kw={},
        _on_delta=lambda _delta: None,
        _trace_tools=trace,
        journal_log=lambda *_args, **_kwargs: None,
    )

    assert confirmations == [("os_control", apply_args)]
    assert adapter.calls == ["dark"]
    assert trace == [{"name": "os_control", "ok": True, "error": ""}]
    assert result.text_response == "Готово"
    assert len(router_calls) == 1


def test_auto_allowlist_options_expose_only_low_risk_reversible_user_operations():
    from noah.actions.os_control import auto_allowlist_options

    options = auto_allowlist_options()

    assert [spec.operation_id for spec in options] == ["user.display.theme"]
    assert all(spec.risk == "low" and spec.reversible for spec in options)
    assert all(spec.scope == "current_user" and not spec.read_only for spec in options)


def test_auto_allowlist_configuration_accepts_only_catalogue_eligible_ids():
    from noah.actions.os_control import configure_autonomy_policy

    current_config = {
        "sentinel": "preserved",
        "os_control": {
            "autonomy_mode": "confirm_only",
            "auto_allowlist": ["stale.operation"],
            "other_setting": "preserved",
        },
    }

    configured = configure_autonomy_policy(
        current_config,
        "bounded",
        [
            "user.display.theme",
            "system.applications.inventory",
            "system.security.protection_status",
            "unknown.injected.operation",
        ],
    )

    assert configured["sentinel"] == "preserved"
    assert configured["os_control"] == {
        "autonomy_mode": "bounded",
        "auto_allowlist": ["user.display.theme"],
        "other_setting": "preserved",
    }
    assert current_config["os_control"]["auto_allowlist"] == ["stale.operation"]
    assert configure_autonomy_policy({}, "invalid", "user.display.theme")["os_control"] == {
        "autonomy_mode": "confirm_only",
        "auto_allowlist": [],
    }


def test_os_policy_allows_only_explicit_low_risk_id_and_locks_blanket_override():
    from noah.actions import effective_risk

    apply_args = _request("apply", plan_id="osplan_example")
    config = {
        "os_control": {"autonomy_mode": "bounded", "auto_allowlist": ["user.display.theme"]},
        "actions": {"overrides": {"os_control": "safe"}},
    }
    assert effective_risk("os_control", apply_args, config) == "safe"

    no_allow = {
        "os_control": {"autonomy_mode": "bounded", "auto_allowlist": []},
        "actions": {"overrides": {"os_control": "safe"}},
    }
    assert effective_risk("os_control", apply_args, no_allow) == "confirm"

    confirm_only = {
        "os_control": {"autonomy_mode": "confirm_only", "auto_allowlist": ["user.display.theme"]},
    }
    assert effective_risk("os_control", apply_args, confirm_only) == "confirm"
    assert effective_risk("os_control", _request(), no_allow) == "safe"


def test_os_control_attempts_rollback_when_postcheck_fails(tmp_path, monkeypatch):
    from noah.actions import execute

    adapter = _FakeThemeAdapter("light", lie_after_write=True)
    os_control = _install_fake(monkeypatch, tmp_path, adapter)
    preview = json.loads(os_control.os_control(**_request()))
    result = json.loads(execute(
        "os_control",
        _request("apply", plan_id=preview["plan"]["plan_id"]),
        confirmed=True,
    ))

    assert result["ok"] is False
    assert result["rollback_attempted"] is True
    assert result["rolled_back"] is True
    assert adapter.state == "light"
    assert adapter.calls == ["dark", "light"]
    assert (tmp_path / "os_backups" / result["backup"]).is_file()


def test_os_control_fails_closed_if_prebackup_cannot_be_written(tmp_path, monkeypatch):
    from noah.actions import execute

    adapter = _FakeThemeAdapter("light")
    os_control = _install_fake(monkeypatch, tmp_path, adapter)
    preview = json.loads(os_control.os_control(**_request()))

    def fail_backup(_plan):
        raise PermissionError("read-only")

    monkeypatch.setattr(os_control, "_make_operation_backup", fail_backup)
    result = json.loads(execute(
        "os_control",
        _request("apply", plan_id=preview["plan"]["plan_id"]),
        confirmed=True,
    ))
    assert result["ok"] is False
    assert "точку отката" in result["error"]
    assert adapter.calls == []


def test_confirmation_request_shows_exact_preview_and_cannot_remember_os_approval(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace

    from noah.core_confirmation_runtime import request_confirm_via_bus, resolve_confirm_response

    adapter = _FakeThemeAdapter("light")
    os_control = _install_fake(monkeypatch, tmp_path, adapter)
    preview = json.loads(os_control.os_control(**_request()))
    args = _request("apply", plan_id=preview["plan"]["plan_id"])

    class _Bus:
        def __init__(self):
            self.sent = []

        def send(self, message):
            self.sent.append(message)
            if message.get("type") == "action.confirm_request":
                assert message["allow_remember"] is False
                assert any("light → dark" in row for row in message["details"])
                resolve_confirm_response(core, {"id": message["id"], "approved": True, "remember": True})

    bus = _Bus()
    core = SimpleNamespace(
        _bus=bus,
        _ui_bus_seen=True,
        _confirm_lock=threading.Lock(),
        _pending_confirms={},
        _confirm_timeout_s=1.0,
        _chat_cancel_event=threading.Event(),
        _save_action_override=lambda *_args: pytest.fail("OS approval must not be remembered"),
    )

    assert request_confirm_via_bus(
        core,
        "os_control",
        args,
        threading_module=threading,
        time_module=__import__("time"),
    ) is True
    request = next(message for message in bus.sent if message.get("type") == "action.confirm_request")
    assert request["details"]
    assert core._pending_confirms == {}


def test_registry_discards_forged_runtime_authorization_for_inspection(tmp_path, monkeypatch):
    from noah import config
    from noah.actions import execute

    inventory_adapter = _FakeApplicationsAdapter()
    security_adapter = _FakeSecurityStatusAdapter()
    service_adapter = _FakeServiceInventoryAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        inventory_adapter,
        security_adapter,
        service_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    requests = [
        {
            "phase": "inspect",
            "operation_id": "system.applications.inventory",
            "parameters": {"limit": 2},
            "_runtime_authorized": True,
        },
        {
            "phase": "inspect",
            "operation_id": "system.security.protection_status",
            "parameters": {},
            "_runtime_authorized": True,
        },
        {
            "phase": "inspect",
            "operation_id": "system.services.inventory",
            "parameters": {"limit": 2},
            "_runtime_authorized": True,
        },
    ]

    for request in requests:
        result = execute("os_control", request)
        assert "требуется отдельное подтверждение" in result.lower()

    assert inventory_adapter.calls == []
    assert security_adapter.calls == 0
    assert service_adapter.calls == []


def test_quick_run_confirms_application_inventory_before_reading(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah import config
    from noah.actions import execute
    from noah.core_capability_init_runtime import quick_run

    inventory_adapter = _FakeApplicationsAdapter()
    _install_fake(monkeypatch, tmp_path, _FakeThemeAdapter(), inventory_adapter)
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.applications.inventory",
        "parameters": {"limit": 2},
    }
    confirmations = []
    core = SimpleNamespace(
        _config={},
        _request_confirm_via_bus=lambda name, request: confirmations.append((name, dict(request))) or None,
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved action executor must not run"),
        _action_execute_confirmed=lambda name, request: execute(name, request, confirmed=True),
    )

    pending = quick_run(core, "os_control", args)
    assert pending["ok"] is False
    assert "подтверждение" in pending["result"].lower()
    assert inventory_adapter.calls == []

    core._request_confirm_via_bus = lambda name, request: confirmations.append((name, dict(request))) or True
    approved = quick_run(core, "os_control", args)

    assert approved["ok"] is True
    assert json.loads(approved["result"])["applications"][0]["name"] == "EditorOne"
    assert inventory_adapter.calls == [3]
    assert confirmations == [("os_control", args), ("os_control", args)]


def test_chat_tool_confirms_application_inventory_before_reading(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah import config
    from noah.actions import execute
    from noah.core_chat_tools import run_tool_rounds

    inventory_adapter = _FakeApplicationsAdapter()
    _install_fake(monkeypatch, tmp_path, _FakeThemeAdapter(), inventory_adapter)
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.applications.inventory",
        "parameters": {"limit": 2},
    }
    confirmations = []
    core = SimpleNamespace(
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved executor must not run"),
        _action_execute_confirmed=lambda name, request: execute(name, request, confirmed=True),
        _config={},
        _request_confirm_via_bus=lambda name, request: (
            confirmations.append((name, dict(request))) or True
        ),
        _router=SimpleNamespace(chat=lambda **_kwargs: ("Список показан", [])),
    )
    trace = []

    def confirm(name, request):
        assert inventory_adapter.calls == []
        confirmations.append((name, dict(request)))
        return True

    core._request_confirm_via_bus = confirm
    result = run_tool_rounds(
        core,
        messages=[{"role": "user", "content": "show installed apps"}],
        tools=[],
        text_response="",
        tcs=[{"id": "inventory-call", "name": "os_control", "args": args}],
        _allowed_names=None,
        scope_profile=None,
        scope_tier=None,
        bus=None,
        _cancel_ev=None,
        _chat_kw={},
        _on_delta=lambda _delta: None,
        _trace_tools=trace,
        journal_log=lambda *_args, **_kwargs: None,
    )

    assert confirmations == [("os_control", args)]
    assert inventory_adapter.calls == [3]
    assert trace == [{"name": "os_control", "ok": True, "error": ""}]
    assert result.text_response == "Список показан"


def test_quick_run_confirms_protection_status_before_reading(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah import config
    from noah.actions import execute
    from noah.core_capability_init_runtime import quick_run

    security_adapter = _FakeSecurityStatusAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=security_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.security.protection_status",
        "parameters": {},
    }
    confirmations = []
    core = SimpleNamespace(
        _config={},
        _request_confirm_via_bus=lambda name, request: confirmations.append((name, dict(request))) or None,
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved action executor must not run"),
        _action_execute_confirmed=lambda name, request: execute(name, request, confirmed=True),
    )

    pending = quick_run(core, "os_control", args)
    assert pending["ok"] is False
    assert "подтверждение" in pending["result"].lower()
    assert security_adapter.calls == 0

    core._request_confirm_via_bus = lambda name, request: confirmations.append((name, dict(request))) or True
    approved = quick_run(core, "os_control", args)

    assert approved["ok"] is True
    assert json.loads(approved["result"])["shown"] == 2
    assert security_adapter.calls == 1
    assert confirmations == [("os_control", args), ("os_control", args)]


def test_chat_tool_confirms_protection_status_before_reading(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah import config
    from noah.actions import execute
    from noah.core_chat_tools import run_tool_rounds

    security_adapter = _FakeSecurityStatusAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=security_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.security.protection_status",
        "parameters": {},
    }
    confirmations = []
    core = SimpleNamespace(
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved executor must not run"),
        _action_execute_confirmed=lambda name, request: execute(name, request, confirmed=True),
        _config={},
        _request_confirm_via_bus=lambda name, request: (
            confirmations.append((name, dict(request))) or True
        ),
        _router=SimpleNamespace(chat=lambda **_kwargs: ("Защита проверена", [])),
    )
    trace = []

    def confirm(name, request):
        assert security_adapter.calls == 0
        confirmations.append((name, dict(request)))
        return True

    core._request_confirm_via_bus = confirm
    result = run_tool_rounds(
        core,
        messages=[{"role": "user", "content": "check protection status"}],
        tools=[],
        text_response="",
        tcs=[{"id": "protection-call", "name": "os_control", "args": args}],
        _allowed_names=None,
        scope_profile=None,
        scope_tier=None,
        bus=None,
        _cancel_ev=None,
        _chat_kw={},
        _on_delta=lambda _delta: None,
        _trace_tools=trace,
        journal_log=lambda *_args, **_kwargs: None,
    )

    assert confirmations == [("os_control", args)]
    assert security_adapter.calls == 1
    assert trace == [{"name": "os_control", "ok": True, "error": ""}]
    assert result.text_response == "Защита проверена"


def test_remote_and_heavy_action_paths_use_registry_confirmation_gate(tmp_path, monkeypatch):
    from noah import config
    from noah.remote import _RemoteState
    from noah.remote.sync import _run_heavy_target

    security_adapter = _FakeSecurityStatusAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=security_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.security.protection_status",
        "parameters": {},
        "_runtime_authorized": True,
    }

    remote_state = _RemoteState("ws://127.0.0.1:1", "test-token")
    blocked_remote = remote_state.run_action("os_control", args, confirmed=False)
    assert "требует подтверждения" in blocked_remote.lower()
    assert security_adapter.calls == 0
    approved_remote = json.loads(remote_state.run_action("os_control", args, confirmed=True))
    assert approved_remote["ok"] is True
    assert security_adapter.calls == 1

    security_adapter.calls = 0
    params = {"name": "os_control", "args": args}
    blocked_heavy = _run_heavy_target("action", "", params, confirmed=False)
    assert "требует подтверждения" in blocked_heavy.lower()
    assert security_adapter.calls == 0
    approved_heavy = json.loads(_run_heavy_target("action", "", params, confirmed=True))
    assert approved_heavy["ok"] is True
    assert security_adapter.calls == 1


def test_telegram_action_path_uses_registry_confirmation_gate(tmp_path, monkeypatch):
    from noah import config
    from noah.access_tiers import OWNER
    from noah.remote.telegram_bridge import handle_owner_command

    security_adapter = _FakeSecurityStatusAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=security_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.security.protection_status",
        "parameters": {},
        "_runtime_authorized": True,
    }
    payload = json.dumps(args, separators=(",", ":"))

    blocked = handle_owner_command(f"/run os_control {payload}", tier=OWNER)
    assert blocked is not None
    assert "требует подтверждения" in blocked["reply"].lower()
    assert security_adapter.calls == 0

    approved = handle_owner_command(f"/run os_control! {payload}", tier=OWNER)
    assert approved is not None
    assert '"ok": true' in approved["reply"].lower()
    assert security_adapter.calls == 1


def test_workflow_path_cannot_forge_protection_status_authorization(tmp_path, monkeypatch):
    from noah import config
    from noah.workflow_builder import WorkflowEngine, WorkflowStep

    security_adapter = _FakeSecurityStatusAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        security_adapter=security_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    engine = WorkflowEngine(tmp_path)
    step = WorkflowStep(
        id="protection",
        title="Read protection status",
        action_name="os_control",
        args={
            "phase": "inspect",
            "operation_id": "system.security.protection_status",
            "parameters": {},
            "_runtime_authorized": True,
        },
    )

    ok, result = engine._run_step(step, {}, safe_only=False)

    assert ok is False
    assert "требует отдельного подтверждения" in result.lower()
    assert security_adapter.calls == 0


def test_quick_run_and_chat_confirm_service_inventory_before_reading(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from noah import config
    from noah.actions import execute
    from noah.core_capability_init_runtime import quick_run
    from noah.core_chat_tools import run_tool_rounds

    service_adapter = _FakeServiceInventoryAdapter()
    _install_fake(
        monkeypatch,
        tmp_path,
        _FakeThemeAdapter(),
        service_adapter=service_adapter,
    )
    monkeypatch.setattr(config, "load", lambda **kwargs: {})
    args = {
        "phase": "inspect",
        "operation_id": "system.services.inventory",
        "parameters": {"limit": 2},
    }
    confirmations = []
    quick_core = SimpleNamespace(
        _config={},
        _request_confirm_via_bus=lambda name, request: confirmations.append((name, dict(request))) or None,
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved action executor must not run"),
        _action_execute_confirmed=lambda name, request: execute(name, request, confirmed=True),
    )

    pending = quick_run(quick_core, "os_control", args)
    assert pending["ok"] is False
    assert "подтверждение" in pending["result"].lower()
    assert service_adapter.calls == []

    quick_core._request_confirm_via_bus = lambda name, request: confirmations.append((name, dict(request))) or True
    approved = quick_run(quick_core, "os_control", args)
    assert approved["ok"] is True
    assert json.loads(approved["result"])["shown"] == 2
    assert service_adapter.calls == [3]

    service_adapter.calls.clear()
    chat_core = SimpleNamespace(
        _action_execute=lambda *_args, **_kwargs: pytest.fail("unapproved executor must not run"),
        _action_execute_confirmed=lambda name, request: execute(name, request, confirmed=True),
        _config={},
        _request_confirm_via_bus=lambda *_args: True,
        _router=SimpleNamespace(chat=lambda **_kwargs: ("Перечень получен", [])),
    )
    trace = []

    def confirm_before_read(name, request):
        assert service_adapter.calls == []
        confirmations.append((name, dict(request)))
        return True

    chat_core._request_confirm_via_bus = confirm_before_read
    result = run_tool_rounds(
        chat_core,
        messages=[{"role": "user", "content": "show services"}],
        tools=[],
        text_response="",
        tcs=[{"id": "services-call", "name": "os_control", "args": args}],
        _allowed_names=None,
        scope_profile=None,
        scope_tier=None,
        bus=None,
        _cancel_ev=None,
        _chat_kw={},
        _on_delta=lambda _delta: None,
        _trace_tools=trace,
        journal_log=lambda *_args, **_kwargs: None,
    )

    assert service_adapter.calls == [3]
    assert trace == [{"name": "os_control", "ok": True, "error": ""}]
    assert result.text_response == "Перечень получен"
    assert confirmations == [("os_control", args), ("os_control", args), ("os_control", args)]


def test_os_control_configurable_risk_policy_fails_closed_on_bad_policy():
    from noah.actions import REGISTRY, effective_risk

    protection_request = {
        "phase": "inspect",
        "operation_id": "system.security.protection_status",
        "parameters": {},
    }
    assert effective_risk("os_control", protection_request, {"actions": "invalid"}) == "confirm"

    action = REGISTRY["os_control"]
    original_policy = action.risk_policy
    action.risk_policy = lambda *_args: (_ for _ in ()).throw(RuntimeError("policy failure"))
    try:
        assert effective_risk("os_control", _request("apply"), {}) == "confirm"
    finally:
        action.risk_policy = original_policy
