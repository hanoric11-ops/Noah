"""Родительский IPC-клиент отдельного ядра паттернов саморазвития.

Worker принимает только короткие ID функций/приложений и длительность их
активности. Его opt-in sampler ОС читает имя foreground-процесса и idle-время;
заголовки окон, URL, аргументы действий, файлы и диалоги не передаются. Сбор
отключён по умолчанию настройкой mind.usage_patterns.enabled.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from noah.selfdev_protocol import (
    MAX_MESSAGE_BYTES,
    PROTOCOL,
    PROTOCOL_VERSION,
    normalise_app_exclusions,
    normalise_identifier,
)

_ROOT = Path(__file__).resolve().parent.parent
_ALLOWED_ENV = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA",
    "COMSPEC", "PATHEXT", "VIRTUAL_ENV", "DISPLAY", "XAUTHORITY",
    "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE",
)


def _bounded_int(value: object, default: int, low: int, high: int) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError("boolean is not an integer setting")
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = default
    return max(low, min(high, parsed))


class SelfDevCoreClient:
    """Запускает worker по необходимости и общается с ним через JSONL stdio."""

    def __init__(
        self,
        data_dir: str | Path,
        profile: str,
        *,
        enabled: bool = False,
        paused: bool = False,
        monitor_os: bool = False,
        idle_after_seconds: int = 120,
        retention_days: int = 90,
        excluded_apps: object = (),
        timeout_s: float = 1.0,
    ) -> None:
        self.enabled = bool(enabled)
        self.paused = bool(paused)
        self.monitor_os = bool(monitor_os)
        self.idle_after_seconds = _bounded_int(idle_after_seconds, 120, 30, 3600)
        self.timeout_s = max(0.1, min(5.0, float(timeout_s)))
        self._data_dir = Path(data_dir).expanduser().resolve()
        self._profile = str(profile or "default").strip() or "default"
        self.db_path = self._db_path_for(self._profile)
        self.retention_days = _bounded_int(retention_days, 90, 7, 365)
        self.excluded_apps = normalise_app_exclusions(excluded_apps)
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._request_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._pending_lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._next_id = 0
        self._closed = False
        self._started_at_ts = 0.0
        self._last_error = ""
        self._restart_count = 0
        self._start_failures = 0

    @property
    def running(self) -> bool:
        proc = self._proc
        return bool(proc is not None and proc.poll() is None)

    @property
    def pid(self) -> int | None:
        proc = self._proc
        return proc.pid if proc is not None and proc.poll() is None else None

    def status(self) -> dict:
        """Non-secret runtime snapshot for the kernel manager."""
        started_at = float(getattr(self, "_started_at_ts", 0.0) or 0.0)
        running = self.running
        uptime_s = max(0.0, time.time() - started_at) if (running and started_at > 0) else 0.0
        return {
            "name": "usage",
            "kind": "usage_patterns",
            "managed": True,
            "running": bool(running),
            "pid": self.pid,
            "profile": self._profile,
            "enabled": bool(self.enabled),
            "paused": bool(self.paused),
            "monitor_os": bool(self.monitor_os),
            "closed": bool(getattr(self, "_closed", False)),
            "start_failures": int(getattr(self, "_start_failures", 0) or 0),
            "restart_count": int(getattr(self, "_restart_count", 0) or 0),
            "uptime_s": round(uptime_s, 3),
            "last_error": str(getattr(self, "_last_error", "") or "")[:200],
        }

    def _db_path_for(self, profile: str) -> Path:
        profile_key = hashlib.sha256(
            str(profile or "default").strip().casefold().encode("utf-8")
        ).hexdigest()
        return self._data_dir / "mind" / "selfdev_usage" / f"{profile_key}.sqlite3"

    def _worker_settings(
        self,
        *,
        enabled_override: bool | None = None,
        paused_override: bool | None = None,
    ) -> dict:
        return {
            "enabled": self.enabled if enabled_override is None else bool(enabled_override),
            "paused": self.paused if paused_override is None else bool(paused_override),
            "monitor_os_apps": self.monitor_os,
            "idle_after_seconds": self.idle_after_seconds,
            "retention_days": self.retention_days,
            "excluded_apps": list(self.excluded_apps),
        }

    @staticmethod
    def _merge_usage_databases(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(destination), timeout=5.0)
        origin = sqlite3.connect(str(source), timeout=5.0)
        try:
            target.execute(
                """CREATE TABLE IF NOT EXISTS usage_daily (
                       day TEXT NOT NULL,
                       time_bucket TEXT NOT NULL,
                       source TEXT NOT NULL,
                       subject_id TEXT NOT NULL,
                       event_count INTEGER NOT NULL DEFAULT 0,
                       active_seconds INTEGER NOT NULL DEFAULT 0,
                       PRIMARY KEY (day, time_bucket, source, subject_id)
                   )"""
            )
            rows = origin.execute(
                "SELECT day, time_bucket, source, subject_id, event_count, active_seconds "
                "FROM usage_daily"
            ).fetchall()
            target.executemany(
                """INSERT INTO usage_daily
                       (day, time_bucket, source, subject_id, event_count, active_seconds)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(day, time_bucket, source, subject_id) DO UPDATE SET
                       event_count = event_count + excluded.event_count,
                       active_seconds = active_seconds + excluded.active_seconds""",
                rows,
            )
            target.commit()
        except Exception:
            target.rollback()
            raise
        finally:
            origin.close()
            target.close()
        try:
            os.chmod(destination, 0o600)
        except OSError:
            pass

    def set_profile(self, profile: str) -> bool:
        """Сменить профиль активности и перезапустить sampler на его БД."""
        new_profile = str(profile or "default").strip() or "default"
        new_path = self._db_path_for(new_profile)
        with self._lifecycle_lock:
            if self._closed:
                return False
            if new_path == self.db_path:
                self._profile = new_profile
                return True
            self._stop_locked()
            self._profile = new_profile
            self.db_path = new_path
            restart = self.enabled and self.monitor_os and not self.paused
        return self._ensure_started() if restart else True

    def configure(
        self,
        *,
        enabled: bool | None = None,
        paused: bool | None = None,
        monitor_os: bool | None = None,
        idle_after_seconds: int | None = None,
        retention_days: int | None = None,
        excluded_apps: object | None = None,
    ) -> bool:
        """Apply consent and sampler settings to a live worker immediately."""
        with self._lifecycle_lock:
            if self._closed:
                return False
            old_settings = (
                self.enabled, self.paused, self.monitor_os,
                self.idle_after_seconds, self.retention_days, self.excluded_apps,
            )
            old_retention_days = self.retention_days
            if enabled is not None:
                self.enabled = bool(enabled)
            if paused is not None:
                self.paused = bool(paused)
            if monitor_os is not None:
                self.monitor_os = bool(monitor_os)
            if idle_after_seconds is not None:
                self.idle_after_seconds = _bounded_int(
                    idle_after_seconds, self.idle_after_seconds, 30, 3600,
                )
            if retention_days is not None:
                self.retention_days = _bounded_int(
                    retention_days, self.retention_days, 7, 365,
                )
            if excluded_apps is not None:
                self.excluded_apps = normalise_app_exclusions(excluded_apps)

            new_settings = (
                self.enabled, self.paused, self.monitor_os,
                self.idle_after_seconds, self.retention_days, self.excluded_apps,
            )
            if new_settings == old_settings:
                if self.enabled and self.monitor_os and not self.paused and not self.running:
                    return self._ensure_started()
                return True

            if self.running:
                response = self._exchange(
                    "configure", self._worker_settings(), wait=True,
                )
                if response is None:
                    self._stop_locked(force=True)
                    return False
                if not self.enabled:
                    self._stop_locked()
                    return True
                return True

            retention_changed = self.retention_days != old_retention_days
            if self.enabled and self.monitor_os and not self.paused:
                return self._ensure_started()

            if retention_changed and self.db_path.exists():
                if not self._ensure_started(
                    allow_disabled=True, paused_override=True,
                ):
                    return False
                if self.enabled:
                    if self._exchange(
                        "configure", self._worker_settings(), wait=True,
                    ) is None:
                        self._stop_locked(force=True)
                        return False
                else:
                    self._stop_locked()
            return True

    def rename_profile(self, old_profile: str, new_profile: str) -> bool:
        """Переименовать историю использования вместе с профилем Noah."""
        old_path = self._db_path_for(old_profile)
        new_path = self._db_path_for(new_profile)
        is_current = old_path == self.db_path
        with self._lifecycle_lock:
            if self._closed:
                return False
            if is_current:
                self._stop_locked()
            try:
                if old_path != new_path and old_path.exists():
                    new_path.parent.mkdir(parents=True, exist_ok=True)
                    if new_path.exists():
                        self._merge_usage_databases(old_path, new_path)
                        old_path.unlink(missing_ok=True)
                    else:
                        os.replace(old_path, new_path)
                        try:
                            os.chmod(new_path, 0o600)
                        except OSError:
                            pass
                if is_current:
                    self._profile = str(new_profile or "default").strip() or "default"
                    self.db_path = new_path
                    restart = self.enabled and self.monitor_os and not self.paused
                else:
                    restart = False
            except (OSError, sqlite3.Error, ValueError):
                restart = is_current and self.enabled and self.monitor_os and not self.paused
                result = False
            else:
                result = True
        if restart:
            self._ensure_started()
        return result

    def delete_profile(self, profile: str) -> bool:
        """Удалить агрегаты профиля вместе с его данными Noah."""
        path = self._db_path_for(profile)
        is_current = path == self.db_path
        with self._lifecycle_lock:
            if self._closed:
                return False
            if is_current:
                self._stop_locked()
            try:
                for suffix in ("", "-journal", "-wal", "-shm"):
                    Path(f"{path}{suffix}").unlink(missing_ok=True)
            except OSError:
                return False
        return True

    def _worker_env(self, data_dir: Path) -> dict[str, str]:
        env = {key: os.environ[key] for key in _ALLOWED_ENV if os.environ.get(key)}
        env["NOAH_DATA_DIR"] = str(data_dir)
        return env

    def _runtime_meta_path(self) -> Path:
        return self._data_dir / "selfdev_usage_runtime.json"

    def _write_runtime_meta(self, proc: subprocess.Popen) -> None:
        meta = {
            "core": "usage",
            "kind": "usage_patterns",
            "protocol": PROTOCOL,
            "protocol_version": PROTOCOL_VERSION,
            "pid": int(proc.pid),
            "profile": self._profile,
            "started_at": time.time(),
            "db_path": str(self.db_path),
            "monitor_os_apps": bool(self.monitor_os),
            "enabled": bool(self.enabled),
        }
        path = self._runtime_meta_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            if os.name != "nt":
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
            tmp.replace(path)
        except Exception:
            pass

    def _remove_runtime_meta(self, *, expected_pid: int | None = None) -> None:
        path = self._runtime_meta_path()
        try:
            if not path.exists():
                return
            if expected_pid is not None:
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        pid = data.get("pid")
                        if pid is not None and int(pid) != int(expected_pid):
                            return
                except Exception:
                    pass
            path.unlink()
        except Exception:
            pass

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

    def _ensure_started(
        self,
        *,
        allow_disabled: bool = False,
        paused_override: bool | None = None,
    ) -> bool:
        if not self.enabled and not allow_disabled:
            return False
        with self._lifecycle_lock:
            if self._closed:
                return False
            if self.running:
                return True
            if self._proc is not None:
                self._stop_locked(force=True)
            if not self._spawn():
                self._start_failures = int(getattr(self, "_start_failures", 0) or 0) + 1
                self._last_error = "spawn_failed"
                return False
            settings = self._worker_settings(paused_override=paused_override)
            if (self._exchange("configure", settings, wait=True) is not None
                    and self._exchange("ping", {}, wait=True) is not None):
                proc = self._proc
                if proc is not None and proc.poll() is None:
                    self._write_runtime_meta(proc)
                self._started_at_ts = time.time()
                self._last_error = ""
                self._start_failures = 0
                return True
            self._stop_locked(force=True)
            self._start_failures = int(getattr(self, "_start_failures", 0) or 0) + 1
            self._last_error = "handshake_failed"
            return False

    def start(self) -> bool:
        """Запустить worker заранее, чтобы системный sampler начал сессию."""
        return self._ensure_started()

    def record_usage(
        self,
        source: str,
        identifier: str,
        *,
        active_seconds: int | float = 0,
    ) -> bool:
        if (not self.enabled or self.paused or self._closed
                or source not in ("noah_function", "os_app")
                or (source == "os_app" and not self.monitor_os)):
            return False
        try:
            subject_id = normalise_identifier(identifier, source=source)
            if source == "os_app" and subject_id in self.excluded_apps:
                return False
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
        with self._lifecycle_lock:
            if (self._closed or not self.enabled or self.paused
                    or (source == "os_app" and (
                        not self.monitor_os or subject_id in self.excluded_apps
                    ))
                    or not self._ensure_started()):
                return False
            return self._exchange("record_usage", payload, wait=False) is not None

    def summary(self, limit: int = 30) -> list[dict]:
        if (not self.enabled or self._closed
                or type(limit) is not int or not 1 <= limit <= 50):
            return []
        with self._lifecycle_lock:
            if not self._ensure_started():
                return []
            response = self._exchange("summary", {"limit": limit}, wait=True)
            if response is None:
                # A live but unresponsive worker is not healthy. Stop it now;
                # the next request can spawn a clean process over the same DB.
                self._stop_locked(force=True)
                return []
        result = response.get("result") if response else None
        items = result.get("items") if isinstance(result, dict) else None
        return items if isinstance(items, list) else []

    def clear(self) -> bool:
        """Delete current-profile aggregates even when consent is currently off."""
        with self._lifecycle_lock:
            if self._closed:
                return False
            if not self.running and not self.db_path.exists():
                return True

            started_here = not self.running
            if started_here:
                if not self._ensure_started(
                    allow_disabled=True, paused_override=True,
                ):
                    return False
            else:
                # Stop the sampler before clearing so a buffered segment cannot
                # immediately repopulate the database being erased.
                response = self._exchange(
                    "configure",
                    self._worker_settings(paused_override=True),
                    wait=True,
                )
                if response is None:
                    self._stop_locked(force=True)
                    return False

            response = self._exchange("clear", {}, wait=True)
            result = response.get("result") if response else None
            cleared = bool(isinstance(result, dict) and result.get("cleared") is True)

            if self.enabled and not self._closed:
                resumed = self._exchange(
                    "configure", self._worker_settings(), wait=True,
                )
                if resumed is None:
                    self._stop_locked(force=True)
            else:
                self._stop_locked()
            return cleared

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
        stopped_pid = getattr(proc, "pid", None)
        self._proc = None
        self._reader = None
        self._remove_runtime_meta(expected_pid=stopped_pid)

    def close(self) -> None:
        with self._lifecycle_lock:
            self._closed = True
            self._stop_locked()

    def restart(self) -> bool:
        """Stop worker and start a fresh one (clears closed state)."""
        with self._lifecycle_lock:
            self._restart_count = int(getattr(self, "_restart_count", 0) or 0) + 1
            self._stop_locked(force=True)
            self._closed = False
            return self._ensure_started()

    def __enter__(self) -> "SelfDevCoreClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
