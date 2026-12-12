"""Reminder-domain runtime boundary and compatibility tests."""
from __future__ import annotations

from types import SimpleNamespace


def test_reminder_mutation_keeps_core_parser_hook_and_responses(monkeypatch):
    from noah import core

    calls = []

    class _Store:
        def add(self, text, due_ts):
            calls.append(("add", text, due_ts))
            return 41

        def delete(self, reminder_id):
            calls.append(("delete", reminder_id))
            return reminder_id == 41

    fake_core = SimpleNamespace(
        _reminders=_Store(),
        _parse_when=lambda when: calls.append(("parse", when)) or 1234.5,
    )
    monkeypatch.setattr(core, "journal_log", lambda *_args, **_kwargs: None)

    added = core.NoahCore._reminder_mutate(
        fake_core,
        "reminders.add",
        {"text": "  чайник  ", "when": "+5m"},
    )
    removed = core.NoahCore._reminder_mutate(
        fake_core,
        "reminders.remove",
        {"id": 41},
    )

    assert added == {"ok": True, "id": 41, "message": "Напоминание #41 поставлено."}
    assert removed == {"ok": True, "message": "Напоминание удалено."}
    assert calls == [
        ("parse", "+5m"),
        ("add", "чайник", 1234.5),
        ("delete", 41),
    ]


def test_parse_when_preserves_core_time_patch_point(monkeypatch):
    from noah import core

    monkeypatch.setattr(core, "time", SimpleNamespace(time=lambda: 100.0))

    assert core.NoahCore._parse_when("+5m") == 400.0
