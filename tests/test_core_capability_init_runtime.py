"""Tests for system-skill and action-registry initialization."""
from __future__ import annotations

from types import SimpleNamespace


def test_initialize_skills_sets_registry_and_logs_constructor_failure():
    from noah.core_capability_init_runtime import initialize_skills

    registry = object()
    core = SimpleNamespace(_journal_file="journal.log")
    logs = []
    initialize_skills(
        core,
        skill_registry_factory=lambda: registry,
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )
    assert core._skills is registry
    assert logs == []

    def _fail_registry():
        raise RuntimeError("skills unavailable")

    initialize_skills(
        core,
        skill_registry_factory=_fail_registry,
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )
    assert core._skills is None
    assert logs == [(
        ("ядро", "skills_init_error"),
        {"detail": "RuntimeError: skills unavailable", "level": "e"},
    )]


def test_initialize_action_registry_tracks_executor_and_loads_schema(monkeypatch):
    from noah import actions
    from noah.core_capability_init_runtime import initialize_action_registry

    events = []
    executor = object()
    schema = [{"type": "function", "function": {"name": "sample"}}]
    tracked_executor = object()
    monkeypatch.setattr(actions, "execute", executor)
    monkeypatch.setattr(
        actions,
        "get_tools_schema",
        lambda: events.append(("get_schema",)) or schema,
    )
    core = SimpleNamespace(
        _track_action_usage=lambda value: events.append(("track", value)) or tracked_executor,
    )
    logs = []

    initialize_action_registry(
        core,
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )

    assert core._action_execute is tracked_executor
    assert core._tools_schema is schema
    assert events == [("track", executor), ("get_schema",)]
    assert logs == []


def test_initialize_action_registry_retains_partial_state_on_schema_error(monkeypatch):
    from noah import actions
    from noah.core_capability_init_runtime import initialize_action_registry

    executor = object()
    tracked_executor = object()
    logs = []
    monkeypatch.setattr(actions, "execute", lambda: executor)

    def _fail_schema():
        raise RuntimeError("schema unavailable")

    monkeypatch.setattr(actions, "get_tools_schema", _fail_schema)
    core = SimpleNamespace(
        _track_action_usage=lambda _value: tracked_executor,
    )
    initialize_action_registry(
        core,
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )

    assert core._action_execute is tracked_executor
    assert core._tools_schema == []
    assert logs == [(
        ("ядро", "actions_registry_error"),
        {"detail": "RuntimeError: schema unavailable", "level": "e"},
    )]


def test_skills_context_respects_optional_registry_and_swallows_context_errors():
    from noah.core_capability_init_runtime import skills_context

    no_skills = SimpleNamespace(_skills=None)
    assert skills_context(
        no_skills,
        "query",
        skill_registry_factory=object,
    ) is None

    class _WorkingSkills:
        def context_block(self, text):
            return f"skills:{text}"

    core = SimpleNamespace(_skills=_WorkingSkills())
    assert skills_context(
        core,
        "query",
        skill_registry_factory=object,
    ) == "skills:query"
    assert skills_context(
        core,
        "query",
        skill_registry_factory=None,
    ) is None

    class _BrokenSkills:
        def context_block(self, _text):
            raise RuntimeError("context unavailable")

    core._skills = _BrokenSkills()
    assert skills_context(
        core,
        "query",
        skill_registry_factory=object,
    ) is None


def test_action_registry_entries_returns_registered_actions(monkeypatch):
    from noah import actions
    from noah.core_capability_init_runtime import action_registry_entries

    first, second = object(), object()
    monkeypatch.setattr(actions, "REGISTRY", {"first": first, "second": second})

    assert action_registry_entries() == [first, second]


def test_quick_run_checks_permission_before_execution(monkeypatch):
    from noah import actions
    from noah.core_capability_init_runtime import quick_run

    core = SimpleNamespace(_config={"actions": {}})
    source_args = {"program": "calc"}
    calls = []
    monkeypatch.setattr(
        actions,
        "effective_risk",
        lambda name, args, config: calls.append((name, args, config)) or "deny",
    )
    monkeypatch.setattr(
        actions,
        "execute",
        lambda *_args: calls.append(("execute",)),
    )

    result = quick_run(core, "start_program", source_args)

    assert result == {
        "ok": False,
        "action": "start_program",
        "args": {"program": "calc"},
        "quick": True,
        "result": "Действие «start_program» запрещено настройками разрешений.",
    }
    assert result["args"] is not source_args
    assert calls == [("start_program", {"program": "calc"}, core._config)]


def test_quick_run_requires_confirmation_and_uses_authorized_executor(monkeypatch):
    from types import SimpleNamespace

    from noah import actions
    from noah.core_capability_init_runtime import quick_run

    calls = []
    core = SimpleNamespace(
        _config={},
        _request_confirm_via_bus=lambda name, args: calls.append(("confirm", name, dict(args))) or None,
        _action_execute_confirmed=lambda name, args: calls.append(("authorized", name, dict(args))) or "applied",
    )
    monkeypatch.setattr(actions, "effective_risk", lambda *_args: "confirm")
    monkeypatch.setattr(actions, "execute", lambda *_args, **_kwargs: calls.append(("execute",)))
    args = {"phase": "apply", "operation_id": "user.display.theme", "parameters": {"theme": "dark"}}

    pending = quick_run(core, "os_control", args)
    assert pending["ok"] is False
    assert "подтверждение" in pending["result"].lower()
    assert [call[0] for call in calls] == ["confirm"]

    calls.clear()
    core._request_confirm_via_bus = lambda name, request_args: calls.append(("confirm", name, dict(request_args))) or True
    approved = quick_run(core, "os_control", args)
    assert approved["ok"] is True
    assert approved["result"] == "applied"
    assert [call[0] for call in calls] == ["confirm", "authorized"]


def test_quick_run_preserves_result_classification_and_exception_shape(monkeypatch):
    from noah import actions
    from noah.core_capability_init_runtime import quick_run

    core = SimpleNamespace(_config={})
    monkeypatch.setattr(actions, "effective_risk", lambda *_args: "safe")
    monkeypatch.setattr(actions, "execute", lambda *_args: "Готово")

    assert quick_run(core, "lock_screen") == {
        "ok": True,
        "action": "lock_screen",
        "args": {},
        "quick": True,
        "result": "Готово",
    }

    monkeypatch.setattr(actions, "execute", lambda *_args: "Ошибка выполнения")
    assert quick_run(core, "lock_screen")["ok"] is False

    def _fail_risk(*_args):
        raise RuntimeError("risk unavailable")

    monkeypatch.setattr(actions, "effective_risk", _fail_risk)
    assert quick_run(core, "lock_screen") == {
        "ok": False,
        "action": "lock_screen",
        "args": {},
        "quick": True,
        "result": "Ошибка: risk unavailable",
    }


def test_quick_run_preserves_complete_large_results(monkeypatch):
    from noah import actions
    from noah.core_capability_init_runtime import quick_run

    core = SimpleNamespace(_config={})
    monkeypatch.setattr(actions, "effective_risk", lambda *_args: "safe")
    monkeypatch.setattr(actions, "execute", lambda *_args: "x" * 70_000)

    full_result = "x" * 70_000
    inventory_result = quick_run(core, "os_control", {"phase": "inspect"})
    ordinary_result = quick_run(core, "lock_screen")

    assert inventory_result["result"] == full_result
    assert ordinary_result["result"] == full_result
