"""Tests for optional Mind and startup-recovery initialization."""
from __future__ import annotations

from types import SimpleNamespace


def test_mind_bootstrap_and_confirmation_keep_constructor_order(monkeypatch, tmp_path):
    from noah.mind import evolution
    from noah.core_mind_runtime import confirm_mind_startup, initialize_mind

    events = []
    data_dir = tmp_path / "data"
    config = {"mind": {"enabled": True}}
    memory = object()
    usage_summary = object()
    evolution_store = object()

    class _Mind:
        def __init__(self, **kwargs):
            events.append(("mind", kwargs))
            self.evolution = evolution_store

        def set_dialogue_memory(self, value):
            events.append(("dialogue_memory", value))

    class _Recovery:
        def __init__(self, value):
            events.append(("recovery", value))

        def startup_begin_boot(self):
            events.append(("startup_begin_boot",))
            return {"pending": True}

        def confirm_boot_ok(self):
            events.append(("confirm_boot_ok",))

    monkeypatch.setattr(evolution, "UpdateRecovery", _Recovery)
    core = SimpleNamespace(
        _config=config,
        _profile="Alice",
        _selfdev_usage=SimpleNamespace(summary=usage_summary),
        _memory=memory,
        _journal_file=data_dir / "journal.log",
    )

    initialize_mind(
        core,
        mind_factory=_Mind,
        migrate_mind_db=lambda path: events.append(("migrate", path)),
        app_data_dir=lambda: events.append(("app_data_dir",)) or data_dir,
        journal_log_fn=lambda *args, **kwargs: events.append(("log", args, kwargs)),
    )
    confirm_mind_startup(core)

    assert core._mind is not None
    assert core._recovery_startup == {"pending": True}
    assert events == [
        ("app_data_dir",),
        ("migrate", data_dir),
        ("app_data_dir",),
        (
            "mind",
            {
                "data_dir": data_dir / "mind",
                "profile": "Alice",
                "cfg": config,
                "usage_provider": usage_summary,
            },
        ),
        ("dialogue_memory", memory),
        ("recovery", evolution_store),
        ("startup_begin_boot",),
        ("recovery", evolution_store),
        ("confirm_boot_ok",),
    ]


def test_mind_bootstrap_keeps_optional_and_recovery_failures_isolated(
    monkeypatch, tmp_path,
):
    from noah.mind import evolution
    from noah.core_mind_runtime import initialize_mind

    no_calls = []
    disabled = SimpleNamespace(
        _config={"mind": {"enabled": False}},
        _profile="default",
        _selfdev_usage=None,
        _memory=object(),
        _journal_file=None,
    )
    initialize_mind(
        disabled,
        mind_factory=lambda **_kwargs: no_calls.append("factory"),
        migrate_mind_db=lambda _path: no_calls.append("migration"),
        app_data_dir=lambda: no_calls.append("data_dir"),
        journal_log_fn=lambda *_args, **_kwargs: no_calls.append("log"),
    )
    assert disabled._mind is None
    assert no_calls == []

    class _Mind:
        evolution = object()

        def set_dialogue_memory(self, _memory):
            pass

    class _Recovery:
        def __init__(self, _evolution):
            pass

        def startup_begin_boot(self):
            raise RuntimeError("recovery unavailable")

    monkeypatch.setattr(evolution, "UpdateRecovery", _Recovery)
    enabled = SimpleNamespace(
        _config={"mind": {"enabled": True}},
        _profile="default",
        _selfdev_usage=None,
        _memory=object(),
        _journal_file=tmp_path / "journal.log",
    )
    initialize_mind(
        enabled,
        mind_factory=lambda **_kwargs: _Mind(),
        migrate_mind_db=lambda _path: None,
        app_data_dir=lambda: tmp_path,
        journal_log_fn=lambda *_args, **_kwargs: None,
    )
    assert enabled._mind is not None
    assert enabled._recovery_startup is None
