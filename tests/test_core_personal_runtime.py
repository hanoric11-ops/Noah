"""Tests for personal-data and user-skill helpers in the core runtime."""
from __future__ import annotations

from types import SimpleNamespace


def test_parse_steps_preserves_legacy_newline_conversion():
    from noah.core_personal_runtime import parse_steps

    assert parse_steps("  first step  \n\n second step\t\n") == [
        {"text": "first step", "target": "first step"},
        {"text": "second step", "target": "second step"},
    ]
    assert parse_steps(None) == []
    assert parse_steps(0) == []
    assert parse_steps("  \n\t") == []


def test_run_skill_steps_keeps_core_parse_steps_override():
    from noah.core_personal_runtime import run_skill_steps

    parsed = [{"text": "say: hello"}]
    calls = []
    core = SimpleNamespace(
        _bus=None,
        _parse_steps=lambda raw: calls.append(raw) or parsed,
        _action_execute=None,
    )

    assert run_skill_steps(core, {"steps": "legacy"}) == ["сказано: hello"]
    assert calls == ["legacy"]
