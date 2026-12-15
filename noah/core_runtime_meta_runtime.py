"""Main-core runtime metadata file (``main_runtime.json``) lifecycle.

The file is a cross-component contract: ``noah.cores.runtime.
probe_runtime_status`` reads it for main-core liveness and remote sync
excludes it from transfers. The format (core/kind/protocol/
protocol_version/pid/started_at/data_dir), the atomic tmp+replace write
with best-effort posix 0600 mode, and the pid-guarded removal must not
change. All operations are best-effort and never raise.
"""
from __future__ import annotations

import json
from typing import Any


def runtime_meta_path(core: Any, *, path_class, app_data_dir_fn):
    """Resolve ``main_runtime.json`` under the core data dir (None when unknown)."""
    data_dir = getattr(core, "_data_dir", None)
    if data_dir is None:
        try:
            data_dir = path_class(app_data_dir_fn())
        except Exception:
            return None
    return path_class(data_dir) / "main_runtime.json"


def write_main_runtime_meta(core: Any, *, os_module, time_module) -> None:
    """Atomically write ``main_runtime.json``; swallows every error."""
    self = core
    path = self._main_runtime_meta_path()
    if path is None:
        return
    meta = {
        "core": "main",
        "kind": "main",
        "protocol": "noah.bus",
        "protocol_version": 1,
        "pid": os_module.getpid(),
        "started_at": time_module.time(),
        "data_dir": str(getattr(self, "_data_dir", "") or ""),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        if os_module.name != "nt":
            try:
                os_module.chmod(tmp, 0o600)
            except OSError:
                pass
        tmp.replace(path)
    except Exception:
        pass


def remove_main_runtime_meta(core: Any, *, os_module) -> None:
    """Remove ``main_runtime.json`` unless it belongs to another pid."""
    self = core
    path = self._main_runtime_meta_path()
    if path is None:
        return
    try:
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                pid = data.get("pid")
                if pid is not None and int(pid) != int(os_module.getpid()):
                    return
        except Exception:
            pass
        path.unlink()
    except Exception:
        pass
