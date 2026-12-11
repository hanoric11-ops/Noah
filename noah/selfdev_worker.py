"""Изолированный worker ядра саморазвития для агрегирования usage-метаданных.

Обмен с родителем идёт только JSONL по stdin/stdout (без сокета и pickle).
Сырые события не сохраняются: SQLite хранит дневные агрегаты по функции/
идентификатору foreground-приложения и крупному времени суток. Опциональный
сэмплер ОС читает только имя foreground-процесса и время простоя, не контент.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sqlite3
import sys
import threading
from pathlib import Path
from typing import BinaryIO

try:
    from .selfdev_protocol import (
        ALLOWED_SOURCES as _ALLOWED_SOURCES,
        MAX_MESSAGE_BYTES,
        MAX_REQUEST_ID,
        PROTOCOL,
        PROTOCOL_VERSION,
        normalise_app_exclusions as _normalise_app_exclusions,
        normalise_identifier as _normalise_identifier,
    )
    from .os_activity import DesktopActivityMonitor
except ImportError:  # direct source execution: python noah/selfdev_worker.py
    from selfdev_protocol import (
        ALLOWED_SOURCES as _ALLOWED_SOURCES,
        MAX_MESSAGE_BYTES,
        MAX_REQUEST_ID,
        PROTOCOL,
        PROTOCOL_VERSION,
        normalise_app_exclusions as _normalise_app_exclusions,
        normalise_identifier as _normalise_identifier,
    )
    from os_activity import DesktopActivityMonitor


def _time_bucket(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


class UsagePatternStore:
    """Хранит только локальные дневные агрегаты по одному профилю Noah."""

    def __init__(self, db_path: str | Path, retention_days: int = 90) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.retention_days = max(7, min(365, int(retention_days)))
        self._lock = threading.RLock()
        if os.name != "nt":
            try:
                os.chmod(self.path.parent, 0o700)
            except OSError:
                pass
        self._conn = sqlite3.connect(
            str(self.path), timeout=5.0, check_same_thread=False,
        )
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA secure_delete=ON")
        self._conn.execute(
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
        self._conn.commit()
        self._last_prune_day = dt.date.today()
        self.prune(today=self._last_prune_day)
        if os.name != "nt":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    def _prune_if_due(self) -> None:
        today = dt.date.today()
        if today != self._last_prune_day:
            self._prune_locked(today)
            self._last_prune_day = today

    def _prune_locked(self, today: dt.date) -> None:
        cutoff = today - dt.timedelta(days=self.retention_days)
        self._conn.execute("DELETE FROM usage_daily WHERE day < ?", (cutoff.isoformat(),))
        self._conn.commit()

    def record(
        self,
        source: str,
        subject_id: str,
        active_seconds: int = 0,
        *,
        event_count: int = 1,
        now: dt.datetime | None = None,
    ) -> None:
        if (type(active_seconds) is not int or not 0 <= active_seconds <= 3600
                or type(event_count) is not int or event_count < 0):
            raise ValueError("usage counters are outside the accepted range")
        if event_count == 0 and active_seconds == 0:
            return
        with self._lock:
            self._prune_if_due()
            local_now = now.astimezone() if now is not None else dt.datetime.now().astimezone()
            day = local_now.date().isoformat()
            bucket = _time_bucket(local_now.hour)
            self._conn.execute(
                """INSERT INTO usage_daily
                       (day, time_bucket, source, subject_id, event_count, active_seconds)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(day, time_bucket, source, subject_id) DO UPDATE SET
                       event_count = event_count + excluded.event_count,
                       active_seconds = active_seconds + excluded.active_seconds""",
                (day, bucket, source, subject_id, event_count, active_seconds),
            )
            self._conn.commit()

    def summary(self, limit: int = 30) -> list[dict]:
        """Вернуть короткую сводку, не вытесняя один источник другим."""
        limit = max(1, min(50, int(limit)))
        by_source: dict[str, list[dict]] = {}
        with self._lock:
            self._prune_if_due()
            for source in sorted(_ALLOWED_SOURCES):
                rows = self._conn.execute(
                    """SELECT source, subject_id, time_bucket,
                              SUM(event_count), SUM(active_seconds), COUNT(DISTINCT day)
                         FROM usage_daily
                        WHERE source = ?
                        GROUP BY source, subject_id, time_bucket
                        ORDER BY SUM(event_count) DESC, SUM(active_seconds) DESC,
                                 source, subject_id, time_bucket
                        LIMIT ?""",
                    (source, limit),
                ).fetchall()
                by_source[source] = [
                    {
                        "source": str(row[0]),
                        "subject_id": str(row[1]),
                        "time_bucket": str(row[2]),
                        "uses": int(row[3]),
                        "active_seconds": int(row[4]),
                        "days": int(row[5]),
                    }
                    for row in rows
                ]

        quota = limit // max(1, len(by_source))
        selected = [
            item
            for source in sorted(by_source)
            for item in by_source[source][:quota]
        ]
        selected_keys = {
            (item["source"], item["subject_id"], item["time_bucket"])
            for item in selected
        }
        remaining = limit - len(selected)
        if remaining > 0:
            extras = [
                item
                for source in sorted(by_source)
                for item in by_source[source][quota:]
                if (item["source"], item["subject_id"], item["time_bucket"])
                not in selected_keys
            ]
            extras.sort(key=lambda item: (
                -item["uses"], -item["active_seconds"], item["source"],
                item["subject_id"], item["time_bucket"],
            ))
            selected.extend(extras[:remaining])
        selected.sort(key=lambda item: (
            -item["uses"], -item["active_seconds"], item["source"],
            item["subject_id"], item["time_bucket"],
        ))
        return selected

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM usage_daily")
            self._conn.commit()

    def prune(self, *, today: dt.date | None = None) -> None:
        target_day = today or dt.date.today()
        with self._lock:
            self._prune_locked(target_day)
            if target_day == dt.date.today():
                self._last_prune_day = target_day

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def _reply(request_id: int | None, *, ok: bool, result=None, error: str = "") -> dict:
    response = {
        "protocol": PROTOCOL,
        "version": PROTOCOL_VERSION,
        "id": request_id,
        "ok": bool(ok),
    }
    if ok:
        response["result"] = result if result is not None else {}
    else:
        response["error"] = error or "request_failed"
    return response


def _normalise_worker_settings(payload: dict) -> dict:
    """Validate a runtime settings update at the worker IPC boundary."""
    expected = {
        "enabled", "paused", "monitor_os_apps", "idle_after_seconds",
        "retention_days", "excluded_apps",
    }
    if set(payload) != expected:
        raise ValueError("worker settings contain unsupported fields")
    if any(type(payload[key]) is not bool for key in (
        "enabled", "paused", "monitor_os_apps",
    )):
        raise ValueError("worker settings flags must be booleans")
    idle_after = payload.get("idle_after_seconds")
    retention_days = payload.get("retention_days")
    if type(idle_after) is not int or not 30 <= idle_after <= 3600:
        raise ValueError("idle threshold is outside the accepted range")
    if type(retention_days) is not int or not 7 <= retention_days <= 365:
        raise ValueError("retention is outside the accepted range")
    excluded_apps = _normalise_app_exclusions(payload.get("excluded_apps"), strict=True)
    return {
        "enabled": payload["enabled"],
        "paused": payload["paused"],
        "monitor_os_apps": payload["monitor_os_apps"],
        "idle_after_seconds": idle_after,
        "retention_days": retention_days,
        "excluded_apps": excluded_apps,
    }


def _handle_request(
    message: object,
    store: UsagePatternStore,
    *,
    collection_enabled: bool = True,
    monitor_os_enabled: bool = True,
    excluded_apps: object = (),
) -> tuple[dict, bool]:
    if not isinstance(message, dict):
        return _reply(None, ok=False, error="invalid_request"), False
    request_id = message.get("id")
    if (type(request_id) is not int or request_id <= 0
            or request_id > MAX_REQUEST_ID):
        request_id = None
    expected_keys = {"protocol", "version", "id", "cmd", "payload"}
    if set(message) != expected_keys:
        return _reply(request_id, ok=False, error="invalid_request"), False
    if (message.get("protocol") != PROTOCOL
            or type(message.get("version")) is not int
            or message.get("version") != PROTOCOL_VERSION
            or request_id is None):
        return _reply(request_id, ok=False, error="protocol_mismatch"), False

    command = message.get("cmd")
    payload = message.get("payload")
    if not isinstance(command, str) or not isinstance(payload, dict):
        return _reply(request_id, ok=False, error="invalid_request"), False
    try:
        if command == "ping" and not payload:
            return _reply(request_id, ok=True, result={"state": "ready"}), False
        if command == "configure":
            _normalise_worker_settings(payload)
            return _reply(request_id, ok=True, result={"configured": True}), False
        if command == "record_usage":
            if not collection_enabled:
                return _reply(request_id, ok=False, error="collection_disabled"), False
            source = payload.get("source")
            if source == "os_app" and not monitor_os_enabled:
                return _reply(request_id, ok=False, error="app_monitoring_disabled"), False
            if source not in _ALLOWED_SOURCES:
                raise ValueError("usage source is not allowed")
            expected_payload = {"source", "function_id"} if source == "noah_function" else {
                "source", "app_id", "active_seconds",
            }
            if set(payload) != expected_payload:
                raise ValueError("usage payload contains unsupported fields")
            identifier_key = "function_id" if source == "noah_function" else "app_id"
            subject_id = _normalise_identifier(payload.get(identifier_key), source=source)
            if (source == "os_app"
                    and subject_id in _normalise_app_exclusions(excluded_apps)):
                return _reply(request_id, ok=False, error="application_excluded"), False
            active_seconds = payload.get("active_seconds", 0)
            if (type(active_seconds) not in (int, float)
                    or not math.isfinite(float(active_seconds))
                    or active_seconds < 0 or active_seconds > 3600):
                raise ValueError("active_seconds is outside the accepted range")
            if source == "noah_function" and active_seconds != 0:
                raise ValueError("function events cannot include durations")
            store.record(source, subject_id, int(round(active_seconds)))
            return _reply(request_id, ok=True, result={"stored": True}), False
        if command == "summary":
            if set(payload) - {"limit"}:
                raise ValueError("summary payload contains unsupported fields")
            limit = payload.get("limit", 30)
            if type(limit) is not int or not 1 <= limit <= 50:
                raise ValueError("summary limit is invalid")
            return _reply(request_id, ok=True, result={"items": store.summary(limit)}), False
        if command == "clear" and not payload:
            store.clear()
            return _reply(request_id, ok=True, result={"cleared": True}), False
        if command == "shutdown" and not payload:
            return _reply(request_id, ok=True, result={"state": "stopping"}), True
        return _reply(request_id, ok=False, error="unknown_command"), False
    except (OverflowError, TypeError, ValueError):
        return _reply(request_id, ok=False, error="invalid_payload"), False
    except sqlite3.Error:
        return _reply(request_id, ok=False, error="storage_error"), False


def serve(
    input_stream: BinaryIO,
    output_stream: BinaryIO,
    store: UsagePatternStore,
    *,
    monitor_os: bool = False,
    idle_after_seconds: int = 120,
    excluded_apps: object = (),
) -> None:
    monitor = None
    collection_enabled = bool(monitor_os)
    active_settings = {
        "enabled": bool(monitor_os),
        "paused": False,
        "monitor_os_apps": bool(monitor_os),
        "idle_after_seconds": max(30, min(3600, int(idle_after_seconds))),
        "retention_days": store.retention_days,
        "excluded_apps": _normalise_app_exclusions(excluded_apps),
    }
    monitor_lock = threading.RLock()
    monitor_generation = 0

    def _make_monitor(settings: dict):
        nonlocal monitor_generation
        with monitor_lock:
            monitor_generation += 1
            generation = monitor_generation

        def _record_app_segment(
            app_id: str,
            active_seconds: int,
            new_session: bool,
            when: dt.datetime,
        ) -> None:
            try:
                safe_app_id = _normalise_identifier(app_id, source="os_app")
            except (TypeError, ValueError):
                return
            with monitor_lock:
                if (generation != monitor_generation
                        or not collection_enabled
                        or not active_settings["monitor_os_apps"]
                        or safe_app_id in active_settings["excluded_apps"]):
                    return
                store.record(
                    "os_app",
                    safe_app_id,
                    active_seconds,
                    event_count=1 if new_session else 0,
                    now=when,
                )

        try:
            candidate = DesktopActivityMonitor(
                _record_app_segment,
                idle_after_seconds=settings["idle_after_seconds"],
                excluded_apps=settings["excluded_apps"],
            )
            return candidate if candidate.start() else None
        except Exception:
            return None

    if active_settings["monitor_os_apps"]:
        monitor = _make_monitor(active_settings)

    try:
        while True:
            raw = input_stream.readline(MAX_MESSAGE_BYTES + 1)
            if not raw:
                break
            if len(raw) > MAX_MESSAGE_BYTES:
                output_stream.write(json.dumps(
                    _reply(None, ok=False, error="message_too_large"),
                    separators=(",", ":"),
                ).encode("utf-8") + b"\n")
                output_stream.flush()
                break
            request_id = None
            message = None
            try:
                message = json.loads(raw.decode("utf-8"))
                if (isinstance(message, dict)
                        and type(message.get("id")) is int
                        and 0 < message["id"] <= MAX_REQUEST_ID):
                    request_id = int(message["id"])
            except (RecursionError, UnicodeDecodeError, ValueError):
                response, stop = _reply(None, ok=False, error="invalid_json"), False
            else:
                response, stop = _handle_request(
                    message,
                    store,
                    collection_enabled=collection_enabled,
                    monitor_os_enabled=active_settings["monitor_os_apps"],
                    excluded_apps=active_settings["excluded_apps"],
                )
                if (isinstance(message, dict)
                        and message.get("cmd") == "configure"
                        and response.get("ok") is True):
                    try:
                        settings = _normalise_worker_settings(message["payload"])
                        # Invalidate any in-flight sampler callback before
                        # stopping it: stop() may flush a buffered segment, and
                        # it must not repopulate a paused, excluded, or cleared DB.
                        with monitor_lock:
                            monitor_generation += 1
                            collection_enabled = False
                        if monitor is not None:
                            monitor.stop()
                            monitor = None
                        store.retention_days = settings["retention_days"]
                        store.prune(today=dt.date.today())
                        with monitor_lock:
                            collection_enabled = bool(
                                settings["enabled"] and not settings["paused"]
                            )
                            active_settings = settings
                        if (collection_enabled
                                and settings["monitor_os_apps"]):
                            monitor = _make_monitor(settings)
                        response = _reply(
                            request_id,
                            ok=True,
                            result={
                                "configured": True,
                                "collecting": collection_enabled,
                                "monitoring": bool(monitor and monitor.running),
                            },
                        )
                    except (OSError, sqlite3.Error, TypeError, ValueError):
                        with monitor_lock:
                            monitor_generation += 1
                            collection_enabled = False
                        if monitor is not None:
                            try:
                                monitor.stop()
                            except Exception:
                                pass
                            monitor = None
                        response = _reply(
                            request_id, ok=False, error="configuration_failed",
                        )
            encoded = json.dumps(
                response, ensure_ascii=False, separators=(",", ":"),
            ).encode("utf-8")
            if len(encoded) > MAX_MESSAGE_BYTES:
                encoded = json.dumps(
                    _reply(request_id, ok=False, error="response_too_large"),
                    separators=(",", ":"),
                ).encode("utf-8")
            output_stream.write(encoded + b"\n")
            output_stream.flush()
            if stop:
                break
    finally:
        if monitor is not None:
            stopped = monitor.stop()
            if not stopped:
                # A timed-out observer must not write to the store after its
                # owner closes SQLite on worker exit.
                with monitor_lock:
                    monitor_generation += 1
                    collection_enabled = False


def _binary_stdio() -> tuple[BinaryIO, BinaryIO]:
    input_stream = getattr(sys.stdin, "buffer", None) if sys.stdin is not None else None
    output_stream = getattr(sys.stdout, "buffer", None) if sys.stdout is not None else None
    if input_stream is not None and output_stream is not None:
        return input_stream, output_stream

    if os.name == "nt":
        import ctypes
        import msvcrt

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]
        kernel32.GetStdHandle.restype = ctypes.c_void_p

        def _open_handle(std_id: int, flags: int, mode: str):
            handle = kernel32.GetStdHandle(std_id)
            invalid = ctypes.c_void_p(-1).value
            if handle in (None, 0, invalid):
                raise OSError("worker stdio handle is unavailable")
            fd = msvcrt.open_osfhandle(int(handle), flags | os.O_BINARY)
            return os.fdopen(fd, mode, buffering=0)

        if input_stream is None:
            input_stream = _open_handle(0xFFFFFFF6, os.O_RDONLY, "rb")
        if output_stream is None:
            output_stream = _open_handle(0xFFFFFFF5, os.O_WRONLY, "wb")
        return input_stream, output_stream

    if input_stream is None:
        input_stream = os.fdopen(0, "rb", buffering=0, closefd=False)
    if output_stream is None:
        output_stream = os.fdopen(1, "wb", buffering=0, closefd=False)
    return input_stream, output_stream


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Изолированное ядро саморазвития Noah")
    parser.add_argument("--db-path", required=True)
    parser.add_argument("--retention-days", type=int, default=90)
    parser.add_argument("--monitor-os", action="store_true")
    parser.add_argument("--idle-after-seconds", type=int, default=120)
    args = parser.parse_args(argv)
    try:
        store = UsagePatternStore(args.db_path, args.retention_days)
    except Exception as exc:
        if sys.stderr is not None:
            print(f"selfdev worker init failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    try:
        input_stream, output_stream = _binary_stdio()
        serve(
            input_stream,
            output_stream,
            store,
            monitor_os=args.monitor_os,
            idle_after_seconds=args.idle_after_seconds,
        )
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
