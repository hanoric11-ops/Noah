"""Parent-side client for the isolated EvolutionEngine process.

The worker is profile-bound for its lifetime and accepts only bounded JSONL
commands over inherited stdio pipes. No Python objects, model callbacks, or
pickle cross the process boundary.
"""
from __future__ import annotations

import json
import math
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from noah.selfdev_evolution_protocol import (
    EVOLUTION_MAX_MESSAGE_BYTES,
    EVOLUTION_MAX_REQUEST_ID,
    EVOLUTION_MAX_TRIGGER_CHARS,
    EVOLUTION_MAX_USAGE_ITEMS,
    EVOLUTION_PROTOCOL,
    EVOLUTION_PROTOCOL_VERSION,
)
from noah.selfdev_protocol import normalise_identifier

_ROOT = Path(__file__).resolve().parent.parent
_ALLOWED_ENV = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE",
    "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA",
    "COMSPEC", "PATHEXT", "VIRTUAL_ENV", "DISPLAY", "XAUTHORITY",
    "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "NOAH_CONFIG_PATH",
    "LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG", "DYLD_LIBRARY_PATH",
    "DYLD_FRAMEWORK_PATH",
)


def _bounded_timeout(value: float, default: float, low: float, high: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        parsed = default
    if not math.isfinite(parsed):
        parsed = default
    return max(low, min(high, parsed))


def _safe_usage_rows(value: object) -> list[dict]:
    """Apply a second strict allowlist before aggregates cross into the worker."""
    if not isinstance(value, list):
        return []
    rows: list[dict] = []
    allowed_sources = {"noah_function", "os_app"}
    allowed_buckets = {"morning", "afternoon", "evening", "night"}
    for row in value[:EVOLUTION_MAX_USAGE_ITEMS]:
        if not isinstance(row, dict) or set(row) != {
            "source", "subject_id", "time_bucket", "uses", "active_seconds", "days",
        }:
            continue
        source = row.get("source")
        bucket = row.get("time_bucket")
        if (
            not isinstance(source, str) or source not in allowed_sources
            or not isinstance(bucket, str) or bucket not in allowed_buckets
        ):
            continue
        try:
            subject_id = normalise_identifier(row.get("subject_id"), source=source)
        except (TypeError, ValueError):
            continue
        uses = row.get("uses")
        active_seconds = row.get("active_seconds")
        days = row.get("days")
        if (
            type(uses) is not int or not 0 <= uses <= 1_000_000_000
            or type(active_seconds) is not int
            or not 0 <= active_seconds <= 365 * 24 * 60 * 60
            or type(days) is not int or not 1 <= days <= 365
            or (source == "noah_function" and active_seconds != 0)
            or (uses == 0 and active_seconds == 0)
        ):
            continue
        rows.append({
            "source": source,
            "subject_id": subject_id,
            "time_bucket": bucket,
            "uses": uses,
            "active_seconds": active_seconds,
            "days": days,
        })
    return rows


class SelfDevEvolutionCoreClient:
    """Manage the profile-bound EvolutionEngine child and its JSONL IPC."""

    def __init__(
        self,
        data_dir: str | Path,
        profile: str,
        *,
        startup_timeout_s: float = 3.0,
        request_timeout_s: float = 1.5,
        cycle_timeout_s: float = 180.0,
    ) -> None:
        self._data_dir = Path(data_dir).expanduser().resolve()
        self.profile = self._validate_profile(profile)
        self.startup_timeout_s = _bounded_timeout(startup_timeout_s, 3.0, 0.1, 10.0)
        self.request_timeout_s = _bounded_timeout(request_timeout_s, 1.5, 0.1, 10.0)
        self.cycle_timeout_s = _bounded_timeout(cycle_timeout_s, 180.0, 5.0, 300.0)

        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._proc_grouped = False
        self._lifecycle_lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._watchdog_lock = threading.RLock()
        self._watchdog_timer: threading.Timer | None = None
        self._watchdog_proc: subprocess.Popen | None = None
        self._watchdog_request_id: int | None = None
        self._watchdog_last_request_id: int | None = None
        self._pending_lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._event_queue: queue.Queue = queue.Queue(maxsize=32)
        self._deferred_events: deque[dict] = deque(maxlen=32)
        self._next_id = 0
        self._closed = False
        self._start_failures = 0
        self._restart_not_before = 0.0
        self._started_at_ts = 0.0
        self._last_error = ""
        self._restart_count = 0
        self._usage_enabled = False
        self._usage_retention_days = 90
        self._usage_provider: Callable[..., list[dict]] | None = None
        self._last_user_activity = 0.0

    @staticmethod
    def _validate_profile(profile: object) -> str:
        value = str(profile or "default").strip() or "default"
        if len(value) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("profile identifier is invalid")
        return value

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
        proc = self._proc
        pid = proc.pid if proc is not None and proc.poll() is None else None
        started_at = float(getattr(self, "_started_at_ts", 0.0) or 0.0)
        uptime_s = max(0.0, time.time() - started_at) if (pid is not None and started_at > 0) else 0.0
        return {
            "name": "selfdev",
            "kind": "evolution",
            "managed": True,
            "running": bool(pid is not None),
            "pid": pid,
            "profile": self.profile,
            "closed": bool(self._closed),
            "start_failures": int(getattr(self, "_start_failures", 0) or 0),
            "restart_pending": bool(getattr(self, "_restart_not_before", 0.0) > time.monotonic()),
            "restart_count": int(getattr(self, "_restart_count", 0) or 0),
            "uptime_s": round(uptime_s, 3),
            "last_error": str(getattr(self, "_last_error", "") or "")[:200],
            "usage_enabled": bool(getattr(self, "_usage_enabled", False)),
        }

    def set_usage_provider(
        self, provider: Callable[..., list[dict]] | None,
    ) -> None:
        self._usage_provider = provider if callable(provider) else None

    def _usage_rows(self) -> list[dict]:
        if not self._usage_enabled or self._usage_provider is None:
            return []
        try:
            rows = self._usage_provider(limit=EVOLUTION_MAX_USAGE_ITEMS)
        except TypeError:
            try:
                rows = self._usage_provider()
            except Exception:
                return []
        except Exception:
            return []
        return _safe_usage_rows(rows)

    def _worker_env(self) -> dict[str, str]:
        env = {key: os.environ[key] for key in _ALLOWED_ENV if os.environ.get(key)}
        env["NOAH_DATA_DIR"] = str(self._data_dir)
        env["PYTHONUNBUFFERED"] = "1"
        return env

    def _runtime_meta_path(self) -> Path:
        return self._data_dir / "selfdev_evolution_runtime.json"

    def _write_runtime_meta(self, proc: subprocess.Popen) -> None:
        meta = {
            "core": "selfdev",
            "kind": "evolution",
            "protocol": EVOLUTION_PROTOCOL,
            "protocol_version": EVOLUTION_PROTOCOL_VERSION,
            "pid": int(proc.pid),
            "profile": self.profile,
            "started_at": time.time(),
            "data_dir": str(self._data_dir),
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
                    # If unreadable, fall through and remove only our own best effort.
                    pass
            path.unlink()
        except Exception:
            pass

    def _spawn(self) -> bool:
        args = ["--data-dir", str(self._data_dir), "--profile", self.profile]
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--selfdev-evolution-worker", *args]
        else:
            command = [sys.executable, "-m", "noah.selfdev_evolution_worker", *args]
        kwargs: dict[str, Any] = {
            "cwd": str(_ROOT),
            "env": self._worker_env(),
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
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
        self._proc_grouped = os.name != "nt"
        self._reader = threading.Thread(
            target=self._read_responses,
            args=(proc,),
            daemon=True,
            name="noah-selfdev-evolution-ipc-reader",
        )
        self._reader.start()
        return True

    def _read_responses(self, proc: subprocess.Popen) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            while True:
                line = stream.readline(EVOLUTION_MAX_MESSAGE_BYTES + 1)
                if not line or self._proc is not proc:
                    break
                if len(line.encode("utf-8", errors="replace")) > EVOLUTION_MAX_MESSAGE_BYTES:
                    continue
                try:
                    message = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
                    continue
                if not isinstance(message, dict):
                    continue
                if (
                    message.get("protocol") != EVOLUTION_PROTOCOL
                    or type(message.get("version")) is not int
                    or message.get("version") != EVOLUTION_PROTOCOL_VERSION
                ):
                    continue
                request_id = message.get("id")
                if type(request_id) is not int or not 0 < request_id <= EVOLUTION_MAX_REQUEST_ID:
                    continue
                if message.get("event"):
                    if message.get("event") not in ("pulse_complete", "review_complete"):
                        continue
                    self._finish_cycle_watchdog(proc, request_id)
                    self._queue_event(message)
                    continue
                with self._pending_lock:
                    waiter = self._pending.get(request_id)
                if waiter is not None:
                    try:
                        waiter.put_nowait(message)
                    except queue.Full:
                        pass
        except (OSError, UnicodeDecodeError, ValueError):
            pass
        finally:
            if self._proc is proc:
                with self._pending_lock:
                    pending = list(self._pending.values())
                    self._pending.clear()
                for waiter in pending:
                    try:
                        waiter.put_nowait(None)
                    except queue.Full:
                        pass

    def _queue_event(self, message: dict) -> None:
        try:
            self._event_queue.put_nowait(message)
            return
        except queue.Full:
            pass
        try:
            self._event_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self._event_queue.put_nowait(message)
        except queue.Full:
            pass

    @staticmethod
    def _request_id_is_newer(request_id: int, previous_id: int) -> bool:
        return request_id > previous_id or (
            previous_id == EVOLUTION_MAX_REQUEST_ID and request_id == 1
        )

    def _finish_cycle_watchdog(
        self, proc: subprocess.Popen, request_id: int,
    ) -> None:
        with self._watchdog_lock:
            if (
                self._watchdog_proc is proc
                and self._watchdog_request_id == request_id
            ):
                timer = self._watchdog_timer
                self._watchdog_timer = None
                self._watchdog_request_id = None
                if timer is not None:
                    timer.cancel()

    def _arm_cycle_watchdog(
        self, proc: subprocess.Popen, request_id: object,
    ) -> None:
        if type(request_id) is not int or not 0 < request_id <= EVOLUTION_MAX_REQUEST_ID:
            return
        with self._watchdog_lock:
            if self._proc is not proc or proc.poll() is not None:
                return
            if self._watchdog_proc is not proc:
                old_timer = self._watchdog_timer
                if old_timer is not None:
                    old_timer.cancel()
                self._watchdog_proc = proc
                self._watchdog_request_id = None
                self._watchdog_last_request_id = None
            previous_id = self._watchdog_last_request_id
            if (
                previous_id is not None
                and not self._request_id_is_newer(request_id, previous_id)
            ):
                return
            old_timer = self._watchdog_timer
            if old_timer is not None:
                old_timer.cancel()
            timer = threading.Timer(
                self.cycle_timeout_s,
                self._expire_cycle_watchdog,
                args=(proc, request_id),
            )
            timer.daemon = True
            self._watchdog_timer = timer
            self._watchdog_proc = proc
            self._watchdog_request_id = request_id
            self._watchdog_last_request_id = request_id
            timer.start()

    def _expire_cycle_watchdog(
        self, proc: subprocess.Popen, request_id: int,
    ) -> None:
        with self._watchdog_lock:
            if (
                self._watchdog_proc is not proc
                or self._watchdog_request_id != request_id
            ):
                return
        response = self._exchange(
            "status", {}, wait=True, timeout_s=self.request_timeout_s,
            expected_proc=proc,
        )
        result = response.get("result") if isinstance(response, dict) else None
        if (
            isinstance(response, dict)
            and response.get("ok") is True
            and isinstance(result, dict)
            and result.get("busy") is False
        ):
            self._finish_cycle_watchdog(proc, request_id)
            return
        with self._lifecycle_lock:
            with self._watchdog_lock:
                if (
                    self._watchdog_proc is not proc
                    or self._watchdog_request_id != request_id
                ):
                    return
                self._clear_cycle_watchdog_locked()
            if self._proc is proc and self._stop_locked(force=True):
                self._record_start_failure()

    def _clear_cycle_watchdog_locked(self) -> None:
        timer = self._watchdog_timer
        self._watchdog_timer = None
        self._watchdog_proc = None
        self._watchdog_request_id = None
        self._watchdog_last_request_id = None
        if timer is not None:
            timer.cancel()

    def _abort_process(self, proc: subprocess.Popen | None) -> None:
        if proc is None:
            return
        with self._lifecycle_lock:
            if self._proc is proc and self._stop_locked(force=True):
                self._record_start_failure()

    def _exchange(
        self,
        command: str,
        payload: dict,
        *,
        wait: bool,
        timeout_s: float | None = None,
        expected_proc: subprocess.Popen | None = None,
    ) -> dict | None:
        waiter: queue.Queue | None = queue.Queue(maxsize=1) if wait else None
        with self._write_lock:
            proc = self._proc
            if (
                proc is None
                or (expected_proc is not None and proc is not expected_proc)
                or proc.poll() is not None
                or proc.stdin is None
            ):
                return None
            self._next_id = 1 if self._next_id >= EVOLUTION_MAX_REQUEST_ID else self._next_id + 1
            request_id = self._next_id
            if command in ("pulse", "review") and not self._usage_enabled:
                payload = dict(payload)
                payload["usage_patterns"] = []
            request = {
                "protocol": EVOLUTION_PROTOCOL,
                "version": EVOLUTION_PROTOCOL_VERSION,
                "id": request_id,
                "cmd": command,
                "payload": payload,
            }
            try:
                line = json.dumps(
                    request, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
                )
            except (TypeError, ValueError, OverflowError):
                return None
            if len(line.encode("utf-8")) > EVOLUTION_MAX_MESSAGE_BYTES:
                return None
            if waiter is not None:
                with self._pending_lock:
                    self._pending[request_id] = waiter
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                if waiter is not None:
                    with self._pending_lock:
                        self._pending.pop(request_id, None)
                return None
        if waiter is None:
            return {"id": request_id, "ok": True, "sent": True}
        try:
            response = waiter.get(timeout=_bounded_timeout(
                timeout_s if timeout_s is not None else self.request_timeout_s,
                self.request_timeout_s,
                0.1,
                300.0,
            ))
        except queue.Empty:
            response = None
        finally:
            with self._pending_lock:
                self._pending.pop(request_id, None)
        if (
            not isinstance(response, dict)
            or response.get("protocol") != EVOLUTION_PROTOCOL
            or type(response.get("version")) is not int
            or response.get("version") != EVOLUTION_PROTOCOL_VERSION
            or response.get("id") != request_id
            or type(response.get("ok")) is not bool
        ):
            return None
        return response

    def _record_start_failure(self, error: str = "") -> None:
        self._start_failures = min(8, self._start_failures + 1)
        delay = min(30.0, 0.25 * (2 ** (self._start_failures - 1)))
        self._restart_not_before = time.monotonic() + delay
        if error:
            self._last_error = str(error)[:200]

    def _reset_start_backoff(self) -> None:
        self._start_failures = 0
        self._restart_not_before = 0.0

    def _ensure_started_locked(self) -> bool:
        if self._closed:
            return False
        if self.running:
            return True
        if self._proc is not None and not self._stop_locked(force=True):
            return False
        if time.monotonic() < self._restart_not_before:
            return False
        if not self._spawn():
            self._record_start_failure("spawn_failed")
            return False
        response = self._exchange("ping", {}, wait=True, timeout_s=self.startup_timeout_s)
        ready = response is not None and response.get("ok") is True
        if ready:
            configured = self._exchange(
                "configure_usage",
                {
                    "enabled": self._usage_enabled,
                    "retention_days": self._usage_retention_days,
                },
                wait=True,
                timeout_s=self.startup_timeout_s,
            )
            ready = configured is not None and configured.get("ok") is True
        if ready and self._last_user_activity > 0.0:
            self._exchange(
                "mark_activity", {"ts": self._last_user_activity}, wait=False,
            )
        if not ready:
            self._stop_locked(force=True)
            self._record_start_failure("handshake_failed")
            return False
        self._reset_start_backoff()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            self._write_runtime_meta(proc)
        self._started_at_ts = time.time()
        self._last_error = ""
        return True

    def start(self) -> bool:
        """Ensure the dedicated child process has completed its handshake."""
        with self._lifecycle_lock:
            return self._ensure_started_locked()

    def configure_usage(
        self,
        *,
        enabled: bool,
        retention_days: int,
        usage_provider: Callable[..., list[dict]] | None = None,
    ) -> bool:
        """Apply live opt-in changes; revoke consent before any blocking work."""
        try:
            days = max(7, min(365, int(retention_days)))
        except (TypeError, ValueError, OverflowError):
            days = 90
        self._usage_enabled = bool(enabled)
        self._usage_retention_days = days
        if usage_provider is not None or not enabled:
            self.set_usage_provider(usage_provider if enabled else None)
        with self._lifecycle_lock:
            if self._closed:
                return False
            if not enabled:
                # Revoke consent at the process boundary, not just in its
                # provider: an in-flight cycle could otherwise retain rows
                # already copied into its request payload.
                return self._stop_locked(force=True)
            if not self._ensure_started_locked():
                return False
            response = self._exchange(
                "configure_usage",
                {"enabled": self._usage_enabled, "retention_days": days},
                wait=True,
                timeout_s=self.request_timeout_s,
            )
            if response is not None and response.get("ok") is True:
                return True
            return False

    def mark_user_activity(self, ts: float | None = None) -> bool:
        try:
            stamp = float(ts if ts is not None else time.time())
        except (TypeError, ValueError, OverflowError):
            return False
        if not math.isfinite(stamp) or stamp < 0 or stamp > time.time() + 86_400:
            return False
        self._last_user_activity = stamp
        if not self.running:
            return False
        return self._exchange("mark_activity", {"ts": stamp}, wait=False) is not None

    def _collect_usage_rows(self) -> list[dict]:
        return self._usage_rows()

    def pulse(
        self,
        *,
        user_busy: bool = False,
        wait: bool = False,
        timeout_s: float | None = None,
    ) -> dict | None:
        """Ask the child to evaluate one scheduled EvolutionEngine pulse."""
        if type(user_busy) is not bool:
            return None
        with self._lifecycle_lock:
            if not self._ensure_started_locked():
                return None
            proc = self._proc
            rows = self._collect_usage_rows()
        request_timeout = (
            _bounded_timeout(timeout_s, self.cycle_timeout_s, 5.0, 300.0)
            if wait else self.request_timeout_s
        )
        response = self._exchange(
            "pulse",
            {"user_busy": user_busy, "wait": bool(wait), "usage_patterns": rows},
            wait=True,
            timeout_s=request_timeout,
            expected_proc=proc,
        )
        if response is None:
            self._abort_process(proc)
            return None
        if response.get("ok") is not True:
            if not self.running:
                self._abort_process(proc)
            return None
        result = response.get("result")
        if wait:
            return result if isinstance(result, dict) else None
        if isinstance(result, dict) and result.get("started") is True:
            self._arm_cycle_watchdog(proc, response.get("id"))
        return result if isinstance(result, dict) else {"accepted": True}

    def review(
        self,
        trigger: str,
        *,
        background: bool = True,
        timeout_s: float | None = None,
    ) -> dict | None:
        """Run a requested review in the worker, never falling back in-process."""
        trigger = str(trigger or "").strip()
        if (
            not trigger or len(trigger) > EVOLUTION_MAX_TRIGGER_CHARS
            or any(ord(char) < 32 or ord(char) == 127 for char in trigger)
            or type(background) is not bool
        ):
            return None
        with self._lifecycle_lock:
            if not self._ensure_started_locked():
                return None
            proc = self._proc
            rows = self._collect_usage_rows()
        response = self._exchange(
            "review",
            {
                "trigger": trigger,
                "background": background,
                "usage_patterns": rows,
            },
            wait=True,
            timeout_s=(
                self.request_timeout_s if background
                else _bounded_timeout(timeout_s, self.cycle_timeout_s, 5.0, 300.0)
            ),
            expected_proc=proc,
        )
        if response is None:
            self._abort_process(proc)
            return None
        if response.get("ok") is not True:
            result = response.get("result")
            return result if isinstance(result, dict) else {"error": str(response.get("error") or "request_failed")}
        result = response.get("result")
        if background and isinstance(result, dict) and result.get("started") is True:
            self._arm_cycle_watchdog(proc, response.get("id"))
        return result if isinstance(result, dict) else {}

    def wait_idle(self, timeout_s: float = 30.0) -> bool:
        """Wait for any in-flight review/pulse to finish, with a strict bound."""
        timeout = _bounded_timeout(timeout_s, 30.0, 0.0, 120.0)
        deadline = time.monotonic() + timeout
        while True:
            if not self.running:
                return True
            response = self._exchange("status", {}, wait=True, timeout_s=self.request_timeout_s)
            if response is None or response.get("ok") is not True:
                return False
            result = response.get("result")
            if isinstance(result, dict) and result.get("busy") is False:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(0.05, remaining))

    def drain_events(self, limit: int = 16) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 32:
            return []
        events: list[dict] = []
        while self._deferred_events and len(events) < limit:
            events.append(self._deferred_events.popleft())
        while len(events) < limit:
            try:
                events.append(self._event_queue.get_nowait())
            except queue.Empty:
                break
        return events

    def _wait_event(self, request_id: int, timeout_s: float) -> dict | None:
        deadline = time.monotonic() + timeout_s
        while True:
            for index, event in enumerate(self._deferred_events):
                if event.get("id") == request_id:
                    del self._deferred_events[index]
                    return event
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                event = self._event_queue.get(timeout=remaining)
            except queue.Empty:
                return None
            if event.get("id") == request_id:
                return event
            self._deferred_events.append(event)

    def set_profile(self, profile: str) -> bool:
        """Stop the old profile-bound process before starting the new one."""
        new_profile = self._validate_profile(profile)
        with self._lifecycle_lock:
            if self._closed:
                return False
            if new_profile == self.profile:
                return self._ensure_started_locked()
            if not self._stop_locked(force=True):
                return False
            self.profile = new_profile
            self._last_user_activity = 0.0
            self._deferred_events.clear()
            while True:
                try:
                    self._event_queue.get_nowait()
                except queue.Empty:
                    break
            return self._ensure_started_locked()

    def suspend(self, *, force: bool = False) -> bool:
        """Stop the child without closing the reusable client."""
        with self._lifecycle_lock:
            return self._stop_locked(force=force)

    def _signal_process_tree(self, proc: subprocess.Popen, *, kill: bool) -> None:
        if self._proc_grouped and os.name != "nt":
            try:
                os.killpg(proc.pid, signal.SIGKILL if kill else signal.SIGTERM)
                return
            except (OSError, ProcessLookupError):
                pass
        try:
            proc.kill() if kill else proc.terminate()
        except OSError:
            pass

    def _stop_locked(self, *, force: bool = False) -> bool:
        proc = self._proc
        if proc is None:
            with self._watchdog_lock:
                self._clear_cycle_watchdog_locked()
            return True
        with self._watchdog_lock:
            if self._watchdog_proc is proc:
                self._clear_cycle_watchdog_locked()
        if proc.poll() is None and not force:
            response = self._exchange(
                "shutdown", {}, wait=True, timeout_s=self.request_timeout_s,
                expected_proc=proc,
            )
            if response is None:
                force = True
        escalated = False
        if proc.poll() is None and force:
            self._signal_process_tree(proc, kill=False)
            escalated = True
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=1.0 if not force else 0.25)
            except subprocess.TimeoutExpired:
                if not escalated:
                    self._signal_process_tree(proc, kill=False)
                    escalated = True
                try:
                    proc.wait(timeout=0.8)
                except (OSError, subprocess.TimeoutExpired):
                    self._signal_process_tree(proc, kill=True)
                    escalated = True
                    try:
                        proc.wait(timeout=0.8)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
        if escalated and self._proc_grouped and os.name != "nt":
            # The worker may have exited while one of its descendants still
            # holds the process group; reap the whole isolated session.
            self._signal_process_tree(proc, kill=True)
        if proc.poll() is None:
            return False
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except (OSError, ValueError):
                pass
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=0.5)
        if self._proc is proc:
            self._proc = None
            self._reader = None
            self._proc_grouped = False
        self._remove_runtime_meta(expected_pid=getattr(proc, "pid", None))
        return proc.poll() is not None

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
            self._reset_start_backoff()
            return self._ensure_started_locked()

    def __enter__(self) -> "SelfDevEvolutionCoreClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
