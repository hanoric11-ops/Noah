"""Mutable chat, worker, and confirmation state initialization."""
from __future__ import annotations

from typing import Any


def initialize_core_state(core: Any, *, threading_module: Any) -> None:
    """Initialize synchronization primitives and empty per-core state."""
    self = core
    threading = threading_module

    self._chat_cancel_event = threading.Event()
    self._chat_lock = threading.Lock()
    self._profile_chat_lock = threading.RLock()
    self._chat_seq = 0
    self._stopped = False
    self._bus_workers_lock = threading.Lock()
    self._bus_workers = set()
    self._confirm_lock = threading.Lock()
    self._pending_confirms = {}
    self._ui_bus_seen = False
    self._confirm_timeout_s = 45.0
