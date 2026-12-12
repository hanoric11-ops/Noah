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
