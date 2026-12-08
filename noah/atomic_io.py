"""Крэш- и Windows-безопасная атомарная запись текстовых и JSON-файлов.

Паттерн: запись во временный sibling-файл ``<target>.tmp-<pid>-<seq>`` с
атомарным ``os.replace()`` и короткими ретраями при транзиентной блокировке
файла на Windows (антивирус / Windows Search / индексатор).
"""
from __future__ import annotations

import errno
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

_SEQ_LOCK = threading.Lock()
_SEQ_COUNTER = 0

_RETRY_DELAYS_S = (0.01, 0.03, 0.09)
_TRANSIENT_ERRNOS = {
    errno.ENOENT,
    errno.EPERM,
    errno.EACCES,
    errno.EBUSY,
}
_TRANSIENT_WINERRORS = {5, 32, 33}  # ERROR_ACCESS_DENIED, SHARING_VIOLATION, LOCK_VIOLATION


def _next_seq() -> int:
    global _SEQ_COUNTER
    with _SEQ_LOCK:
        _SEQ_COUNTER += 1
        return _SEQ_COUNTER


def _is_transient_fs_error(exc: BaseException) -> bool:
    if isinstance(exc, (PermissionError, FileNotFoundError)):
        return True
    if isinstance(exc, OSError):
        if getattr(exc, "errno", None) in _TRANSIENT_ERRNOS:
            return True
        if getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS:
            return True
    return False


def atomic_write_text(file_path: str | Path, content: str, encoding: str = "utf-8") -> Path:
    """Атомарно записать текст в ``file_path`` с ретраями при транзиентных блокировках."""
    target = Path(file_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = str(content if content is not None else "")

    for attempt in range(len(_RETRY_DELAYS_S) + 1):
        tmp = target.parent / f"{target.name}.tmp-{os.getpid()}-{_next_seq()}"
        try:
            tmp.write_text(text, encoding=encoding)
            os.replace(tmp, target)
            return target
        except Exception as exc:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            if not _is_transient_fs_error(exc) or attempt >= len(_RETRY_DELAYS_S):
                raise
            time.sleep(_RETRY_DELAYS_S[attempt])
    return target


def atomic_write_json(file_path: str | Path, data: Any, *, indent: int = 2) -> Path:
    """Атомарно сериализовать и записать JSON в ``file_path``."""
    payload = json.dumps(data, ensure_ascii=False, indent=indent)
    return atomic_write_text(file_path, payload, encoding="utf-8")
