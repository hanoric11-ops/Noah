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

from noah.cores.adapters import (
    HandleKernelAdapter,
    KernelAdapter,
    MainProcessAdapter,
    SupervisorProcAdapter,
    _pid_alive,
    _safe_pid,
)


_KNOWN_KERNEL_NAMES = {
    "main", "supervisor", "selfdev", "usage", "gateway", "index", "voice", "remote",
}


class CoreKernelManager:
    """Tracks live kernel/component adapters/handles and produces non-secret snapshots."""

    def __init__(self, *, data_dir: str | Path | None = None) -> None:
        self.data_dir = str(Path(data_dir).expanduser().resolve()) if data_dir else None
        self._adapters: dict[str, Any] = {}
        self._meta: dict[str, dict[str, Any]] = {}
        self._started_at = time.time()
        self._component_names: set[str] = set()
        # Health-tick backoff (no aggressive restart loops).
        self._health_last_attempt: dict[str, float] = {}
        self._health_backoff_s: dict[str, float] = {}
        self._health_failures: dict[str, int] = {}
        self._health_last_ok_ts: dict[str, float] = {}
        self._health_last_error: dict[str, str] = {}
        self._health_last_result: dict[str, Any] | None = None

    def _ensure_adapter(self, name: str) -> Any:
        key = str(name or "").strip().lower()
        if not key:
            raise ValueError("kernel name is empty")
        adapter = self._adapters.get(key)
        if adapter is not None:
            return adapter
        meta = self._meta.get(key, {})
        if key == "main":
            adapter = MainProcessAdapter()
        elif key == "supervisor":
            adapter = SupervisorProcAdapter()
        else:
            adapter = HandleKernelAdapter(
                key,
                None,
                kind=str(meta.get("kind") or ""),
                process_isolated=bool(meta.get("process_isolated", True)),
                entrypoint=str(meta.get("entrypoint") or ""),
                protocol=str(meta.get("protocol") or ""),
                meta_file=str(meta.get("meta_file") or ""),
            )
        # Apply known meta.
        for attr in ("kind", "process_isolated", "entrypoint", "protocol", "meta_file"):
            if attr in meta and hasattr(adapter, attr):
                try:
                    setattr(adapter, attr, meta[attr])
                except Exception:
                    pass
        self._adapters[key] = adapter
        return adapter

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
        # Allow passing an adapter as handle for convenience.
        if isinstance(handle, KernelAdapter):
            handle.name = key or handle.name
            self.register_adapter(handle)
            handle = None
        meta = self._meta.setdefault(key, {})
        meta.update({
            "name": key,
            "kind": str(kind or meta.get("kind") or ""),
            "process_isolated": bool(process_isolated),
            "entrypoint": str(entrypoint or meta.get("entrypoint") or ""),
            "protocol": str(protocol or meta.get("protocol") or ""),
            "meta_file": str(meta_file or meta.get("meta_file") or ""),
        })
        adapter = self._ensure_adapter(key)
        # Update adapter metadata.
        if hasattr(adapter, "kind") and meta.get("kind"):
            adapter.kind = meta["kind"]
        if hasattr(adapter, "process_isolated"):
            adapter.process_isolated = bool(meta.get("process_isolated", True))
        if hasattr(adapter, "entrypoint") and meta.get("entrypoint"):
            adapter.entrypoint = meta["entrypoint"]
        if hasattr(adapter, "protocol") and meta.get("protocol"):
            adapter.protocol = meta["protocol"]
        if hasattr(adapter, "meta_file") and meta.get("meta_file"):
            adapter.meta_file = meta["meta_file"]

        if handle is not None:
            self.set_handle(key, handle)
        elif key == "main":
            # ensure adapter exists
            pass

    def register_adapter(self, adapter: Any) -> None:
        name = str(getattr(adapter, "name", "") or "").strip().lower()
        if not name:
            return
        self._adapters[name] = adapter
        meta = self._meta.setdefault(name, {"name": name})
        for attr in ("kind", "process_isolated", "entrypoint", "protocol", "meta_file"):
            if hasattr(adapter, attr):
                val = getattr(adapter, attr)
                if val != "" and val is not None:
                    meta[attr] = val

    def bootstrap_known_kernels(self) -> None:
        """Register static metadata for known kernels (no handles, non-secret).

        This keeps manager status/control surfaces consistent before runtime
        handles are attached. Fails soft per-kernel.
        """
        try:
            from noah.cores import all_cores
            descs = list(all_cores())
        except Exception:
            descs = []
        for desc in descs:
            try:
                name = str(getattr(desc, "name", "") or "").strip().lower()
                if not name:
                    continue
                meta_file = ""
                # Preserve known runtime-meta filenames for specific kernels.
                # (non-secret filenames only)
                default_meta = {
                    "supervisor": "supervisor_ipc.json",
                    "selfdev": "selfdev_evolution_runtime.json",
                    "usage": "selfdev_usage_runtime.json",
                }
                meta_file = default_meta.get(name, "")
                self.register(
                    name,
                    None,
                    kind=str(getattr(desc, "kind", "") or name),
                    process_isolated=bool(getattr(desc, "process_isolated", True)),
                    entrypoint=str(getattr(desc, "entrypoint", "") or ""),
                    protocol=str(getattr(desc, "protocol", "") or ""),
                    meta_file=meta_file,
                )
            except Exception:
                continue
        # Ensure main is always present.
        try:
            self.register("main", None, kind="main", process_isolated=True,
                          entrypoint="noah.core:main", protocol="ws-bus+internal")
        except Exception:
            pass

    def register_component(
        self,
        name: str,
        handle: Any = None,
        *,
        kind: str = "component",
        process_isolated: bool = False,
        entrypoint: str = "",
        protocol: str = "",
        meta_file: str = "",
    ) -> None:
        """Register a non-kernel runtime component using the same snapshot pattern."""
        key = str(name or "").strip().lower()
        if not key:
            return
        self._component_names.add(key)
        # Use read-only adapter for components to prevent accidental lifecycle control.
        try:
            from noah.cores.adapters import ReadOnlyHandleAdapter
            self.register_adapter(ReadOnlyHandleAdapter(
                key, handle, kind=kind or "component",
                process_isolated=process_isolated, entrypoint=entrypoint,
                protocol=protocol, meta_file=meta_file,
            ))
        except Exception:
            # Fallback to generic registration.
            self.register(
                key,
                handle,
                kind=kind or "component",
                process_isolated=process_isolated,
                entrypoint=entrypoint,
                protocol=protocol,
                meta_file=meta_file,
            )

    def component_names(self) -> list[str]:
        return sorted(self._component_names)

    def component_snapshots(self) -> dict[str, dict[str, Any]]:
        return {name: self.snapshot(name) for name in self.component_names()}

    def health_report(self) -> dict[str, Any]:
        """Compact non-secret health/backoff report for diagnostics."""
        kernels = {}
        names = set(self._health_last_attempt.keys()) | set(self._health_backoff_s.keys()) | set(self._health_failures.keys()) | {"supervisor", "selfdev", "usage"}
        for name in sorted(names):
            kernels[name] = {
                "name": name,
                "failures": int(self._health_failures.get(name, 0) or 0),
                "backoff_s": float(self._health_backoff_s.get(name, 0.0) or 0.0),
                "last_attempt_ts": float(self._health_last_attempt.get(name, 0.0) or 0.0),
                "last_ok_ts": float(self._health_last_ok_ts.get(name, 0.0) or 0.0),
                "last_error": str(self._health_last_error.get(name, "") or "")[:200],
            }
        last = self._health_last_result if isinstance(self._health_last_result, dict) else None
        return {
            "ok": True,
            "kernels": kernels,
            "last_tick_ts": float((last or {}).get("ts", 0.0) or 0.0),
        }

    def health_tick(self, names: list[str] | tuple[str, ...] | None = None, *, now: float | None = None) -> dict[str, Any]:
        """Safe periodic health tick for process kernels.

        - Idempotent: uses ensure_running (no-op if already running).
        - Backoff on failures (per kernel, capped) to avoid aggressive loops.
        - Never controls main.
        """
        ts = time.time() if now is None else float(now)
        targets = list(names) if names else ["supervisor", "selfdev", "usage"]
        results: dict[str, Any] = {}
        for name in targets:
            key = str(name or "").strip().lower()
            if not key or key == "main":
                continue
            backoff = float(self._health_backoff_s.get(key, 0.0) or 0.0)
            last = float(self._health_last_attempt.get(key, 0.0) or 0.0)
            if backoff > 0 and (ts - last) < backoff:
                results[key] = {"ok": True, "skipped": "backoff", "backoff_s": backoff, "name": key}
                continue
            self._health_last_attempt[key] = ts
            try:
                res = self.ensure_running(key)
            except Exception as e:
                res = {"ok": False, "name": key, "op": "ensure_running", "error": f"{type(e).__name__}: {e}"}
            results[key] = res
            ok = bool(isinstance(res, dict) and res.get("ok"))
            # noop/already_running/not_startable are ok and should reset backoff.
            if ok:
                self._health_failures[key] = 0
                self._health_backoff_s[key] = 0.0
                self._health_last_ok_ts[key] = ts
                self._health_last_error.pop(key, None)
            else:
                fails = int(self._health_failures.get(key, 0) or 0) + 1
                self._health_failures[key] = fails
                self._health_backoff_s[key] = min(300.0, 15.0 * (2 ** min(fails - 1, 5)))
                err = ""
                if isinstance(res, dict):
                    err = str(res.get("error") or res.get("reason") or "")
                self._health_last_error[key] = err[:200]
        summary = {"ok": True, "ts": ts, "results": results}
        self._health_last_result = summary
        return summary

    def set_handle(self, name: str, handle: Any) -> None:
        key = str(name or "").strip().lower()
        if not key:
            return
        if key == "supervisor_proc":
            # Back-compat: supervisor process handle is tracked by supervisor adapter.
            sup = self._ensure_adapter("supervisor")
            if hasattr(sup, "set_proc"):
                sup.set_proc(handle)
            self._meta.setdefault("supervisor", {"name": "supervisor"})
            return
        adapter = self._ensure_adapter(key)
        if key == "supervisor":
            # Can be either ipc client or proc; prefer explicit methods.
            if hasattr(adapter, "set_ipc_client"):
                adapter.set_ipc_client(handle)
            # Also if it looks like a Popen/process, keep as proc.
            if handle is not None and hasattr(handle, "poll") and hasattr(handle, "pid"):
                if hasattr(adapter, "set_proc"):
                    adapter.set_proc(handle)
            return
        if hasattr(adapter, "set_handle"):
            adapter.set_handle(handle)
        else:
            # Generic fallback.
            self._meta.setdefault(key, {"name": key})

    def clear_handle(self, name: str, *, handle: Any = None) -> None:
        key = str(name or "").strip().lower()
        if not key:
            return
        if key == "supervisor_proc":
            sup = self._adapters.get("supervisor")
            if sup is not None and hasattr(sup, "set_proc"):
                if handle is None or getattr(sup, "_proc", None) is handle:
                    sup.set_proc(None)
            return
        adapter = self._adapters.get(key)
        if adapter is None:
            return
        if handle is not None and hasattr(adapter, "handle") and adapter.handle() is not handle:
            return
        if hasattr(adapter, "set_handle"):
            adapter.set_handle(None)
        if key == "supervisor":
            if hasattr(adapter, "set_ipc_client"):
                adapter.set_ipc_client(None)
            if hasattr(adapter, "set_proc"):
                adapter.set_proc(None)

    def get_handle(self, name: str) -> Any:
        key = str(name or "").strip().lower()
        if key == "supervisor_proc":
            sup = self._adapters.get("supervisor")
            return getattr(sup, "_proc", None) if sup is not None else None
        adapter = self._adapters.get(key)
        if adapter is None:
            return None
        if hasattr(adapter, "handle"):
            return adapter.handle()
        return None

    def snapshot(self, name: str) -> dict[str, Any]:
        key = str(name or "").strip().lower()
        meta = dict(self._meta.get(key) or {"name": key})
        adapter = self._adapters.get(key)
        if adapter is None and key == "main":
            adapter = self._ensure_adapter("main")
        if adapter is None:
            # Unknown / not registered yet.
            meta.setdefault("name", key)
            meta.setdefault("managed", False)
            meta.setdefault("source", "manager")
            if "pid_alive" not in meta and "pid" in meta:
                meta["pid_alive"] = _pid_alive(meta.get("pid"))
            return meta

        try:
            snap = adapter.snapshot()
        except Exception:
            snap = {"name": key, "managed": True, "source": "adapter_error"}
        if not isinstance(snap, dict):
            snap = {"name": key, "managed": True, "source": "adapter_error"}

        # Merge static meta (do not override live fields with empty meta).
        merged = {"name": key, **meta, **snap}
        merged["name"] = key
        if "pid_alive" not in merged:
            merged["pid_alive"] = _pid_alive(merged.get("pid"))
        return merged

    def snapshots(self) -> dict[str, dict[str, Any]]:
        names = set(self._meta.keys()) | set(self._adapters.keys()) | {"main"}
        return {name: self.snapshot(name) for name in sorted(names)}

    def _control_guard(self, name: str, op: str) -> dict[str, Any] | None:
        key = str(name or "").strip().lower()
        if not key:
            return {"ok": False, "name": key, "op": op, "error": "empty_name"}
        if key == "main" and op in ("start", "stop", "restart"):
            return {"ok": False, "name": key, "op": op, "error": "main_kernel_control_denied"}
        known = key in _KNOWN_KERNEL_NAMES or key in self._adapters or key in self._meta
        if not known:
            return {"ok": False, "name": key, "op": op, "error": "unknown_kernel"}
        return None

    def start_kernel(self, name: str) -> dict[str, Any]:
        op = "start"
        guard = self._control_guard(name, op)
        if guard:
            return guard
        key = str(name).strip().lower()
        adapter = self._ensure_adapter(key)
        return adapter.start()

    def stop_kernel(self, name: str) -> dict[str, Any]:
        op = "stop"
        guard = self._control_guard(name, op)
        if guard:
            return guard
        key = str(name).strip().lower()
        adapter = self._ensure_adapter(key)
        return adapter.stop()

    def restart_kernel(self, name: str) -> dict[str, Any]:
        op = "restart"
        guard = self._control_guard(name, op)
        if guard:
            return guard
        key = str(name).strip().lower()
        adapter = self._ensure_adapter(key)
        return adapter.restart()

    def ensure_running(self, name: str) -> dict[str, Any]:
        """Start kernel only when it is not already running. Safe/idempotent."""
        op = "ensure_running"
        key = str(name or "").strip().lower()
        if not key:
            return {"ok": False, "name": key, "op": op, "error": "empty_name"}
        known = key in _KNOWN_KERNEL_NAMES or key in self._adapters or key in self._meta
        if not known:
            return {"ok": False, "name": key, "op": op, "error": "unknown_kernel"}
        snap = self.snapshot(key)
        if key == "main":
            return {"ok": True, "name": key, "op": op, "already_running": True, "snapshot": snap}
        if bool(snap.get("running")):
            return {"ok": True, "name": key, "op": op, "already_running": True, "snapshot": snap}
        adapter = self._ensure_adapter(key)
        if not adapter.can_start():
            # Not startable by manager (e.g. in-process kernels) — report status, don't fail hard.
            return {"ok": True, "name": key, "op": op, "already_running": bool(snap.get("running")), "noop": True, "reason": "not_startable", "snapshot": snap}
        res = adapter.start()
        if isinstance(res, dict):
            res["op"] = op
        return res

    def control_kernel(self, name: str, op: str) -> dict[str, Any]:
        op_n = str(op or "").strip().lower()
        key = str(name or "").strip().lower()
        if op_n == "status":
            if not key:
                return {"ok": False, "name": key, "op": op_n, "error": "empty_name"}
            known = key in _KNOWN_KERNEL_NAMES or key in self._adapters or key in self._meta
            if not known:
                return {"ok": False, "name": key, "op": op_n, "error": "unknown_kernel"}
            return {"ok": True, "name": key, "op": op_n, "snapshot": self.snapshot(key)}
        if op_n == "start":
            return self.start_kernel(name)
        if op_n == "stop":
            return self.stop_kernel(name)
        if op_n == "restart":
            return self.restart_kernel(name)
        if op_n == "ensure_running":
            return self.ensure_running(name)
        return {"ok": False, "name": key, "op": op_n, "error": "unsupported_op"}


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
    # Pre-register known kernels from static registry (non-secret metadata only).
    mgr.bootstrap_known_kernels()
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
