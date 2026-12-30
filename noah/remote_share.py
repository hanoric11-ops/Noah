"""Перенесено verbatim / хуки для разрыва импортных циклов remote-стека."""
from __future__ import annotations
import hashlib
import os
import re
import threading
from pathlib import Path

from noah.paths import app_data_dir

MAX_SHARE_BYTES = 25 * 1024 * 1024
MAX_SHARE_FILES = 100
_FORBIDDEN_SHARE_EXTS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf",
    ".scr", ".msi", ".dll", ".sys", ".com", ".pif", ".sh", ".hta",
}
_WIN_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


_SHARE_WRITE_LOCK = threading.Lock()


def shelf_at_capacity(target: Path, limit: int) -> bool:
    return not target.is_file() and sum(
        entry.is_file() and not entry.name.startswith(".") for entry in target.parent.iterdir()
    ) >= limit


def save_share_bytes(target: Path, data: bytes, *, exclusive: bool, limit: int) -> tuple[int, str]:
    """Serialize capacity checks with desktop staging and other LAN uploads."""
    from tempfile import NamedTemporaryFile

    with _SHARE_WRITE_LOCK:
        try:
            if exclusive and (target.exists() or target.is_symlink()):
                raise FileExistsError(target)
            if shelf_at_capacity(target, limit):
                return 400, f"Лимит папки обмена ({limit} файлов)."
            if exclusive:
                stream = target.open("xb")
                try:
                    with stream:
                        stream.write(data)
                except OSError:
                    # Only remove the entry if our exclusive open succeeded.
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
            else:
                temporary = None
                try:
                    with NamedTemporaryFile(dir=target.parent, prefix=".upload-", delete=False) as stream:
                        temporary = Path(stream.name)
                        stream.write(data)
                    temporary.replace(target)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
        except FileExistsError:
            return 409, "Файл с таким именем уже существует."
        except OSError:
            return 500, "Не удалось сохранить файл."
    return 200, ""


def _share_dir() -> Path:
    d = Path(app_data_dir()) / "share"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_share_name(raw_name: str) -> tuple[bool, str, str]:
    """Нормализовать имя файла для локального LAN-обмена (PairDrop)."""
    raw = str(raw_name or "")
    if "\x00" in raw:
        return False, "", "Недопустимый нулевой байт в имени файла."
    name = os.path.basename(raw.replace("\\", "/")).strip()
    if not name or name in (".", "..") or name.startswith("."):
        return False, "", "Недопустимое имя файла."
    cleaned = re.sub(r"[^A-Za-zА-Яа-яЁё0-9._\-\s()]", "_", name).strip()
    if not cleaned or cleaned in (".", ".."):
        return False, "", "Имя файла пустое после нормализации."
    stem, ext_raw = os.path.splitext(cleaned)
    if stem.strip().upper() in _WIN_RESERVED_NAMES:
        return False, "", f"Зарезервированное системное имя файла «{stem}»."
    ext = ext_raw.lower()
    if ext in _FORBIDDEN_SHARE_EXTS:
        return False, "", f"Расширение «{ext}» запрещено политикой LAN-обмена."
    return True, cleaned[:120], ""


def list_shared_files(*, share_dir: Path | None = None, skip_links: bool = False) -> list[dict]:
    """Список файлов в локальной папке LAN/удалённого обмена data/share/."""
    sdir = Path(share_dir) if share_dir is not None else _share_dir()
    items = []
    for entry in sorted(sdir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        try:
            if skip_links and (entry.is_symlink() or entry.resolve().parent != sdir.resolve()):
                continue
            st = entry.stat()
            h = hashlib.sha256()
            with entry.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            items.append({
                "name": entry.name,
                "size": int(st.st_size),
                "mtime": round(float(st.st_mtime), 2),
                "sha256": h.hexdigest()[:16],
            })
        except OSError:
            continue
    return items


_FORBIDDEN_STAGE_NAMES = frozenset({
    "noah.token", "config.json", "secrets.json", ".env", "credentials.json",
    "supervisor_ipc.json", "selfdev_evolution_runtime.json", "selfdev_usage_runtime.json",
    "main_runtime.json",
    "access.json",
})
_FORBIDDEN_STAGE_EXTS = frozenset({
    ".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12", ".pfx",
})
