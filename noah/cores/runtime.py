"""Best-effort runtime probes for registered Noah cores.

These probes are intentionally conservative: they report only non-secret
metadata (pid/port/started_at) and never return tokens or credentials.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def _pid_alive(pid: object) -> bool:
    try:
        pid_int = int(pid)
    except Exception:
        return False
    if pid_int <= 0:
        return False
    if os.name == "nt":
        # Unlike POSIX kill(pid, 0), Windows os.kill can terminate the process.
        import psutil

        return psutil.pid_exists(pid_int)
    try:
        os.kill(pid_int, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _probe_runtime_meta_file(
    root: Path | None,
    filename: str,
    *,
    missing_reason: str = "runtime_metadata_missing",
) -> dict[str, Any]:
    if root is None:
        return {"known": False, "reason": "data_dir_unavailable"}
    meta = _read_json(root / filename)
    if not meta:
        return {"known": False, "reason": missing_reason}
    pid = meta.get("pid")
    pid_int = None
    try:
        if pid is not None:
            pid_int = int(pid)
    except Exception:
        pid_int = None
    result: dict[str, Any] = {
        "known": True,
        "pid": pid_int,
        "pid_alive": _pid_alive(pid),
        "started_at": meta.get("started_at"),
        "protocol": meta.get("protocol"),
        "protocol_version": meta.get("protocol_version"),
    }
    profile = meta.get("profile")
    if isinstance(profile, str) and profile:
        result["profile"] = profile
    kind = meta.get("kind")
    if isinstance(kind, str) and kind:
        result["kind"] = kind
    return result


def probe_runtime_status(core_name: str, *, data_dir: str | Path | None = None) -> dict[str, Any]:
    """Return non-secret runtime hints for a core."""
    name = str(core_name or "").strip().lower()
    root = Path(data_dir).expanduser().resolve() if data_dir else None

    if name == "supervisor":
        if root is None:
            return {"known": False, "reason": "data_dir_unavailable"}
        meta = _read_json(root / "supervisor_ipc.json")
        if not meta:
            return {"known": False, "reason": "ipc_metadata_missing"}
        pid = meta.get("pid")
        return {
            "known": True,
            "pid": int(pid) if str(pid).isdigit() else pid if isinstance(pid, int) else None,
            "pid_alive": _pid_alive(pid),
            "port": meta.get("port"),
            "started_at": meta.get("started_at"),
            "core_pid": meta.get("core_pid"),
            "protocol": meta.get("protocol"),
            "protocol_version": meta.get("protocol_version"),
            "strict": bool(meta.get("strict", False)),
        }

    if name == "main":
        # Prefer metadata file so external callers (e.g. remote process) report
        # the real main core PID, not their own PID.
        meta = _read_json(root / "main_runtime.json") if root is not None else None
        if isinstance(meta, dict) and meta.get("pid") is not None:
            pid = meta.get("pid")
            return {
                "known": True,
                "pid": int(pid) if str(pid).lstrip("-").isdigit() else pid,
                "pid_alive": _pid_alive(pid),
                "started_at": meta.get("started_at"),
                "protocol": meta.get("protocol"),
                "protocol_version": meta.get("protocol_version"),
            }
        # Fallback: current process (best effort when running inside main).
        return {
            "known": True,
            "pid": os.getpid(),
            "pid_alive": True,
            "kind": "current_process",
        }

    if name == "selfdev":
        return _probe_runtime_meta_file(
            root, "selfdev_evolution_runtime.json",
            missing_reason="runtime_metadata_missing",
        )

    if name == "usage":
        return _probe_runtime_meta_file(
            root, "selfdev_usage_runtime.json",
            missing_reason="runtime_metadata_missing",
        )

    if name in ("remote", "gateway", "index", "voice"):
        return {"known": False, "reason": "in_process_or_managed_by_main_core"}

    return {"known": False, "reason": "unknown_core"}
