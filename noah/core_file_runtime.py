"""File-index actions exposed by the Noah core bus facade."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any


def get_fileindex(
    core: Any,
    *,
    file_index_factory: Callable[..., Any],
    app_data_dir: Callable[..., Any],
) -> Any:
    """Return the core's file index, creating and registering it on demand."""
    self = core
    if getattr(self, "_fileindex", None) is None:
        self._fileindex = file_index_factory(
            app_data_dir() / "fileindex.db",
            cfg=self._config.get("files"),
        )
        try:
            from noah.actions.files import set_file_index
            set_file_index(self._fileindex)
        except Exception:
            pass
    return self._fileindex


def files_action(
    core: Any,
    action: str,
    message: dict,
    *,
    journal_log: Callable[..., Any],
) -> dict:
    """Handle FileIndex-backed status, scan, search, and open requests."""
    self = core
    try:
        index = self._get_fileindex()
        if action == "files.status":
            return {"status": index.status()}
        if action == "files.rescan":
            index.rescan(rebuild=True)
            return {"status": index.status(), "items": []}
        if action in ("files.search", "files.smart_search"):
            query = str(message.get("query", "") or "")
            current_dir = str(message.get("current_dir", "") or "").strip()
            only_folder = message.get("scope") == "folder"
            smart = action == "files.smart_search" and not only_folder
            # An incomplete scoped request must not become a global search.
            invalid_folder = only_folder and (not current_dir or not Path(current_dir).is_absolute())
            outside_index = (only_folder and not invalid_folder and hasattr(index, "folder_overlaps_search_roots")
                             and not index.folder_overlaps_search_roots(current_dir))
            if invalid_folder or outside_index:
                files = []
            else:
                if current_dir and hasattr(index, "scan_folder"):
                    index.scan_folder(current_dir, max_depth=2, limit_files=400)
                if only_folder:
                    files = index.search(query, limit=50, folder=current_dir)
                elif smart and hasattr(index, "smart_search"):
                    files = index.smart_search(query, limit=50)
                else:
                    files = index.search(query, limit=50)
            return {
                "items": [
                    {
                        "path": item["path"],
                        "name": item.get("name", ""),
                        "dir": item.get("dir", ""),
                        "size": item.get("size", 0),
                    }
                    for item in files
                ],
                "status": index.status(),
                "smart": smart,
                **({"smart_query": query} if smart else {}),
                **({"folder_outside_index": True} if outside_index else {}),
            }
        if action == "files.open":
            path = str(message.get("path", "") or "")
            self._open_path(path)
            return {"status": {"opened": path}, "items": []}
    except Exception as exc:
        journal_log(
            "ядро",
            "files_action_error",
            detail=f"{action}: {type(exc).__name__}: {exc}",
            level="e",
        )
        return {"items": [], "status": {"error": str(exc)}, "smart": False}
    return {"items": [], "status": {}, "smart": False}


def open_path(path: str) -> None:
    """Open an existing file or directory using the host system's default app."""
    import os as os_module
    import subprocess

    try:
        if not path:
            return
        target = Path(path)
        if not target.exists():
            return
        if target.is_dir():
            if os_module.name == "nt":
                subprocess.Popen(["explorer", str(target)], creationflags=0x08000000)
            else:
                subprocess.Popen(["xdg-open", str(target)])
        elif os_module.name == "nt":
            os_module.startfile(str(target))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(target)])
    except Exception:
        pass
