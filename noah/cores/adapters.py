"""Runtime adapters for Noah kernels.

Adapters provide a common non-secret snapshot/lifecycle view over heterogeneous
kernel handles (in-process objects, subprocesses, current process).
They do not replace IPC protocols and must not expose secrets.
"""
from __future__ import annotations

import os
import time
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


class KernelAdapter:
    """Base adapter."""

    name: str = ""
    kind: str = ""
    process_isolated: bool = True
    entrypoint: str = ""
    protocol: str = ""
    meta_file: str = ""

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "managed": True,
            "source": "adapter",
        }

    def handle(self) -> Any:
        return None


class MainProcessAdapter(KernelAdapter):
    name = "main"
    kind = "main"
    process_isolated = True
    entrypoint = "noah.core:main"
    protocol = "ws-bus+internal"

    def __init__(self) -> None:
        self._started_at = time.time()

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "managed": True,
            "source": "live_handle",
            "running": True,
            "pid": os.getpid(),
            "pid_alive": True,
            "uptime_s": max(0.0, time.time() - self._started_at),
        }


class HandleKernelAdapter(KernelAdapter):
    """Adapter over an object exposing status()/running/pid."""

    def __init__(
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
        self.name = str(name)
        self._handle = handle
        self.kind = str(kind or "")
        self.process_isolated = bool(process_isolated)
        self.entrypoint = str(entrypoint or "")
        self.protocol = str(protocol or "")
        self.meta_file = str(meta_file or "")

    def set_handle(self, handle: Any) -> None:
        self._handle = handle

    def handle(self) -> Any:
        return self._handle

    def snapshot(self) -> dict[str, Any]:
        h = self._handle
        if h is None:
            return {
                "name": self.name,
                "kind": self.kind,
                "managed": True,
                "source": "adapter",
                "running": False,
            }

        status_fn = getattr(h, "status", None)
        if callable(status_fn):
            try:
                raw = status_fn()
                if isinstance(raw, dict):
                    out: dict[str, Any] = {
                        "name": self.name,
                        "kind": self.kind or str(raw.get("kind") or ""),
                        "managed": True,
                        "source": "live_handle",
                    }
                    for k in (
                        "running", "pid", "pid_alive", "profile", "closed",
                        "start_failures", "restart_pending", "enabled", "paused",
                        "monitor_os", "active", "uptime_s", "last_error", "restart_count",
                    ):
                        if k in raw:
                            out[k] = raw[k]
                    if "pid_alive" not in out:
                        out["pid_alive"] = _pid_alive(out.get("pid"))
                    return out
            except Exception:
                pass

        pid = _safe_pid(getattr(h, "pid", None))
        running = getattr(h, "running", None)
        if running is None and hasattr(h, "poll"):
            try:
                running = h.poll() is None
            except Exception:
                running = None
        if running is None and hasattr(h, "is_alive"):
            try:
                running = bool(h.is_alive())
            except Exception:
                running = None

        out = {
            "name": self.name,
            "kind": self.kind,
            "managed": True,
            "source": "live_handle" if (pid is not None or running is not None) else "adapter",
            "pid": pid,
            "running": bool(running) if running is not None else None,
        }
        out["pid_alive"] = _pid_alive(pid)
        return out


class SupervisorProcAdapter(KernelAdapter):
    """Adapter for the supervisor worker process handle (Popen)."""

    name = "supervisor"
    kind = "supervisor"
    process_isolated = True
    entrypoint = "noah.supervisor_worker:main"
    protocol = "noah.supervisor ipc v1"
    meta_file = "supervisor_ipc.json"

    def __init__(self, proc: Any = None, ipc_client: Any = None) -> None:
        self._proc = proc
        self._ipc_client = ipc_client

    def set_proc(self, proc: Any) -> None:
        self._proc = proc

    def set_ipc_client(self, client: Any) -> None:
        self._ipc_client = client

    def handle(self) -> Any:
        return self._proc or self._ipc_client

    def snapshot(self) -> dict[str, Any]:
        proc = self._proc
        if proc is not None:
            pid = _safe_pid(getattr(proc, "pid", None))
            alive = None
            try:
                alive = proc.poll() is None
            except Exception:
                alive = _pid_alive(pid)
            return {
                "name": self.name,
                "kind": self.kind,
                "managed": True,
                "source": "live_handle",
                "pid": pid,
                "running": bool(alive) if alive is not None else None,
                "pid_alive": bool(alive) if alive is not None else _pid_alive(pid),
                "has_ipc_client": self._ipc_client is not None,
            }
        # No proc handle (attached to existing supervisor) - no live process snapshot.
        return {
            "name": self.name,
            "kind": self.kind,
            "managed": True,
            "source": "adapter",
            "running": None,
            "has_ipc_client": self._ipc_client is not None,
        }
