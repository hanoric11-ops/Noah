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
    try:
        os.kill(pid_int, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        # On Windows os.kill may behave differently; treat as unknown-but-present.
        return os.name == "nt"
    return True


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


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
            "pid": int(pid) if str(pid).isdigit() else None,
            "pid_alive": _pid_alive(pid),
            "port": meta.get("port"),
            "started_at": meta.get("started_at"),
            "core_pid": meta.get("core_pid"),
            "protocol": meta.get("protocol"),
            "protocol_version": meta.get("protocol_version"),
            "strict": bool(meta.get("strict", False)),
        }

    if name == "main":
        return {
            "known": True,
            "pid": os.getpid(),
            "pid_alive": True,
        }

    if name in ("selfdev", "usage"):
        # These workers are managed in-process by core/manager objects; without a
        # live manager reference we cannot truthfully report pid. Keep it explicit.
        return {"known": False, "reason": "runtime_handle_not_attached"}

    if name in ("remote", "gateway", "index", "voice"):
        return {"known": False, "reason": "in_process_or_managed_by_main_core"}

    return {"known": False, "reason": "unknown_core"}
