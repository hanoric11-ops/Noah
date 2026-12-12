"""Tests for configuration and profile-store bootstrap."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace


def test_initialize_core_storage_resolves_legacy_memory_path_and_store_ports(
    monkeypatch, tmp_path,
):
    import noah
    import noah.paths as paths
    from noah import core_init_runtime

    data_dir = tmp_path / "configured-data"
    config = {
        "paths": {"data_dir": str(data_dir)},
        "memory": {"db_path": "data/memory.db"},
    }
    events = []
    core = SimpleNamespace(
        _get_active_profile=lambda: events.append(("profile",)) or "Alice",
        _configure_usage_runtime=lambda cfg: events.append(("usage", cfg)),
    )
    memory = object()
    personal = object()
    reminders = object()
    monkeypatch.setattr(
        paths,
        "set_data_dir_override",
        lambda path: events.append(("data_dir_override", path)),
    )
    monkeypatch.setattr(noah, "DATA_DIR", "previous-data-dir")

    result = core_init_runtime.initialize_core_storage(
        core,
        load_config_fn=lambda: events.append(("load_config",)) or config,
        app_data_dir=lambda: events.append(("app_data_dir",)) or data_dir,
        os_module=SimpleNamespace(environ={}),
        path_class=Path,
        memory_factory=lambda path, **kwargs: (
            events.append(("memory", path, kwargs)) or memory
        ),
        personal_store_factory=lambda path, **kwargs: (
            events.append(("personal", path, kwargs)) or personal
        ),
        reminder_store_factory=lambda path, **kwargs: (
            events.append(("reminders", path, kwargs)) or reminders
        ),
        journal_log_fn=lambda *args, **kwargs: events.append(("log", args, kwargs)),
    )

    assert result == data_dir
    assert noah.DATA_DIR == data_dir
    assert core._config is config
    assert core._profile == "Alice"
    assert core._memory_db_path == data_dir / "memory.db"
    assert core._memory is memory
    assert core._usage_data_dir == data_dir
    assert core._personal_path == data_dir / "personal.db"
    assert core._reminders_path == data_dir / "reminders.db"
    assert core._personal is personal
    assert core._reminders is reminders
    assert events == [
        ("load_config",),
        ("data_dir_override", str(data_dir)),
        ("app_data_dir",),
        ("profile",),
        ("app_data_dir",),
        ("memory", str(data_dir / "memory.db"), {"profile": "Alice"}),
        ("app_data_dir",),
        ("usage", config),
        ("personal", str(data_dir / "personal.db"), {"profile": "Alice"}),
        ("reminders", str(data_dir / "reminders.db"), {"profile": "Alice"}),
    ]


def test_initialize_core_storage_logs_independent_store_failures(tmp_path):
    from noah import core_init_runtime

    logs = []
    config = {"paths": {}, "memory": {"db_path": "memory.db"}}
    core = SimpleNamespace(
        _get_active_profile=lambda: "default",
        _configure_usage_runtime=lambda _cfg: None,
    )

    def _fail_personal(*_args, **_kwargs):
        raise ValueError("personal unavailable")

    reminders = object()
    core_init_runtime.initialize_core_storage(
        core,
        load_config_fn=lambda: config,
        app_data_dir=lambda: tmp_path,
        os_module=SimpleNamespace(environ={"NOAH_DATA_DIR": str(tmp_path)}),
        path_class=Path,
        memory_factory=lambda *_args, **_kwargs: object(),
        personal_store_factory=_fail_personal,
        reminder_store_factory=lambda *_args, **_kwargs: reminders,
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )

    assert core._personal is None
    assert core._reminders is reminders
    assert logs == [(
        ("ядро", "personal_init_error"),
        {
            "detail": "ValueError: personal unavailable",
            "level": "e",
        },
    )]
