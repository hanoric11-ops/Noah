"""Unified runtime manager for Noah process kernels.

This module provides a lightweight in-process lifecycle/status view for kernels
managed by the main core. It does not replace IPC protocols or static core
descriptors; it complements them with live handle snapshots when available.

Security: snapshots must never include secrets/tokens.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any


def _safe_pid(value: object) -> int | None:
    try:
        pid = int(value)
    except Exception:
        return None
    return pid if pid > 0 else None


def _pid_alive(pid: object) -> bool | None:
    pid_int = _safe_pid(pid)
    if pid_int is None:
        return None
    try:
        os.kill(pid_int, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True if os.name == "nt" else None
    return True


class CoreKernelManager:
    """Tracks live kernel handles and produces non-secret snapshots."""

    def __init__(self, *, data_dir: str | Path | None = None) -> None:
        self.data_dir = str(Path(data_dir).expanduser().resolve()) if data_dir else None
        self._handles: dict[str, Any] = {}
        self._meta: dict[str, dict[str, Any]] = {}
        self._started_at = time.time()

    def register(
        self,
        name: str,
        handle: Any = None,
        *,
        kind: str = "",
        process_isolated: bool = True,
        entrypoint: str = "",
        protocol: str = "",
        meta_file: str = "",
    ) -> None:
        key = str(name or "").strip().lower()
        if not key:
            return
        meta = self._meta.setdefault(key, {})
        meta.update({
            "name": key,
            "kind": str(kind or meta.get("kind") or ""),
            "process_isolated": bool(process_isolated),
            "entrypoint": str(entrypoint or meta.get("entrypoint") or ""),
            "protocol": str(protocol or meta.get("protocol") or ""),
            "meta_file": str(meta_file or meta.get("meta_file") or ""),
        })
        if handle is not None or key not in self._handles:
            self._handles[key] = handle

    def set_handle(self, name: str, handle: Any) -> None:
        key = str(name or "").strip().lower()
        if not key:
            return
        self._handles[key] = handle
        self._meta.setdefault(key, {"name": key})

    def clear_handle(self, name: str, *, handle: Any = None) -> None:
        key = str(name or "").strip().lower()
        if not key:
            return
        if handle is not None and self._handles.get(key) is not handle:
            return
        self._handles[key] = None

    def get_handle(self, name: str) -> Any:
        return self._handles.get(str(name or "").strip().lower())

    def _snapshot_from_handle(self, name: str, handle: Any) -> dict[str, Any] | None:
        if handle is None:
            return None
        # Prefer explicit status() method.
        status_fn = getattr(handle, "status", None)
        if callable(status_fn):
            try:
                raw = status_fn()
                if isinstance(raw, dict):
                    out = {"name": name, "managed": True, "source": "live_handle"}
                    # Allow-list fields to avoid leaking secrets.
                    for k in (
                        "name", "kind", "managed", "running", "pid", "pid_alive",
                        "profile", "closed", "start_failures", "restart_pending",
                        "enabled", "paused", "monitor_os", "active", "uptime_s",
                        "last_error", "restart_count",
                    ):
                        if k in raw:
                            out[k] = raw[k]
                    out["name"] = name
                    if "pid_alive" not in out:
                        out["pid_alive"] = _pid_alive(out.get("pid"))
                    return out
            except Exception:
                pass

        # Generic process-like handle.
        pid = _safe_pid(getattr(handle, "pid", None))
        running = getattr(handle, "running", None)
        if running is None and hasattr(handle, "poll"):
            try:
                running = handle.poll() is None
            except Exception:
                running = None
        if pid is None and running is None:
            return None
        snap = {
            "name": name,
            "managed": True,
            "source": "live_handle",
            "running": bool(running) if running is not None else None,
            "pid": pid,
        }
        snap["pid_alive"] = _pid_alive(pid)
        return snap

    def snapshot(self, name: str) -> dict[str, Any]:
        key = str(name or "").strip().lower()
        meta = dict(self._meta.get(key) or {"name": key})
        handle = self._handles.get(key)
        live = self._snapshot_from_handle(key, handle)
        if live is not None:
            meta.update({k: v for k, v in live.items() if v is not None})
            meta["managed"] = True
            meta["source"] = "live_handle"
            return meta

        # Supervisor is special: process handle may be stored separately.
        if key == "supervisor":
            proc = self._handles.get("supervisor_proc")
            if proc is not None:
                pid = _safe_pid(getattr(proc, "pid", None))
                alive = None
                try:
                    alive = proc.poll() is None
                except Exception:
                    alive = _pid_alive(pid)
                meta.update({
                    "name": key,
                    "managed": True,
                    "source": "live_handle",
                    "pid": pid,
                    "running": bool(alive) if alive is not None else None,
                    "pid_alive": bool(alive) if alive is not None else _pid_alive(pid),
                })
                return meta

        if key == "main":
            meta.update({
                "name": "main",
                "managed": True,
                "source": "live_handle",
                "pid": os.getpid(),
                "running": True,
                "pid_alive": True,
                "uptime_s": max(0.0, time.time() - self._started_at),
            })
            return meta

        meta.setdefault("name", key)
        meta.setdefault("managed", key in self._handles)
        meta.setdefault("source", "manager")
        if "pid_alive" not in meta and "pid" in meta:
            meta["pid_alive"] = _pid_alive(meta.get("pid"))
        return meta

    def snapshots(self) -> dict[str, dict[str, Any]]:
        names = set(self._meta.keys()) | set(self._handles.keys()) | {"main"}
        return {name: self.snapshot(name) for name in sorted(names)}


_CURRENT_MANAGER: CoreKernelManager | None = None


def set_current_kernel_manager(manager: CoreKernelManager | None) -> None:
    global _CURRENT_MANAGER
    _CURRENT_MANAGER = manager


def get_current_kernel_manager() -> CoreKernelManager | None:
    return _CURRENT_MANAGER


def install_core_kernel_manager(core: Any) -> CoreKernelManager:
    """Create/attach a kernel manager to a NoahCore instance."""
    existing = getattr(core, "_kernel_manager", None)
    if isinstance(existing, CoreKernelManager):
        set_current_kernel_manager(existing)
        return existing
    data_dir = getattr(core, "_data_dir", None)
    mgr = CoreKernelManager(data_dir=data_dir)
    # Pre-register known kernels.
    mgr.register("main", kind="main", process_isolated=True, entrypoint="noah.core:main", protocol="ws-bus+internal")
    mgr.register("supervisor", kind="supervisor", process_isolated=True, entrypoint="noah.supervisor_worker:main", protocol="noah.supervisor ipc v1", meta_file="supervisor_ipc.json")
    mgr.register("selfdev", kind="selfdev", process_isolated=True, entrypoint="noah.selfdev_evolution_worker:main", protocol="noah.selfdev.evolution v1 (jsonl stdin/stdout)", meta_file="selfdev_evolution_runtime.json")
    mgr.register("usage", kind="usage", process_isolated=True, entrypoint="noah.selfdev_worker:main", protocol="noah.selfdev v1 (jsonl stdin/stdout)", meta_file="selfdev_usage_runtime.json")
    mgr.register("remote", kind="remote", process_isolated=True, entrypoint="noah.remote:main", protocol="http/websocket/local-api")
    mgr.register("gateway", kind="gateway", process_isolated=False, entrypoint="noah.gateway:GatewayDaemon", protocol="internal+messaging")
    mgr.register("index", kind="index", process_isolated=False, entrypoint="noah.fileindex:FileIndex", protocol="internal")
    mgr.register("voice", kind="voice", process_isolated=False, entrypoint="noah.core_voice_runtime:VoiceService", protocol="internal")
    try:
        core._kernel_manager = mgr
    except Exception:
        pass
    set_current_kernel_manager(mgr)
    return mgr


def snapshot_for_core(core: Any, name: str) -> dict[str, Any] | None:
    mgr = getattr(core, "_kernel_manager", None)
    if not isinstance(mgr, CoreKernelManager):
        mgr = get_current_kernel_manager()
    if not isinstance(mgr, CoreKernelManager):
        return None
    return mgr.snapshot(name)
