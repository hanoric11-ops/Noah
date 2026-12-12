"""Initialization of supervisor, monitoring, task, and file-index services."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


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
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "fileindex_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="w",
        )
