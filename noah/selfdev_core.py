"""Родительский IPC-клиент отдельного ядра паттернов саморазвития.

Ядро принимает только короткие идентификаторы функций/приложений и длительность
их активности. Содержимое окон, URL, аргументы действий, файлы и диалоги сюда
не передаются. Сбор отключён по умолчанию настройкой mind.usage_patterns.enabled.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from noah.selfdev_protocol import (
    MAX_MESSAGE_BYTES,
    PROTOCOL,
    PROTOCOL_VERSION,
    normalise_identifier,
)

_ROOT = Path(__file__).resolve().parent.parent
_ALLOWED_ENV = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA",
    "COMSPEC", "PATHEXT", "VIRTUAL_ENV",
)


class SelfDevCoreClient:
    """Запускает worker по необходимости и общается с ним через JSONL stdio."""

    def __init__(
        self,
        data_dir: str | Path,
        profile: str,
        *,
        enabled: bool = False,
        retention_days: int = 90,
        timeout_s: float = 1.0,
    ) -> None:
        self.enabled = bool(enabled)
        self.timeout_s = max(0.1, min(5.0, float(timeout_s)))
        base = Path(data_dir).expanduser().resolve()
        profile_key = hashlib.sha256(
            str(profile or "default").strip().casefold().encode("utf-8")
        ).hexdigest()
        self.db_path = base / "mind" / "selfdev_usage" / f"{profile_key}.sqlite3"
        self.retention_days = max(7, min(365, int(retention_days)))
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._request_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._next_id = 0
        self._closed = False

    @property
    def running(self) -> bool:
        proc = self._proc
        return bool(proc is not None and proc.poll() is None)

    def _worker_env(self, data_dir: Path) -> dict[str, str]:
        env = {key: os.environ[key] for key in _ALLOWED_ENV if os.environ.get(key)}
        env["NOAH_DATA_DIR"] = str(data_dir)
        return env

    def _spawn(self) -> bool:
        args = [
            "--db-path", str(self.db_path),
            "--retention-days", str(self.retention_days),
        ]
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--selfdev-worker", *args]
        else:
            command = [sys.executable, str(_ROOT / "noah" / "selfdev_worker.py"), *args]
        kwargs: dict[str, Any] = {
            "cwd": str(_ROOT),
            "env": self._worker_env(self.db_path.parents[2]),
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "bufsize": 1,
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            )
        else:
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(command, **kwargs)
        except (OSError, ValueError):
            return False
        self._proc = proc
        self._reader = threading.Thread(
            target=self._read_responses,
            args=(proc,),
            daemon=True,
            name="noah-selfdev-ipc-reader",
        )
        self._reader.start()
        return True

    def _read_responses(self, proc: subprocess.Popen) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            while True:
                line = stream.readline(MAX_MESSAGE_BYTES + 1)
                if not line:
                    break
                if len(line.encode("utf-8", errors="replace")) > MAX_MESSAGE_BYTES:
                    continue
                try:
                    response = json.loads(line)
                    request_id = response.get("id") if isinstance(response, dict) else None
                except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
                    continue
                if type(request_id) is not int:
                    continue
                with self._pending_lock:
                    waiter = self._pending.get(request_id)
                if waiter is not None:
                    try:
                        waiter.put_nowait(response)
                    except queue.Full:
                        pass
        except (OSError, UnicodeDecodeError, ValueError):
            pass
        finally:
            with self._pending_lock:
                pending = list(self._pending.values())
                self._pending.clear()
            for waiter in pending:
                try:
                    waiter.put_nowait(None)
                except queue.Full:
                    pass

    def _exchange(self, command: str, payload: dict, *, wait: bool) -> dict | None:
        with self._request_lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or proc.stdin is None:
                return None
            self._next_id += 1
            request_id = self._next_id
            waiter: queue.Queue | None = queue.Queue(maxsize=1) if wait else None
            if waiter is not None:
                with self._pending_lock:
                    self._pending[request_id] = waiter
            request = {
                "protocol": PROTOCOL,
                "version": PROTOCOL_VERSION,
                "id": request_id,
                "cmd": command,
                "payload": payload,
            }
            line = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
            if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES:
                if waiter is not None:
                    with self._pending_lock:
                        self._pending.pop(request_id, None)
                return None
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                if waiter is not None:
                    with self._pending_lock:
                        self._pending.pop(request_id, None)
                return None
            if waiter is None:
                return {"id": request_id, "ok": True}
            try:
                response = waiter.get(timeout=self.timeout_s)
            except queue.Empty:
                response = None
            finally:
                with self._pending_lock:
                    self._pending.pop(request_id, None)
            if (not isinstance(response, dict)
                    or response.get("protocol") != PROTOCOL
                    or response.get("version") != PROTOCOL_VERSION
                    or response.get("id") != request_id
                    or response.get("ok") is not True):
                return None
            return response

    def _ensure_started(self) -> bool:
        if not self.enabled:
            return False
        with self._lifecycle_lock:
            if self._closed:
                return False
            if self.running:
                return True
            if self._proc is not None:
                self._stop_locked(force=True)
            if not self._spawn():
                return False
            if self._exchange("ping", {}, wait=True) is not None:
                return True
            self._stop_locked(force=True)
            return False

    def record_usage(
        self,
        source: str,
        identifier: str,
        *,
        active_seconds: int | float = 0,
    ) -> bool:
        if not self.enabled or self._closed or source not in ("noah_function", "os_app"):
            return False
        try:
            subject_id = normalise_identifier(identifier, source=source)
            if type(active_seconds) not in (int, float):
                return False
            seconds = float(active_seconds)
            if not math.isfinite(seconds) or seconds < 0 or seconds > 3600:
                return False
            if source == "noah_function":
                if seconds != 0:
                    return False
                payload = {"source": source, "function_id": subject_id}
            else:
                payload = {
                    "source": source,
                    "app_id": subject_id,
                    "active_seconds": seconds,
                }
        except (TypeError, ValueError, OverflowError):
            return False
        if not self._ensure_started():
            return False
        return self._exchange("record_usage", payload, wait=False) is not None

    def summary(self, limit: int = 30) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 50:
            return []
        if not self._ensure_started():
            return []
        response = self._exchange("summary", {"limit": limit}, wait=True)
        result = response.get("result") if response else None
        items = result.get("items") if isinstance(result, dict) else None
        return items if isinstance(items, list) else []

    def clear(self) -> bool:
        if not self._ensure_started():
            return False
        response = self._exchange("clear", {}, wait=True)
        result = response.get("result") if response else None
        return bool(isinstance(result, dict) and result.get("cleared") is True)

    def _stop_locked(self, *, force: bool = False) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.poll() is None and not force:
            self._exchange("shutdown", {}, wait=True)
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=0.8)
            except subprocess.TimeoutExpired:
                try:
                    proc.terminate()
                    proc.wait(timeout=0.8)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                        proc.wait(timeout=0.8)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except (OSError, ValueError):
                pass
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=0.5)
        self._proc = None
        self._reader = None

    def close(self) -> None:
        with self._lifecycle_lock:
            self._closed = True
            self._stop_locked()

    def __enter__(self) -> "SelfDevCoreClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
