"""Координационная таблица аренды файлов для параллельных под-агентов Ноя.

Если несколько под-агентов / задач работают в одном общем каталоге (без
отдельных git worktrees), первый агент «берёт в аренду» путь файла на время
правки, а второй получает честный конфликт (кто держит и сколько минут
осталось) вместо тихой перезаписи чужих изменений.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path


DEFAULT_LEASE_TTL_S = 1800.0  # 30 минут


def file_lease_key(path: str | Path) -> str:
    """Канонический ключ пути: раскрывает симлинки и учитывает регистр Windows/macOS."""
    raw = str(path or "").strip()
    p = Path(raw)
    try:
        resolved = str(p.resolve(strict=False))
    except OSError:
        try:
            resolved = str(p.parent.resolve(strict=False) / p.name)
        except OSError:
            resolved = raw
    if os.name == "nt" or sys.platform == "darwin":
        return resolved.lower()
    return resolved


@dataclass(frozen=True)
class FileLease:
    key: str
    path: str
    task_id: str
    label: str
    acquired_at: float
    expires_at: float


@dataclass(frozen=True)
class LeaseClaimResult:
    granted: bool
    path: str
    key: str
    holder_task_id: str = ""
    holder_label: str = ""
    expires_at: float = 0.0
    minutes_left: int = 0


class FileLeaseTable:
    """Потокобезопасная таблица активных файловых аренд с TTL."""

    def __init__(self, default_ttl_s: float = DEFAULT_LEASE_TTL_S) -> None:
        self._lock = threading.Lock()
        self._leases: dict[str, FileLease] = {}
        self._default_ttl_s = max(5.0, float(default_ttl_s))

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, v in self._leases.items() if v.expires_at <= now]
        for k in expired:
            self._leases.pop(k, None)

    def claim(
        self,
        path: str | Path,
        task_id: str,
        *,
        label: str = "",
        ttl_s: float | None = None,
        now: float | None = None,
    ) -> LeaseClaimResult:
        """Взять файл в аренду для ``task_id`` или вернуть информацию о конфликте."""
        t = time.time() if now is None else float(now)
        tid = str(task_id or "").strip()
        if not tid:
            raise ValueError("task_id must not be empty")
        dur = self._default_ttl_s if ttl_s is None else max(1.0, float(ttl_s))
        key = file_lease_key(path)
        raw_path = str(path)

        with self._lock:
            self._prune_locked(t)
            cur = self._leases.get(key)
            if cur is not None and cur.task_id != tid:
                rem_s = max(1.0, cur.expires_at - t)
                mins = max(1, int((rem_s + 59.0) // 60.0))
                return LeaseClaimResult(
                    granted=False,
                    path=raw_path,
                    key=key,
                    holder_task_id=cur.task_id,
                    holder_label=cur.label,
                    expires_at=cur.expires_at,
                    minutes_left=mins,
                )
            exp = t + dur
            self._leases[key] = FileLease(
                key=key,
                path=raw_path,
                task_id=tid,
                label=str(label or tid),
                acquired_at=t if cur is None else cur.acquired_at,
                expires_at=exp,
            )
            return LeaseClaimResult(
                granted=True,
                path=raw_path,
                key=key,
                holder_task_id=tid,
                holder_label=str(label or tid),
                expires_at=exp,
                minutes_left=max(1, int((dur + 59.0) // 60.0)),
            )

    def release_path(self, path: str | Path, task_id: str | None = None) -> bool:
        """Снять аренду с конкретного пути (опционально только если её держит ``task_id``)."""
        key = file_lease_key(path)
        with self._lock:
            cur = self._leases.get(key)
            if cur is None:
                return False
            if task_id is not None and cur.task_id != str(task_id):
                return False
            self._leases.pop(key, None)
            return True

    def release_task(self, task_id: str) -> int:
        """Снять все аренды, принадлежащие задаче ``task_id``."""
        tid = str(task_id or "").strip()
        if not tid:
            return 0
        with self._lock:
            keys = [k for k, v in self._leases.items() if v.task_id == tid]
            for k in keys:
                self._leases.pop(k, None)
            return len(keys)

    def list_leases(self, now: float | None = None) -> list[dict]:
        t = time.time() if now is None else float(now)
        with self._lock:
            self._prune_locked(t)
            return [
                {
                    "path": v.path,
                    "task_id": v.task_id,
                    "label": v.label,
                    "expires_at": v.expires_at,
                    "minutes_left": max(1, int(((v.expires_at - t) + 59.0) // 60.0)),
                }
                for v in self._leases.values()
            ]
