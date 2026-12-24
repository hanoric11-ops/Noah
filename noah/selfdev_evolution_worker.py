"""Isolated process that executes the profile's EvolutionEngine cycles.

Only bounded JSONL requests on stdin and responses/events on stdout are used.
The child has one immutable profile identity; the main process cannot ask it to
read another profile through IPC. Long reviews run on a daemon thread so the
control loop remains responsive to consent revocation, status, and shutdown.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from noah.selfdev_evolution_protocol import (
    EVOLUTION_MAX_MESSAGE_BYTES,
    EVOLUTION_MAX_REQUEST_ID,
    EVOLUTION_MAX_TRIGGER_CHARS,
    EVOLUTION_MAX_USAGE_ITEMS,
    EVOLUTION_PROTOCOL,
    EVOLUTION_PROTOCOL_VERSION,
)
from noah.selfdev_protocol import normalise_identifier


_ALLOWED_BUCKETS = frozenset({"morning", "afternoon", "evening", "night"})
_ALLOWED_SOURCES = frozenset({"noah_function", "os_app"})


def _reply(request_id: int | None, *, ok: bool, result=None, error: str = "") -> dict:
    message = {
        "protocol": EVOLUTION_PROTOCOL,
        "version": EVOLUTION_PROTOCOL_VERSION,
        "id": request_id,
        "ok": bool(ok),
    }
    if ok:
        message["result"] = result if result is not None else {}
    else:
        message["error"] = error or "request_failed"
    return message


def _event(request_id: int, name: str, *, ok: bool, result=None, error: str = "") -> dict:
    message = {
        "protocol": EVOLUTION_PROTOCOL,
        "version": EVOLUTION_PROTOCOL_VERSION,
        "id": request_id,
        "event": name,
        "ok": bool(ok),
    }
    if ok:
        message["result"] = result if result is not None else {}
    else:
        message["error"] = error or "task_failed"
    return message


def _validated_usage_rows(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > EVOLUTION_MAX_USAGE_ITEMS:
        raise ValueError("usage_patterns must be a bounded list")
    rows: list[dict] = []
    for row in value:
        if not isinstance(row, dict) or set(row) != {
            "source", "subject_id", "time_bucket", "uses", "active_seconds", "days",
        }:
            raise ValueError("usage row contains unsupported fields")
        source = row.get("source")
        bucket = row.get("time_bucket")
        if source not in _ALLOWED_SOURCES or bucket not in _ALLOWED_BUCKETS:
            raise ValueError("usage row identifiers are invalid")
        subject_id = normalise_identifier(row.get("subject_id"), source=source)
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
            raise ValueError("usage counters are invalid")
        rows.append({
            "source": source,
            "subject_id": subject_id,
            "time_bucket": bucket,
            "uses": uses,
            "active_seconds": active_seconds,
            "days": days,
        })
    return rows


def _validate_profile(value: object) -> str:
    profile = str(value or "default").strip() or "default"
    if len(profile) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in profile):
        raise ValueError("profile identifier is invalid")
    return profile


def _default_mind_factory(
    data_dir: Path,
    profile: str,
    usage_provider: Callable[..., list[dict]],
):
    from noah import __version__
    from noah.config import load as load_config
    from noah.mind import Mind

    cfg = load_config() or {}
    mind_cfg = cfg.get("mind") if isinstance(cfg.get("mind"), dict) else {}
    if not bool(mind_cfg.get("enabled", True)):
        raise RuntimeError("mind_disabled")
    return Mind(
        data_dir=data_dir / "mind",
        profile=profile,
        cfg=cfg,
        version=str(__version__ or ""),
        usage_provider=usage_provider,
    )


class EvolutionWorkerRuntime:
    """Own the worker state, immutable profile, engine, and background job."""

    def __init__(
        self,
        data_dir: str | Path,
        profile: str,
        *,
        mind_factory: Callable[..., object] | None = None,
        output_stream=None,
    ) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.profile = _validate_profile(profile)
        self._mind_factory = mind_factory or _default_mind_factory
        self._output = output_stream
        self._output_lock = threading.RLock()
        self._state_lock = threading.RLock()
        self._job_lock = threading.Lock()
        self._jobs: list[threading.Thread] = []
        self._mind = None
        self._usage_enabled = False
        self._retention_days = 90
        self._usage_rows: list[dict] = []
        self._last_user_activity = 0.0
        self._stopping = False

    def _usage_provider(self, *, limit: int = EVOLUTION_MAX_USAGE_ITEMS) -> list[dict]:
        with self._state_lock:
            return [dict(row) for row in self._usage_rows[:max(0, min(EVOLUTION_MAX_USAGE_ITEMS, int(limit)))]]

    def _ensure_mind(self):
        with self._state_lock:
            mind = self._mind
            if mind is None:
                mind = self._mind_factory(
                    self.data_dir,
                    self.profile,
                    self._usage_provider,
                )
                self._mind = mind
            evolution = getattr(mind, "evolution", None)
            configure_usage = getattr(evolution, "configure_usage_patterns", None)
            if callable(configure_usage):
                configure_usage(
                    enabled=self._usage_enabled,
                    retention_days=self._retention_days,
                    usage_provider=self._usage_provider if self._usage_enabled else None,
                )
            if self._last_user_activity > 0.0:
                mark_activity = getattr(evolution, "mark_user_activity", None)
                if callable(mark_activity):
                    mark_activity(ts=self._last_user_activity)
            return mind

    def _write(self, message: dict) -> bool:
        output = self._output
        if output is None:
            return False
        try:
            line = json.dumps(
                message,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError, OverflowError):
            return False
        if len(line.encode("utf-8")) > EVOLUTION_MAX_MESSAGE_BYTES:
            return False
        with self._output_lock:
            try:
                output.write(line + "\n")
                output.flush()
                return True
            except (OSError, ValueError, BrokenPipeError):
                self._stopping = True
                return False

    def _usage_settings(self, payload: dict) -> dict:
        if set(payload) != {"enabled", "retention_days"}:
            raise ValueError("usage configuration contains unsupported fields")
        enabled = payload.get("enabled")
        retention_days = payload.get("retention_days")
        if type(enabled) is not bool:
            raise ValueError("usage consent must be boolean")
        if type(retention_days) is not int or not 7 <= retention_days <= 365:
            raise ValueError("usage retention is outside the accepted range")
        return {"enabled": enabled, "retention_days": retention_days}

    @staticmethod
    def _task_summary(result: object) -> dict:
        if not isinstance(result, dict):
            return {"status": "idle"}
        summary = {"status": "complete"}
        for key in ("mode", "cycles", "background_cycles", "night_cycles", "new_ideas_count"):
            value = result.get(key)
            if key == "mode" and isinstance(value, str):
                summary[key] = value[:24]
            elif type(value) is int and 0 <= value <= 1_000_000_000:
                summary[key] = value
        return summary

    def _start_job(
        self,
        *,
        request_id: int,
        task: str,
        payload: dict,
        wait_for_result: bool,
    ) -> dict | None:
        if not self._job_lock.acquire(blocking=False):
            return _reply(request_id, ok=False, result={"error": "busy"}, error="busy")

        event_name = "pulse_complete" if task == "pulse" else "review_complete"
        job_holder: list[threading.Thread] = []

        def _run() -> None:
            message = None
            try:
                mind = self._ensure_mind()
                evolution = getattr(mind, "evolution", None)
                if evolution is None:
                    raise RuntimeError("evolution_unavailable")
                with self._state_lock:
                    self._usage_rows = list(payload.get("usage_patterns") or [])
                if task == "pulse":
                    result = evolution.pulse(
                        user_busy=payload["user_busy"],
                    )
                    summary = self._task_summary(result)
                    message = (_reply(request_id, ok=True, result=summary) if wait_for_result
                               else _event(request_id, event_name, ok=True, result=summary))
                else:
                    text = evolution.review_now(
                        trigger=payload["trigger"],
                        background=False,
                    )
                    if wait_for_result:
                        # Keep the synchronous answer within the IPC frame limit.
                        answer = str(text or "")[:6000]
                        message = _reply(request_id, ok=True, result={"text": answer})
                    else:
                        message = _event(request_id, event_name, ok=True, result={"status": "complete"})
            except Exception:
                _jlog = None
                try:
                    from noah.journal import log as _jlog
                except Exception:
                    pass
                if callable(_jlog):
                    try:
                        _jlog("разум", "evolution_worker_task_error", detail=task, level="e")
                    except Exception:
                        pass
                message = (_reply(request_id, ok=False, error="cycle_failed") if wait_for_result
                           else _event(request_id, event_name, ok=False, error="cycle_failed"))
            finally:
                try:
                    # Release before notifying the parent, but serialize the
                    # notification ahead of replies that observe the idle state.
                    with self._output_lock:
                        self._job_lock.release()
                        if message is not None:
                            self._write(message)
                finally:
                    if job_holder:
                        try:
                            self._jobs.remove(job_holder[0])
                        except ValueError:
                            pass

        thread = threading.Thread(
            target=_run,
            daemon=True,
            name=f"noah-selfdev-{task}",
        )
        job_holder.append(thread)
        self._jobs.append(thread)
        thread.start()
        return None

    def handle(self, message: object) -> tuple[dict | None, bool]:
        if not isinstance(message, dict):
            return _reply(None, ok=False, error="invalid_request"), False
        request_id = message.get("id")
        if type(request_id) is not int or not 0 < request_id <= EVOLUTION_MAX_REQUEST_ID:
            request_id = None
        if set(message) != {"protocol", "version", "id", "cmd", "payload"}:
            return _reply(request_id, ok=False, error="invalid_request"), False
        if (
            message.get("protocol") != EVOLUTION_PROTOCOL
            or type(message.get("version")) is not int
            or message.get("version") != EVOLUTION_PROTOCOL_VERSION
            or request_id is None
        ):
            return _reply(request_id, ok=False, error="protocol_mismatch"), False
        command = message.get("cmd")
        payload = message.get("payload")
        if not isinstance(command, str) or not isinstance(payload, dict):
            return _reply(request_id, ok=False, error="invalid_request"), False

        try:
            if command == "ping" and not payload:
                return _reply(request_id, ok=True, result={"state": "ready"}), False
            if command == "configure_usage":
                settings = self._usage_settings(payload)
                with self._state_lock:
                    self._usage_enabled = settings["enabled"]
                    self._retention_days = settings["retention_days"]
                mind = self._mind
                if mind is not None:
                    evolution = getattr(mind, "evolution", None)
                    configure_usage = getattr(evolution, "configure_usage_patterns", None)
                    if callable(configure_usage):
                        configure_usage(
                            enabled=settings["enabled"],
                            retention_days=settings["retention_days"],
                            usage_provider=self._usage_provider if settings["enabled"] else None,
                        )
                if not settings["enabled"]:
                    with self._state_lock:
                        self._usage_rows = []
                return _reply(request_id, ok=True, result={"configured": True}), False
            if command == "mark_activity":
                if set(payload) != {"ts"}:
                    raise ValueError("activity payload contains unsupported fields")
                stamp = payload.get("ts")
                if type(stamp) not in (int, float):
                    raise ValueError("activity timestamp must be numeric")
                stamp = float(stamp)
                if not math.isfinite(stamp) or stamp < 0 or stamp > time.time() + 86_400:
                    raise ValueError("activity timestamp is invalid")
                with self._state_lock:
                    self._last_user_activity = stamp
                    mind = self._mind
                if mind is not None:
                    mark_activity = getattr(getattr(mind, "evolution", None), "mark_user_activity", None)
                    if callable(mark_activity):
                        mark_activity(ts=stamp)
                return _reply(request_id, ok=True, result={"recorded": True}), False
            if command == "status" and not payload:
                return _reply(request_id, ok=True, result={
                    "busy": self._job_lock.locked(),
                    "engine_ready": self._mind is not None,
                }), False
            if command == "pulse":
                if set(payload) != {"user_busy", "wait", "usage_patterns"}:
                    raise ValueError("pulse payload contains unsupported fields")
                if type(payload.get("user_busy")) is not bool or type(payload.get("wait")) is not bool:
                    raise ValueError("pulse flags must be booleans")
                rows = _validated_usage_rows(payload.get("usage_patterns"))
                task_payload = {
                    "user_busy": payload["user_busy"],
                    "usage_patterns": rows,
                }
                wait_for_result = payload["wait"]
                task_reply = self._start_job(
                    request_id=request_id,
                    task="pulse",
                    payload=task_payload,
                    wait_for_result=wait_for_result,
                )
                if task_reply is not None:
                    return task_reply, False
                if wait_for_result:
                    # The worker thread sends the final response after pulse().
                    return None, False
                return _reply(request_id, ok=True, result={"started": True}), False
            if command == "review":
                if set(payload) != {"trigger", "background", "usage_patterns"}:
                    raise ValueError("review payload contains unsupported fields")
                trigger = payload.get("trigger")
                background = payload.get("background")
                if (
                    not isinstance(trigger, str)
                    or not trigger.strip()
                    or len(trigger) > EVOLUTION_MAX_TRIGGER_CHARS
                    or any(ord(char) < 32 or ord(char) == 127 for char in trigger)
                    or type(background) is not bool
                ):
                    raise ValueError("review request is invalid")
                rows = _validated_usage_rows(payload.get("usage_patterns"))
                task_reply = self._start_job(
                    request_id=request_id,
                    task="review",
                    payload={
                        "trigger": trigger.strip(),
                        "usage_patterns": rows,
                    },
                    wait_for_result=not background,
                )
                if task_reply is not None:
                    return task_reply, False
                if background:
                    return _reply(request_id, ok=True, result={"started": True}), False
                # The worker thread sends the final report after review_now().
                return None, False
            if command == "shutdown" and not payload:
                self._stopping = True
                return _reply(request_id, ok=True, result={"stopping": True}), True
            return _reply(request_id, ok=False, error="unknown_command"), False
        except (TypeError, ValueError, OverflowError):
            return _reply(request_id, ok=False, error="invalid_payload"), False
        except Exception:
            return _reply(request_id, ok=False, error="request_failed"), False

    def serve(self, input_stream, output_stream) -> int:
        self._output = output_stream
        while not self._stopping:
            try:
                raw_line = input_stream.readline(EVOLUTION_MAX_MESSAGE_BYTES + 1)
            except (OSError, ValueError):
                break
            if not raw_line:
                break
            ended = raw_line.endswith(b"\n") if isinstance(raw_line, bytes) else raw_line.endswith("\n")
            if isinstance(raw_line, bytes):
                oversized = len(raw_line) > EVOLUTION_MAX_MESSAGE_BYTES
                if not oversized:
                    try:
                        line = raw_line.decode("utf-8", errors="strict")
                    except UnicodeDecodeError:
                        continue
                else:
                    line = ""
            elif isinstance(raw_line, str):
                line = raw_line
                oversized = len(line.encode("utf-8", errors="replace")) > EVOLUTION_MAX_MESSAGE_BYTES
            else:
                continue
            if oversized:
                if not ended:
                    while True:
                        try:
                            tail = input_stream.readline(4096)
                        except (OSError, ValueError):
                            tail = b"" if isinstance(raw_line, bytes) else ""
                        if not tail or (tail.endswith(b"\n") if isinstance(tail, bytes) else tail.endswith("\n")):
                            break
                continue
            try:
                message = json.loads(line)
            except (json.JSONDecodeError, RecursionError, UnicodeDecodeError):
                continue
            response, stop = self.handle(message)
            if response is not None:
                self._write(response)
            if stop:
                break

        # Give an active task a short graceful window. If a model call is still
        # blocking, the parent will terminate this process; no work migrates to
        # the primary core and SQLite will recover any incomplete transaction.
        deadline = time.monotonic() + 1.0
        for thread in list(self._jobs):
            if thread is threading.current_thread():
                continue
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        if not any(thread.is_alive() for thread in self._jobs):
            mind = self._mind
            if mind is not None:
                close = getattr(mind, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
            self._mind = None
        return 0


def serve(input_stream, output_stream, *, data_dir, profile, mind_factory=None) -> int:
    """Convenient seam for in-memory protocol tests."""
    runtime = EvolutionWorkerRuntime(
        data_dir,
        profile,
        mind_factory=mind_factory,
        output_stream=output_stream,
    )
    return runtime.serve(input_stream, output_stream)


def _worker_stdio() -> tuple[object, object, list[object]]:
    """Recover inherited pipe handles for PyInstaller's windowed executable."""
    input_stream = sys.stdin
    output_stream = sys.stdout
    owned: list[object] = []
    missing = [fd for fd, stream in ((0, input_stream), (1, output_stream)) if stream is None]
    # The parent speaks UTF-8 regardless of the inherited console code page.
    # Read raw bytes so malformed input is rejected per line by serve().
    if input_stream is not None:
        input_stream = getattr(input_stream, "buffer", input_stream)
    if output_stream is not None and hasattr(output_stream, "reconfigure"):
        output_stream.reconfigure(encoding="utf-8", errors="strict", newline="\n")

    for fd in missing:
        mode = "rb" if fd == 0 else "w"
        if os.name == "nt":
            import ctypes
            import msvcrt

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]
            kernel32.GetStdHandle.restype = ctypes.c_void_p
            std_handle = 0xFFFFFFF6 if fd == 0 else 0xFFFFFFF5
            handle = kernel32.GetStdHandle(std_handle)
            if handle in (None, 0, ctypes.c_void_p(-1).value):
                raise OSError("worker inherited stdio handle is unavailable")
            flags = (os.O_RDONLY if fd == 0 else os.O_WRONLY) | getattr(os, "O_BINARY", 0)
            descriptor = msvcrt.open_osfhandle(int(handle), flags)
        else:
            descriptor = fd
        stream = (os.fdopen(descriptor, mode) if fd == 0 else
                  os.fdopen(descriptor, mode, encoding="utf-8", errors="strict", newline="\n"))
        owned.append(stream)
        if fd == 0:
            input_stream = stream
        else:
            output_stream = stream
    return input_stream, output_stream, owned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Noah self-development evolution core")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--profile", required=True)
    args = parser.parse_args(argv)
    try:
        input_stream, output_stream, owned = _worker_stdio()
    except (OSError, ValueError):
        return 2
    runtime = EvolutionWorkerRuntime(args.data_dir, args.profile, output_stream=output_stream)
    try:
        return runtime.serve(input_stream, output_stream)
    except BrokenPipeError:
        return 0
    except OSError:
        return 2
    finally:
        for stream in owned:
            try:
                stream.close()
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
