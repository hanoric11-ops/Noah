"""Tests for the core message-lifecycle coordinator."""
from __future__ import annotations

from types import SimpleNamespace

import noah.user_isolation as user_isolation
from noah.core_dispatch_runtime import handle_message


def _noop(*_args, **_kwargs):
    return None


def _ports(**overrides):
    ports = {
        "process_chat_turn": _noop,
        "process_non_chat_message": _noop,
        "app_data_dir": lambda: "data-dir",
        "journal_log": _noop,
        "path_class": object,
        "datetime_module": object,
        "clip_store_class": object,
        "screen_reader": _noop,
    }
    ports.update(overrides)
    return ports


def test_stopped_core_returns_without_starting_or_dispatching():
    core = SimpleNamespace(_stopped=True)

    result = handle_message(
        core,
        {"type": "chat", "content": "hello"},
        **_ports(
            process_chat_turn=lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AssertionError("stopped core must not dispatch")
            ),
        ),
    )

    assert result == {"ok": False, "stopped": True}


def test_chat_normalizes_content_and_cleans_up_after_early_return(monkeypatch):
    events = []
    scope = SimpleNamespace(tier="owner", profile="default")
    data_dir = object()
    memory = SimpleNamespace(
        session="existing-session",
        unpin=lambda: events.append(("unpin",)),
    )
    core = SimpleNamespace(
        _stopped=False,
        _set_bg_active=lambda active: events.append(("background", active)),
        _scoped_mem=None,
        _profile="default",
        _memory=memory,
        _journal_file=None,
    )
    monkeypatch.setattr(
        user_isolation,
        "resolve_memory_scope",
        lambda message, **kwargs: (
            events.append(("resolve", message, kwargs)) or scope
        ),
    )
    captured = {}
    result = {"role": "assistant", "content": "quick reply"}

    def _process_chat_turn(instance, message, content, **kwargs):
        captured.update(instance=instance, message=message, content=content, kwargs=kwargs)
        events.append(("chat",))
        return result, True

    actual = handle_message(
        core,
        {
            "type": "chat",
            "content": [
                {"text": "first"},
                {"content": "second"},
                "third",
                {"text": ""},
                None,
            ],
        },
        **_ports(
            process_chat_turn=_process_chat_turn,
            process_non_chat_message=lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AssertionError("chat messages must not use the non-chat handler")
            ),
            app_data_dir=lambda: data_dir,
        ),
    )

    assert actual is result
    assert captured["instance"] is core
    assert captured["content"] == "first\nsecond\nthird"
    assert captured["kwargs"] == {
        "scope": scope,
        "scoped_mgr": None,
        "is_default_owner": True,
        "pinned_sid": None,
        "memory": memory,
        "journal_log": _noop,
    }
    assert events == [
        ("background", True),
        (
            "resolve",
            captured["message"],
            {"default_profile": "default", "data_dir": data_dir},
        ),
        ("chat",),
        ("unpin",),
        ("background", False),
    ]


def test_non_chat_response_is_recorded_in_owner_memory(monkeypatch):
    events = []
    scope = SimpleNamespace(tier="owner", profile="default", can_write_long_term=True)
    memory = SimpleNamespace(
        add=lambda *args, **kwargs: events.append(("memory.add", args, kwargs)),
        unpin=lambda: events.append(("unpin",)),
    )
    core = SimpleNamespace(
        _stopped=False,
        _set_bg_active=lambda active: events.append(("background", active)),
        _scoped_mem=None,
        _profile="default",
        _memory=memory,
        _journal_file=None,
    )
    monkeypatch.setattr(
        user_isolation,
        "resolve_memory_scope",
        lambda *_args, **_kwargs: scope,
    )
    result = {"status": "ok", "content": "ready"}
    dispatch = {}

    def _process_non_chat(instance, message, msg_type, content, *args, **kwargs):
        dispatch.update(
            instance=instance,
            message=message,
            msg_type=msg_type,
            content=content,
            args=args,
            kwargs=kwargs,
        )
        return result

    message = {"type": "stats.get", "content": {"detail": True}}
    actual = handle_message(
        core,
        message,
        **_ports(process_non_chat_message=_process_non_chat),
    )

    assert actual is result
    assert dispatch["instance"] is core
    assert dispatch["message"] is message
    assert dispatch["msg_type"] == "stats.get"
    assert dispatch["content"] == {"detail": True}
    assert dispatch["args"] == (scope, None, True)
    assert dispatch["kwargs"] == {
        "journal_log": _noop,
        "path_class": object,
        "datetime_module": object,
        "clip_store_class": object,
        "screen_reader": _noop,
    }
    assert events == [
        ("background", True),
        ("memory.add", ("response", "ready"), {"brain": "main"}),
        ("unpin",),
        ("background", False),
    ]


def test_non_owner_response_uses_scoped_memory(monkeypatch):
    records = []
    scope = SimpleNamespace(tier="verified", profile="guest", can_write_long_term=True)
    scoped_memory = SimpleNamespace(
        record_turn=lambda *args, **kwargs: records.append((args, kwargs)),
    )
    memory = SimpleNamespace(
        add=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("non-owner response must not enter owner memory")
        ),
        unpin=lambda: None,
    )
    core = SimpleNamespace(
        _stopped=False,
        _set_bg_active=_noop,
        _scoped_mem=scoped_memory,
        _profile="default",
        _memory=memory,
        _journal_file=None,
    )
    monkeypatch.setattr(
        user_isolation,
        "resolve_memory_scope",
        lambda *_args, **_kwargs: scope,
    )

    result = handle_message(
        core,
        {"type": "personal.list", "content": "prefs"},
        **_ports(process_non_chat_message=lambda *_args, **_kwargs: "guest response"),
    )

    assert result == "guest response"
    assert records == [
        ((scope, "response", "guest response"), {"brain": "main"}),
    ]


def test_dispatch_error_is_reported_and_always_releases_request_state(monkeypatch):
    events = []
    logs = []
    memory = SimpleNamespace(unpin=lambda: events.append(("unpin",)))
    core = SimpleNamespace(
        _stopped=False,
        _set_bg_active=lambda active: events.append(("background", active)),
        _scoped_mem=None,
        _profile="default",
        _memory=memory,
        _journal_file="journal.log",
    )
    monkeypatch.setattr(
        user_isolation,
        "resolve_memory_scope",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("scope unavailable")),
    )

    def _raise(*_args, **_kwargs):
        raise ValueError("dispatch failed")

    result = handle_message(
        core,
        {"type": "chat", "content": "hello"},
        **_ports(
            process_chat_turn=_raise,
            journal_log=lambda *args, **kwargs: logs.append((args, kwargs)),
        ),
    )

    assert result == {
        "role": "assistant",
        "ok": False,
        "content": "[ОШИБКА] Не удалось обработать сообщение: dispatch failed",
    }
    assert logs == [
        (
            ("ядро", "handle_message_error"),
            {"detail": "Ошибка ядра при обработке: ValueError: dispatch failed", "level": "e"},
        ),
    ]
    assert events == [("background", True), ("unpin",), ("background", False)]
