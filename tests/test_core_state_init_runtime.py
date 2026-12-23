"""Tests for mutable core-state initialization."""
from __future__ import annotations

from types import SimpleNamespace


def test_initialize_core_state_creates_fresh_locks_events_and_defaults():
    from noah.core_state_init_runtime import initialize_core_state

    events = []

    def _event():
        value = object()
        events.append(("event", value))
        return value

    def _lock():
        value = object()
        events.append(("lock", value))
        return value

    core = SimpleNamespace()
    initialize_core_state(
        core,
        threading_module=SimpleNamespace(Event=_event, Lock=_lock, RLock=_lock),
    )

    assert len(events) == 5
    assert [event[0] for event in events] == ["event", "lock", "lock", "lock", "lock"]
    assert core._chat_cancel_event is events[0][1]
    assert core._chat_lock is events[1][1]
    assert core._profile_chat_lock is events[2][1]
    assert core._bus_workers_lock is events[3][1]
    assert core._confirm_lock is events[4][1]
    assert core._chat_seq == 0
    assert core._stopped is False
    assert core._bus_workers == set()
    assert core._pending_confirms == {}
    assert core._ui_bus_seen is False
    assert core._confirm_timeout_s == 45.0
