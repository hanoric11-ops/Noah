"""Shutdown and resource cleanup for the Noah core."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def stop_core(
    core: Any,
    *,
    journal_log_fn: Callable[..., Any],
    threading_module: Any,
    time_module: Any,
) -> None:
    """Stop the core and close resources after service workers have exited."""
    self = core
    threading = threading_module
    time = time_module

    self._stopped = True
    try:
        self.cancel_chat()
    except Exception:
        pass

    # Stop the bus and wake the serve loop before joining threads. SQLite stores
    # are closed only afterwards, avoiding a write/execute versus close race.
    inbox = getattr(self, "_inbox", None)
    if inbox is not None:
        try:
            inbox.put_nowait(None)
        except Exception:
            pass
    if getattr(self, "_bus", None) is not None:
        try:
            self._bus.stop()
        except Exception:
            pass
        self._bus = None

    serve_thread = getattr(self, "_serve_thread", None)
    if serve_thread is not None and serve_thread is not threading.current_thread():
        try:
            serve_thread.join(timeout=3.0)
        except Exception:
            pass
    self._inbox = None

    workers_lock = getattr(self, "_bus_workers_lock", None)
    workers_set = getattr(self, "_bus_workers", None)
    if workers_lock is not None and workers_set is not None:
        with workers_lock:
            pending = list(workers_set)
        deadline = time.time() + 2.0
        for worker in pending:
            remaining = max(0.0, deadline - time.time())
            if remaining <= 0.0:
                break
            try:
                worker.join(timeout=remaining)
            except Exception:
                pass

    if getattr(self, "_supervisor_proc", None) is not None:
        try:
            if self._supervisor_proc.poll() is None:
                self._supervisor_proc.terminate()
        except Exception:
            pass
        self._supervisor_proc = None
        self._supervisor_ipc = None

    if getattr(self, "_selfdev_evolution", None) is not None:
        try:
            self._selfdev_evolution.close()
        except Exception:
            pass
        self._selfdev_evolution = None

    if getattr(self, "_selfdev_usage", None) is not None:
        try:
            self._selfdev_usage.close()
        except Exception:
            pass
        self._selfdev_usage = None
    try:
        km = getattr(self, "_kernel_manager", None)
        if km is not None:
            km.clear_handle("selfdev")
            km.clear_handle("usage")
            km.clear_handle("supervisor")
            km.clear_handle("supervisor_proc")
            km.clear_handle("gateway")
            km.clear_handle("index")
            km.clear_handle("voice")
            km.clear_handle("bus")
            km.clear_handle("tasks")
            km.clear_handle("screenwatcher")
            km.clear_handle("mind")
    except Exception:
        pass
    for store in (getattr(self, "_personal", None), getattr(self, "_reminders", None)):
        if store is not None:
            try:
                store.close()
            except Exception:
                pass
    if getattr(self, "_scoped_mem", None) is not None:
        try:
            self._scoped_mem.close_all()
        except Exception:
            pass
        self._scoped_mem = None
    if self._mind is not None:
        try:
            self._mind.close()
        except Exception:
            pass
        self._mind = None

    try:
        from noah.helix.traces import close_all_trace_recorders
        close_all_trace_recorders()
    except Exception:
        pass
    if getattr(self, "_fileindex", None) is not None:
        try:
            self._fileindex.stop()
        except Exception:
            pass
    if getattr(self, "_screenwatcher", None) is not None:
        try:
            self._screenwatcher.stop()
        except Exception:
            pass
    if self._journal_file:
        journal_log_fn("ядро", "core_stopped")
    print("[NoahCore] Ядро Noah остановлено.")
