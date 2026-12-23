"""Profile-scoped entry points around the standalone Folder RAG store."""
from __future__ import annotations

import hashlib
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from noah.folder_rag import FolderRAGStore

_PROFILE: ContextVar[str | None] = ContextVar("folder_rag_profile", default=None)
_LOCK = threading.RLock()


@contextmanager
def folder_rag_scope(profile: str | None):
    token = _PROFILE.set(profile)
    try:
        yield
    finally:
        _PROFILE.reset(token)


def active_folder_rag_profile() -> str:
    profile = _PROFILE.get()
    if profile is None:
        from noah.config import load
        profile = (load(strict_policy=True).get("profiles") or {}).get("active")
    return str(profile or "default")


def profile_rag_path(data_dir: Path, profile: str) -> Path:
    key = hashlib.sha256(str(profile or "default").encode("utf-8")).hexdigest()
    return Path(data_dir) / "folder-rag-profiles" / f"{key}.sqlite3"


@contextmanager
def open_profile_rag(data_dir: Path, profile: str):
    with _LOCK:
        store = FolderRAGStore(profile_rag_path(data_dir, profile))
        try:
            yield store
        finally:
            store.close()


def _check_offline(path: Path) -> None:
    # Never move a database independently of a live or unrecovered journal.
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise OSError("Folder RAG index has an active or unrecovered journal")


def rename_profile_rag(data_dir: Path, old: str, new: str) -> None:
    with _LOCK:
        source = profile_rag_path(data_dir, old)
        target = profile_rag_path(data_dir, new)
        if source == target:
            return
        _check_offline(source)
        _check_offline(target)
        if not source.exists():
            return  # No index, or an earlier retry already moved it.
        if target.exists():
            raise FileExistsError("Folder RAG destination already exists")
        source.rename(target)


def delete_profile_rag(data_dir: Path, profile: str) -> None:
    with _LOCK:
        path = profile_rag_path(data_dir, profile)
        _check_offline(path)
        path.unlink(missing_ok=True)
