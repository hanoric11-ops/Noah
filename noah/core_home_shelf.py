"""Shared-file shelf actions for the home and island surfaces."""
from __future__ import annotations

from typing import Any


def handle_home_shelf(message: dict, act: str, *, path_class: Any) -> dict | None:
    """Handle shelf operations, returning None for unrelated home actions."""
    Path = path_class
    if act in ("shelf_add", "shelf_list", "shelf_clear", "shelf_remove"):
        from noah.remote import _share_dir, list_shared_files, remove_shared_file, stage_file_to_share

        def _host_shelf() -> list[dict]:
            sdir = _share_dir()
            out_s: list[dict] = []
            for it in list_shared_files():
                d = dict(it)
                nm = str(d.get("name") or "")
                if nm and not d.get("path"):
                    cand = sdir / nm
                    if cand.is_file():
                        d["path"] = str(cand)
                out_s.append(d)
            return out_s

        if act == "shelf_add":
            raw_paths = message.get("paths")
            if raw_paths is None:
                raw_paths = [message.get("path")] if message.get("path") else []
            elif isinstance(raw_paths, (str, Path)):
                raw_paths = [raw_paths]
            added, errors = [], []
            if not isinstance(raw_paths, (list, tuple)):
                raw_paths = []
                errors.append("Ожидался список путей к файлам")
            for p in raw_paths:
                if not isinstance(p, (str, Path)) or not str(p).strip():
                    errors.append("Некорректный путь к файлу")
                    continue
                sr = stage_file_to_share(p)
                if sr.get("ok"):
                    added.append(sr)
                else:
                    errors.append(str(sr.get("error") or p))
            return {
                "ok": bool(added) or not errors,
                "action": act,
                "added": added,
                "errors": errors,
                "shelf": _host_shelf(),
            }

        if act == "shelf_list":
            return {"ok": True, "action": act, "shelf": _host_shelf()}

        name = str(message.get("name") or "").strip()
        if act == "shelf_remove":
            r = remove_shared_file(name) if name else {"ok": False, "error": "Укажите имя файла"}
            return {"ok": bool(r.get("ok")), "action": act, **r, "shelf": _host_shelf()}
        if name:
            r = remove_shared_file(name)
            return {"ok": bool(r.get("ok")), "action": act, **r, "shelf": _host_shelf()}
        removed, errors = 0, []
        for it in list_shared_files():
            filename = str(it.get("name") or "")
            result = remove_shared_file(filename)
            if result.get("ok"):
                removed += 1
            else:
                errors.append(str(result.get("error") or filename))
        return {"ok": not errors, "action": act, "removed": removed, "errors": errors,
                "shelf": _host_shelf()}

    return None
