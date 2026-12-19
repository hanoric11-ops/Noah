"""Tests for core infrastructure-service initialization and Supervisor IPC."""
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
        "mind_autocreate": False,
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


def test_connect_isolated_supervisor_reuses_healthy_worker(monkeypatch, tmp_path):
    from noah import supervisor_worker
    from noah.core_infrastructure_runtime import connect_isolated_supervisor

    events = []
    client = SimpleNamespace(
        ping=lambda: events.append(("ping",)) or {"ok": True},
    )
    monkeypatch.setattr(
        supervisor_worker,
        "SupervisorIpcClient",
        SimpleNamespace(
            from_data_dir=lambda path: events.append(("lookup", path)) or client,
        ),
    )
    monkeypatch.setattr(
        supervisor_worker,
        "spawn_isolated_supervisor",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("healthy worker must be reused")
        ),
    )
    core = SimpleNamespace(_config={}, _supervisor_proc=None)
    data_dir = tmp_path / "data"

    result = connect_isolated_supervisor(
        core,
        data_dir,
        os_module=SimpleNamespace(environ={}, getpid=lambda: 321),
    )

    assert result is client
    assert core._supervisor_proc is None
    assert events == [("lookup", data_dir), ("ping",)]


def test_connect_isolated_supervisor_spawns_with_configured_policy(
    monkeypatch, tmp_path,
):
    from noah import supervisor_worker
    from noah.core_infrastructure_runtime import connect_isolated_supervisor

    client = SimpleNamespace(ping=lambda: {"ok": True})
    lookups = []
    spawn_calls = []
    process = object()

    def _from_data_dir(path):
        lookups.append(path)
        return None if len(lookups) == 1 else client

    def _spawn(path, **kwargs):
        spawn_calls.append((path, kwargs))
        return process

    monkeypatch.setattr(
        supervisor_worker,
        "SupervisorIpcClient",
        SimpleNamespace(from_data_dir=_from_data_dir),
    )
    monkeypatch.setattr(supervisor_worker, "spawn_isolated_supervisor", _spawn)
    config = {
        "supervisor": {"isolated_worker": True, "sample_interval": 7.5},
        "security": {"lock_whitelist": True},
    }
    core = SimpleNamespace(_config=config, _supervisor_proc=None)
    data_dir = tmp_path / "data"

    result = connect_isolated_supervisor(
        core,
        data_dir,
        os_module=SimpleNamespace(environ={}, getpid=lambda: 987),
    )

    assert result is client
    assert lookups == [data_dir, data_dir]
    assert spawn_calls == [
        (
            data_dir,
            {"interval": 7.5, "core_pid": 987, "strict": True},
        ),
    ]
    assert core._supervisor_proc is process


def test_connect_isolated_supervisor_respects_no_spawn_conditions(
    monkeypatch, tmp_path,
):
    from noah import supervisor_worker
    from noah.core_infrastructure_runtime import connect_isolated_supervisor

    lookups = []
    spawn_calls = []
    monkeypatch.setattr(
        supervisor_worker,
        "SupervisorIpcClient",
        SimpleNamespace(
            from_data_dir=lambda path: lookups.append(path) or None,
        ),
    )
    monkeypatch.setattr(
        supervisor_worker,
        "spawn_isolated_supervisor",
        lambda *args, **kwargs: spawn_calls.append((args, kwargs)),
    )
    core = SimpleNamespace(
        _config={"supervisor": {"isolated_worker": True}},
        _supervisor_proc=None,
    )
    data_dir = tmp_path / "data"
    no_env = SimpleNamespace(environ={}, getpid=lambda: 123)

    assert connect_isolated_supervisor(
        core,
        data_dir,
        spawn_if_missing=False,
        os_module=no_env,
    ) is None
    in_test = SimpleNamespace(
        environ={"PYTEST_CURRENT_TEST": "test"},
        getpid=lambda: 123,
    )
    assert connect_isolated_supervisor(
        core,
        data_dir,
        os_module=in_test,
    ) is None
    core._config = {"supervisor": {"isolated_worker": False}}
    assert connect_isolated_supervisor(
        core,
        data_dir,
        os_module=no_env,
    ) is None

    assert lookups == [data_dir, data_dir, data_dir]
    assert spawn_calls == []
    assert core._supervisor_proc is None


