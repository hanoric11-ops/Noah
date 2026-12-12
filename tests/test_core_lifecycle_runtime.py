"""Tests for extracted core shutdown ordering."""
from __future__ import annotations

import threading
from types import SimpleNamespace


def test_stop_core_stops_bus_and_joins_workers_before_closing_stores(monkeypatch):
    from noah import core_lifecycle_runtime
    from noah.helix import traces

    events = []

    class _Inbox:
        def put_nowait(self, message):
            events.append(("inbox.put", message))

    class _Bus:
        def stop(self):
            events.append(("bus.stop",))

    class _Thread:
        def __init__(self, name):
            self.name = name

        def join(self, *, timeout):
            events.append((self.name, timeout))

    class _Resource:
        def __init__(self, event):
            self.event = event

        def close(self):
            events.append((self.event,))

    class _ScopedMemory:
        def close_all(self):
            events.append(("scoped_mem.close_all",))

    class _Mind:
        def close(self):
            events.append(("mind.close",))

    class _Process:
        def poll(self):
            events.append(("supervisor.poll",))
            return None

        def terminate(self):
            events.append(("supervisor.terminate",))

    serve_thread = _Thread("serve.join")
    worker_thread = _Thread("worker.join")
    core = SimpleNamespace(
        _stopped=False,
        _inbox=_Inbox(),
        _bus=_Bus(),
        _serve_thread=serve_thread,
        _bus_workers_lock=threading.Lock(),
        _bus_workers={worker_thread},
        _supervisor_proc=_Process(),
        _selfdev_usage=_Resource("selfdev.close"),
        _personal=_Resource("personal.close"),
        _reminders=_Resource("reminders.close"),
        _scoped_mem=_ScopedMemory(),
        _mind=_Mind(),
        _fileindex=SimpleNamespace(stop=lambda: events.append(("fileindex.stop",))),
        _screenwatcher=SimpleNamespace(stop=lambda: events.append(("screenwatcher.stop",))),
        _journal_file=True,
        cancel_chat=lambda: events.append(("cancel_chat",)),
    )
    current_thread = object()
    time_module = SimpleNamespace(time=lambda: 100.0)
    threading_module = SimpleNamespace(current_thread=lambda: current_thread)
    monkeypatch.setattr(
        traces,
        "close_all_trace_recorders",
        lambda: events.append(("traces.close_all",)),
    )

    core_lifecycle_runtime.stop_core(
        core,
        journal_log_fn=lambda *args: events.append(("journal", *args)),
        threading_module=threading_module,
        time_module=time_module,
    )

    positions = {event[0]: i for i, event in enumerate(events)}
    assert positions["inbox.put"] < positions["bus.stop"]
    assert positions["bus.stop"] < positions["serve.join"]
    assert positions["serve.join"] < positions["worker.join"]
    assert positions["worker.join"] < positions["selfdev.close"]
    assert positions["worker.join"] < positions["personal.close"]
    assert positions["worker.join"] < positions["reminders.close"]
    assert positions["worker.join"] < positions["scoped_mem.close_all"]
    assert positions["worker.join"] < positions["mind.close"]
    assert events[positions["worker.join"]] == ("worker.join", 2.0)
    assert ("journal", "ядро", "core_stopped") in events
    assert core._stopped is True
    assert core._bus is None
    assert core._inbox is None
    assert core._supervisor_proc is None
    assert core._selfdev_usage is None
    assert core._scoped_mem is None
    assert core._mind is None
