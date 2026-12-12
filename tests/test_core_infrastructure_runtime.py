"""Tests for core infrastructure-service initialization."""
from __future__ import annotations

from types import SimpleNamespace


def test_initialize_infrastructure_preserves_service_order_and_ports(
    monkeypatch, tmp_path,
):
    from noah import screensense, supervisor, systemwatch, tasks
    from noah.actions import files as action_files
    from noah.core_infrastructure_runtime import initialize_infrastructure

    events = []
    config = {"files": {"index_enabled": True}, "screensense": {"enabled": True}}
    supervisor_instance = object()
    systemwatch_instance = object()
    task_manager = object()
    screen_watcher = SimpleNamespace()
    file_index = object()
    bus = SimpleNamespace(send=lambda message: events.append(("bus.send", message)))

    monkeypatch.setattr(
        supervisor,
        "Supervisor",
        lambda **kwargs: events.append(("supervisor", kwargs)) or supervisor_instance,
    )
    monkeypatch.setattr(
        supervisor,
        "adapt_whitelist_from_config",
        lambda cfg, **kwargs: events.append(("whitelist", cfg, kwargs)),
    )
    monkeypatch.setattr(
        systemwatch,
        "SystemWatcher",
        lambda **kwargs: events.append(("systemwatch", kwargs)) or systemwatch_instance,
    )
    monkeypatch.setattr(
        tasks,
        "TaskManager",
        lambda **kwargs: events.append(("task_manager", kwargs)) or task_manager,
    )

    def _screen_factory(**kwargs):
        events.append(("screenwatcher", kwargs))
        screen_watcher.on_change = kwargs["on_change"]
        return screen_watcher

    monkeypatch.setattr(screensense, "ScreenWatcher", _screen_factory)
    monkeypatch.setattr(
        action_files,
        "set_file_index",
        lambda value: events.append(("register_fileindex", value)),
    )
    core = SimpleNamespace(
        _config=config,
        _mind=object(),
        _bus=bus,
        _connect_isolated_supervisor=lambda path: (
            events.append(("supervisor_ipc", path)) or "ipc-client"
        ),
    )
    data_dir = tmp_path / "data"
    index_calls = []

    initialize_infrastructure(
        core,
        data_dir,
        file_index_factory=lambda path, **kwargs: (
            index_calls.append((path, kwargs)) or file_index
        ),
        journal_log_fn=lambda *args, **kwargs: events.append(("log", args, kwargs)),
    )
    screen_watcher.on_change(100.0, 2.26)

    assert index_calls == [
        (data_dir / "fileindex.db", {"cfg": config["files"]}),
    ]
    assert core._supervisor is supervisor_instance
    assert core._supervisor_proc is None
    assert core._supervisor_ipc == "ipc-client"
    assert core._syswatch is systemwatch_instance
    assert core._tasks is task_manager
    assert core._screenwatcher is screen_watcher
    assert core._fileindex is file_index
    assert [event[0] for event in events] == [
        "supervisor",
        "supervisor_ipc",
        "whitelist",
        "systemwatch",
        "task_manager",
        "screenwatcher",
        "register_fileindex",
        "bus.send",
    ]
    assert events[0] == ("supervisor", {"data_dir": data_dir})
    assert events[3] == ("systemwatch", {"data_dir": data_dir})
    assert events[4][1] == {
        "supervisor": supervisor_instance,
        "systemwatch": systemwatch_instance,
        "data_dir": data_dir,
        "mind": core._mind,
    }
    assert events[5][1]["cfg"] is config
    assert events[7] == (
        "bus.send",
        {"type": "screen.changed", "ts": 100.0, "diff": 2.3},
    )


def test_initialize_infrastructure_isolates_optional_service_failures(
    monkeypatch, tmp_path,
):
    from noah import screensense, supervisor, systemwatch, tasks
    from noah.actions import files as action_files
    from noah.core_infrastructure_runtime import initialize_infrastructure

    logs = []

    def _raise(label):
        def _call(*_args, **_kwargs):
            raise RuntimeError(label)
        return _call

    monkeypatch.setattr(supervisor, "Supervisor", _raise("supervisor"))
    monkeypatch.setattr(
        supervisor,
        "adapt_whitelist_from_config",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(systemwatch, "SystemWatcher", _raise("systemwatch"))
    monkeypatch.setattr(tasks, "TaskManager", _raise("tasks"))
    monkeypatch.setattr(screensense, "ScreenWatcher", _raise("screensense"))
    monkeypatch.setattr(action_files, "set_file_index", lambda _value: None)
    core = SimpleNamespace(
        _config={"files": {}},
        _mind=None,
        _bus=None,
        _connect_isolated_supervisor=lambda _path: None,
    )

    initialize_infrastructure(
        core,
        tmp_path,
        file_index_factory=_raise("fileindex"),
        journal_log_fn=lambda *args, **kwargs: logs.append((args, kwargs)),
    )

    assert core._supervisor is None
    assert core._syswatch is None
    assert core._tasks is None
    assert core._screenwatcher is None
    assert core._fileindex is None
    assert [args[1] for args, _kwargs in logs] == [
        "supervisor_init_error",
        "systemwatch_init_error",
        "taskmanager_init_error",
        "screensense_init_error",
        "fileindex_init_error",
    ]
    assert [kwargs["level"] for _args, kwargs in logs] == ["e", "e", "e", "e", "w"]
