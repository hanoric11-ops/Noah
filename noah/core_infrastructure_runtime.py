"""Initialization of supervisor, monitoring, task, and file-index services."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def connect_isolated_supervisor(
    core: Any,
    data_dir: Any,
    *,
    spawn_if_missing: bool | None = None,
    os_module: Any,
) -> Any | None:
    """Reuse or start the restricted Supervisor worker over its local IPC."""
    self = core
    try:
        from noah.supervisor_worker import SupervisorIpcClient, spawn_isolated_supervisor

        client = SupervisorIpcClient.from_data_dir(data_dir)
        if client is not None:
            try:
                if client.ping().get("ok"):
                    return client
            except Exception:
                pass
        if spawn_if_missing is None:
            sup_cfg = (
                (self._config.get("supervisor") or {})
                if isinstance(self._config, dict)
                else {}
            )
            allow_spawn = bool(sup_cfg.get("isolated_worker", True))
            in_test = bool(
                os_module.environ.get("PYTEST_CURRENT_TEST")
                or os_module.environ.get("NOAH_NO_ISOLATED_SUPERVISOR")
            )
            spawn_if_missing = allow_spawn and not in_test
        if spawn_if_missing:
            strict = bool(
                (
                    (self._config.get("security") or {})
                    if isinstance(self._config, dict)
                    else {}
                ).get("lock_whitelist", False)
            )
            sup_cfg = (
                (self._config.get("supervisor") or {})
                if isinstance(self._config, dict)
                else {}
            )
            self._supervisor_proc = spawn_isolated_supervisor(
                data_dir,
                interval=float(sup_cfg.get("sample_interval", 20) or 20),
                core_pid=os_module.getpid(),
                strict=strict,
            )
            return SupervisorIpcClient.from_data_dir(data_dir)
    except Exception:
        pass
    return None


def initialize_infrastructure(
    core: Any,
    data_dir: Any,
    *,
    file_index_factory: Callable[..., Any],
    journal_log_fn: Callable[..., Any],
) -> None:
    """Create optional infrastructure services, retaining their startup order."""
    self = core
    self._supervisor = None
    self._supervisor_proc = None
    self._supervisor_ipc = None
    self._syswatch = None
    self._tasks = None
    self._screenwatcher = None

    try:
        from noah.supervisor import Supervisor, adapt_whitelist_from_config
        self._supervisor = Supervisor(data_dir=data_dir)
        self._supervisor_ipc = self._connect_isolated_supervisor(data_dir)
        try:
            adapt_whitelist_from_config(self._config, who="core_startup")
        except Exception:
            pass
        try:
            km = getattr(self, "_kernel_manager", None)
            if km is not None:
                km.set_handle("supervisor", self._supervisor_ipc)
                km.set_handle("supervisor_proc", self._supervisor_proc)

                def _supervisor_stop():
                    proc = self._supervisor_proc
                    if proc is None and self._supervisor_ipc is not None:
                        return {"ok": False, "error": "unmanaged_supervisor"}
                    if proc is not None:
                        try:
                            if proc.poll() is None:
                                proc.terminate()
                                proc.wait(timeout=2.0)
                            if proc.poll() is None:
                                return {"ok": False, "error": "stop_unconfirmed"}
                        except Exception:
                            return {"ok": False, "error": "stop_unconfirmed"}
                    self._supervisor_proc = None
                    self._supervisor_ipc = None
                    km.set_handle("supervisor_proc", None)
                    km.set_handle("supervisor", None)
                    return {"ok": True}

                def _supervisor_start():
                    from noah.supervisor_worker import SupervisorIpcClient

                    proc = self._supervisor_proc
                    try:
                        alive = proc is not None and proc.poll() is None
                    except Exception:
                        return {"ok": False, "error": "process_status_unavailable"}
                    if alive:
                        # Retry locating metadata if the worker wasn't ready at startup.
                        try:
                            client = self._supervisor_ipc or SupervisorIpcClient.from_data_dir(data_dir)
                            responding = client is not None and client.ping().get("ok") is True
                        except Exception:
                            responding = False
                        if responding:
                            self._supervisor_ipc = client
                            km.set_handle("supervisor", client)
                        return {"ok": responding, "already_running": True,
                                "ipc_responding": responding,
                                **({} if responding else {"error": "ipc_unavailable"})}
                    client = self._connect_isolated_supervisor(data_dir)
                    self._supervisor_ipc = client
                    km.set_handle("supervisor", client)
                    km.set_handle("supervisor_proc", self._supervisor_proc)
                    try:
                        responding = client is not None and client.ping().get("ok") is True
                    except Exception:
                        responding = False
                    return {"ok": responding, "ipc_responding": responding,
                            **({} if responding else {"error": "ipc_unavailable"})}

                try:
                    adapter = km._ensure_adapter("supervisor")  # internal but within our runtime
                    if hasattr(adapter, "set_controller"):
                        adapter.set_controller(start_fn=_supervisor_start, stop_fn=_supervisor_stop)
                except Exception:
                    pass
        except Exception:
            pass
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "supervisor_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )

    try:
        from noah.systemwatch import SystemWatcher
        self._syswatch = SystemWatcher(data_dir=data_dir)
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "systemwatch_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )

    try:
        from noah.tasks import TaskManager
        self._tasks = TaskManager(
            supervisor=self._supervisor,
            systemwatch=self._syswatch,
            data_dir=data_dir,
            mind=self._mind,
            # NoahCore owns the profile-bound EvolutionEngine process. Do not
            # silently construct another in-process Mind if its setup failed.
            mind_autocreate=False,
        )
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "taskmanager_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )

    try:
        from noah.screensense import ScreenWatcher
        self._screenwatcher = ScreenWatcher(
            cfg=self._config,
            data_dir=data_dir,
            on_change=lambda ts, diff: (
                self._bus.send({
                    "type": "screen.changed",
                    "ts": ts,
                    "diff": round(diff, 1),
                }) if getattr(self, "_bus", None) is not None else None
            ),
        )
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "screensense_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )

    self._fileindex = None
    try:
        self._fileindex = file_index_factory(
            data_dir / "fileindex.db",
            cfg=self._config.get("files"),
        )
        try:
            from noah.actions.files import set_file_index
            set_file_index(self._fileindex)
        except Exception:
            pass
        try:
            km = getattr(self, "_kernel_manager", None)
            if km is not None and self._fileindex is not None:
                from noah.cores.adapters import ReadOnlyHandleAdapter
                km.register_adapter(ReadOnlyHandleAdapter(
                    "index", self._fileindex, kind="index", process_isolated=False,
                    entrypoint="noah.fileindex:FileIndex", protocol="internal",
                ))
        except Exception:
            pass
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "fileindex_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="w",
        )