def test_connect_isolated_supervisor_swallows_unavailable_worker_errors(
    monkeypatch, tmp_path,
):
    from noah import supervisor_worker
    from noah.core_infrastructure_runtime import connect_isolated_supervisor

    client = SimpleNamespace(
        ping=lambda: (_ for _ in ()).throw(RuntimeError("worker unavailable")),
    )
    monkeypatch.setattr(
        supervisor_worker,
        "SupervisorIpcClient",
        SimpleNamespace(from_data_dir=lambda _path: client),
    )
    core = SimpleNamespace(_config={}, _supervisor_proc=None)

    assert connect_isolated_supervisor(
        core,
        tmp_path,
        spawn_if_missing=False,
        os_module=SimpleNamespace(environ={}, getpid=lambda: 123),
    ) is None
    assert core._supervisor_proc is None


def test_task_status_reports_intentionally_stopped_evolution_worker():
    from noah.tasks import TaskManager

    mind = SimpleNamespace(
        _evolution_core=SimpleNamespace(running=False),
        evolution=SimpleNamespace(evolve_enabled=lambda: False),
        status_summary=lambda: "Разум активен",
    )
    manager = TaskManager(mind=mind, mind_autocreate=False)

    status = manager.status()["selfdev"]
    assert status["running"] is False
    assert "саморазвитие выключено" in status["info"]
    assert "недоступно" not in status["info"]


def test_supervisor_control_requires_ipc_and_confirmed_process_exit(tmp_path, monkeypatch):
    import subprocess
    from noah import screensense, supervisor, systemwatch, tasks
    from noah.actions import files as action_files
    from noah.core_infrastructure_runtime import initialize_infrastructure

    for mod, attr in ((supervisor, 'Supervisor'), (screensense, 'ScreenWatcher'),
                      (systemwatch, 'SystemWatcher'), (tasks, 'TaskManager')):
        monkeypatch.setattr(mod, attr, lambda **kwargs: None)
    monkeypatch.setattr(supervisor, 'adapt_whitelist_from_config', lambda *a, **kw: None)
    monkeypatch.setattr(action_files, 'set_file_index', lambda value: None)
    controller = {}
    manager = SimpleNamespace(set_handle=lambda *args: None, _ensure_adapter=lambda name: SimpleNamespace(
        set_controller=lambda **kwargs: controller.update(kwargs)))
    core = SimpleNamespace(_config={}, _mind=None, _kernel_manager=manager)
    client = SimpleNamespace(ping=lambda: {'ok': False})
    proc = SimpleNamespace(poll=lambda: None, terminate=lambda: None)

    def connect(path):
        core._supervisor_proc = proc
        return client

    def timeout(**kwargs):
        raise subprocess.TimeoutExpired('test', kwargs['timeout'])

    proc.wait = timeout
    core._connect_isolated_supervisor = connect
    initialize_infrastructure(core, tmp_path, file_index_factory=lambda *a, **kw: None,
                              journal_log_fn=lambda *a, **kw: None)
    assert controller['start_fn']()['error'] == 'ipc_unavailable'
    assert controller['stop_fn']()['error'] == 'stop_unconfirmed'
    assert core._supervisor_proc is proc and core._supervisor_ipc is client
    client.ping = lambda: {'ok': True}
    assert controller['start_fn']()['ipc_responding'] is True
    proc.wait = lambda **kwargs: setattr(proc, 'poll', lambda: 0)
    assert controller['stop_fn']() == {'ok': True}
    assert core._supervisor_proc is None and core._supervisor_ipc is None
