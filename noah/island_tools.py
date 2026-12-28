"""Clean-room движок утилит Островка Ноя (мульти-таймеры, Keep Awake, телеметрия, пипетка, созвоны).

Полностью оригинальная реализация на стандартном Python + опциональном psutil
и ленивом Qt без сторонних лицензируемых компонентов или внешних библиотек:
  • TimerManager — несколько независимых именованных таймеров + пресеты + секундомер;
  • KeepAwakeController — «Кофе-режим» (не давать ПК/экрану уснуть на Windows/Linux);
  • TelemetrySampler — живой кольцевой буфер телеметрии (CPU, RAM, GPU, сеть ↓↑, батарея)
    для мини-графиков (sparklines) в Островке и Командном центре;
  • detect_meeting_url — распознавание ссылок видеосозвонов (Zoom/Meet/Teams/Telemost/Jazz/Talk);
  • pick_screen_color / format_color_info — экранная пипетка HEX/RGB/HSL.
"""
from __future__ import annotations

import atexit
import colorsys
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import weakref
from collections import deque
from typing import Any

TIMER_PRESETS: tuple[tuple[str, int], ...] = (
    ("Перерыв", 5),
    ("Короткий", 15),
    ("Фокус", 25),
    ("Спринт", 45),
    ("Час", 60),
)
TIMER_PRESET_KEYS: tuple[str, ...] = ("break_lbl", "short_lbl", "focus_lbl", "sprint_lbl", "hour_lbl")

_MEETING_URL_RE = re.compile(
    r"https://(?:[a-zA-Z0-9-]+\.)*(?:"
    r"zoom\.us/j/[^\s<>\"']+"
    r"|meet\.google\.com/[a-z]{3}-[a-z]{4}-[a-z]{3}[^\s<>\"']*"
    r"|teams\.microsoft\.com/l/meetup-join/[^\s<>\"']+"
    r"|telemost\.yandex\.[a-z]{2,4}/j/[^\s<>\"']+"
    r"|jazz\.sber(?:devices)?\.ru/[^\s<>\"']+"
    r"|ktalk\.ru/[^\s<>\"']+"
    r"|vk\.com/call/[^\s<>\"']+"
    r")",
    re.IGNORECASE,
)


def fmt_duration(seconds: float) -> str:
    """Отформатировать длительность в MM:SS или HH:MM:SS."""
    try:
        val = float(seconds or 0.0)
        sec = 0 if not math.isfinite(val) else max(0, int(round(val)))
    except (TypeError, ValueError, OverflowError):
        sec = 0
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def fmt_bytes(size: int | float) -> str:
    """Человекочитаемый размер файла (Б / КБ / МБ / ГБ)."""
    try:
        raw = float(size or 0.0)
        val = 0.0 if not math.isfinite(raw) else max(0.0, raw)
    except (TypeError, ValueError, OverflowError):
        val = 0.0
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if val < 1024.0 or unit == "ТБ":
            return f"{val:.1f} {unit}" if unit in ("ГБ", "ТБ") else f"{val:.0f} {unit}"
        val /= 1024.0
    return f"{val:.1f} ТБ"


def detect_meeting_url(text: str) -> str:
    """Найти безопасную https-ссылку на видеозвонок внутри напоминания или заметки."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    m = _MEETING_URL_RE.search(raw)
    if not m:
        return ""
    url = m.group(0).rstrip(".,!);]>\"'")
    return url


def format_color_info(r: int, g: int, b: int) -> dict[str, Any]:
    """Сформировать HEX, RGB и HSL представления цвета без внешних зависимостей."""
    rc = max(0, min(255, int(r)))
    gc = max(0, min(255, int(g)))
    bc = max(0, min(255, int(b)))
    hex_str = f"#{rc:02X}{gc:02X}{bc:02X}"
    h, l, s = colorsys.rgb_to_hls(rc / 255.0, gc / 255.0, bc / 255.0)
    h_deg = int(round(h * 360.0)) % 360
    s_pct = int(round(s * 100.0))
    l_pct = int(round(l * 100.0))
    return {
        "r": rc,
        "g": gc,
        "b": bc,
        "hex": hex_str,
        "rgb": f"rgb({rc}, {gc}, {bc})",
        "hsl": f"hsl({h_deg}, {s_pct}%, {l_pct}%)",
    }


def pick_screen_color(
    x: int | None = None,
    y: int | None = None,
    *,
    copy_to_clipboard: bool = True,
) -> dict[str, Any]:
    """Взять цвет пикселя экрана под курсором (или в (x, y)) средствами Qt."""
    try:
        from PySide6.QtGui import QCursor, QGuiApplication
    except Exception as exc:
        return {"ok": False, "error": f"Qt GUI недоступен: {exc}"}

    app = QGuiApplication.instance()
    if app is None:
        return {"ok": False, "error": "Графическая сессия Qt не запущена."}

    try:
        pt = QCursor.pos() if (x is None or y is None) else None
        px = int(pt.x() if x is None else x)
        py = int(pt.y() if y is None else y)
    except Exception as exc:
        return {"ok": False, "error": f"Некорректные координаты пипетки: {exc}"}
    scr = None
    try:
        from PySide6.QtCore import QPoint
        scr = QGuiApplication.screenAt(QPoint(px, py)) or QGuiApplication.primaryScreen()
    except Exception:
        scr = QGuiApplication.primaryScreen()

    if scr is None:
        return {"ok": False, "error": "Не найден экран для захвата пикселя."}

    try:
        geo = scr.geometry()
        rel_x = px - int(geo.x())
        rel_y = py - int(geo.y())
        pix = scr.grabWindow(0, rel_x, rel_y, 1, 1)
        if pix.isNull():
            return {"ok": False, "error": "Не удалось захватить пиксель экрана."}
        img = pix.toImage()
        col = img.pixelColor(0, 0)
        info = format_color_info(col.red(), col.green(), col.blue())
        info.update({"ok": True, "x": px, "y": py, "copied": False})
        if copy_to_clipboard:
            try:
                cb = QGuiApplication.clipboard()
                if cb is not None:
                    cb.setText(info["hex"])
                    info["copied"] = True
            except Exception:
                pass
        return info
    except Exception as exc:
        return {"ok": False, "error": f"Ошибка пипетки: {exc}"}


class TimerManager:
    """Потокобезопасный менеджер мульти-таймеров и секундомера."""

    _MAX_TIMERS = 10

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._timers: list[dict[str, Any]] = []
        self._stopwatch: dict[str, Any] = {
            "running": False,
            "started_ts": 0.0,
            "elapsed_sec": 0.0,
            "laps": [],
        }

    def start_timer(
        self,
        minutes: float = 5.0,
        label: str = "Таймер",
        *,
        seconds: int | None = None,
        now: float | None = None,
        timer_id: str | None = None,
    ) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        try:
            if seconds is not None:
                if isinstance(seconds, bool):
                    raise ValueError("bool seconds")
                raw_sec = float(seconds)
            else:
                if isinstance(minutes, bool):
                    raise ValueError("bool minutes")
                raw_sec = float(minutes) * 60.0
            if not math.isfinite(raw_sec):
                raw_sec = 60.0
            dur = int(round(raw_sec))
        except (TypeError, ValueError, OverflowError):
            dur = 60
        dur = max(1, min(24 * 3600, dur))
        clean_lbl = " ".join(str(label or "Таймер").split())[:32] or "Таймер"
        tid = str(timer_id or f"tmr_{uuid.uuid4().hex[:8]}")
        entry = {
            "id": tid,
            "label": clean_lbl,
            "duration_sec": dur,
            "end_ts": cur + dur,
            "remaining_sec": float(dur),
            "paused": False,
            "created_ts": cur,
        }
        with self._lock:
            self._timers = [t for t in self._timers if t["id"] != tid]
            self._timers.insert(0, entry)
            self._timers = self._timers[: self._MAX_TIMERS]
            return self._format_timer(entry, cur)

    def sync_from_snapshot(
        self,
        timers: list[dict[str, Any]] | None,
        *,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Синхронизировать внутренний список таймеров со снимком от ядра (без дублирования)."""
        cur = time.monotonic() if now is None else float(now)
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in (timers or [])[: self._MAX_TIMERS]:
            if not isinstance(raw, dict):
                continue
            tid = str(raw.get("id") or "").strip()
            if not tid or tid in seen:
                continue
            seen.add(tid)
            try:
                raw_rem = raw.get("remaining_sec")
                if isinstance(raw_rem, bool):
                    continue
                rem_f = float(raw_rem or 0.0)
                if not math.isfinite(rem_f):
                    continue
                rem = max(0.0, rem_f)
                raw_dur = raw.get("duration_sec")
                if isinstance(raw_dur, bool):
                    continue
                dur_f = float(raw_dur if raw_dur is not None else max(1.0, rem))
                if not math.isfinite(dur_f):
                    continue
                dur = max(1, int(round(dur_f)))
            except (TypeError, ValueError, OverflowError):
                continue
            paused = bool(raw.get("paused"))
            if rem <= 0.0:
                continue
            lbl = " ".join(str(raw.get("label") or "Таймер").split())[:32] or "Таймер"
            cleaned.append({
                "id": tid,
                "label": lbl,
                "duration_sec": dur,
                "end_ts": cur + rem,
                "remaining_sec": rem,
                "paused": paused,
                "created_ts": cur,
            })
        with self._lock:
            self._timers = cleaned
            return [self._format_timer(t, cur) for t in self._timers]

    def pause_timer(self, timer_id: str, now: float | None = None) -> dict[str, Any] | None:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            for t in self._timers:
                if t["id"] == timer_id:
                    if not t["paused"]:
                        t["remaining_sec"] = max(0.0, float(t["end_ts"]) - cur)
                        t["paused"] = True
                    return self._format_timer(t, cur)
        return None

    def resume_timer(self, timer_id: str, now: float | None = None) -> dict[str, Any] | None:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            for t in self._timers:
                if t["id"] == timer_id:
                    if t["paused"]:
                        rem = max(1.0, float(t["remaining_sec"]))
                        t["end_ts"] = cur + rem
                        t["paused"] = False
                    return self._format_timer(t, cur)
        return None

    def toggle_timer(self, timer_id: str, now: float | None = None) -> dict[str, Any] | None:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            for t in self._timers:
                if t["id"] == timer_id:
                    if t["paused"]:
                        rem = max(1.0, float(t["remaining_sec"]))
                        t["end_ts"] = cur + rem
                        t["paused"] = False
                    else:
                        t["remaining_sec"] = max(0.0, float(t["end_ts"]) - cur)
                        t["paused"] = True
                    return self._format_timer(t, cur)
        return None

    def remove_timer(self, timer_id: str) -> bool:
        with self._lock:
            before = len(self._timers)
            self._timers = [t for t in self._timers if t["id"] != timer_id]
            return len(self._timers) < before

    def clear_timers(self) -> int:
        with self._lock:
            cnt = len(self._timers)
            self._timers = []
            return cnt

    def snapshot(self, now: float | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Вернуть (активные_таймеры, только_что_завершившиеся_таймеры)."""
        cur = time.monotonic() if now is None else float(now)
        active: list[dict[str, Any]] = []
        finished: list[dict[str, Any]] = []
        with self._lock:
            kept: list[dict[str, Any]] = []
            for t in self._timers:
                if t["paused"]:
                    rem = max(0.0, float(t["remaining_sec"]))
                    is_done = False
                else:
                    rem = max(0.0, float(t["end_ts"]) - cur)
                    is_done = rem <= 0.0
                snap = self._format_timer(t, cur, rem_override=rem)
                if is_done:
                    snap["finished"] = True
                    finished.append(snap)
                else:
                    kept.append(t)
                    active.append(snap)
            self._timers = kept
        return active, finished

    @staticmethod
    def _format_timer(t: dict[str, Any], cur: float, rem_override: float | None = None) -> dict[str, Any]:
        dur = max(1.0, float(t.get("duration_sec") or 1))
        if not math.isfinite(dur):
            dur = 1.0
        if rem_override is not None:
            rem = float(rem_override)
        elif t.get("paused"):
            rem = float(t.get("remaining_sec") or 0.0)
        else:
            rem = float(t.get("end_ts") or 0.0) - cur
        rem = 0.0 if not math.isfinite(rem) else max(0.0, rem)
        prog = max(0.0, min(1.0, (dur - rem) / dur))
        return {
            "id": str(t["id"]),
            "label": str(t["label"]),
            "duration_sec": int(dur),
            "remaining_sec": int(round(rem)),
            "remaining_str": fmt_duration(rem),
            "paused": bool(t.get("paused")),
            "progress": round(prog, 3),
            "finished": False,
        }

    # ── Секундомер ─────────────────────────────────────────────────────────
    def start_stopwatch(self, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            if not self._stopwatch["running"]:
                self._stopwatch["started_ts"] = cur
                self._stopwatch["running"] = True
            return self._sw_snap_unlocked(cur)

    def pause_stopwatch(self, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            if self._stopwatch["running"]:
                self._stopwatch["elapsed_sec"] += max(0.0, cur - float(self._stopwatch["started_ts"]))
                self._stopwatch["running"] = False
            return self._sw_snap_unlocked(cur)

    def reset_stopwatch(self) -> dict[str, Any]:
        with self._lock:
            self._stopwatch = {"running": False, "started_ts": 0.0, "elapsed_sec": 0.0, "laps": []}
            return self._sw_snap_unlocked(time.monotonic())

    def lap_stopwatch(self, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            snap = self._sw_snap_unlocked(cur)
            laps = self._stopwatch["laps"]
            laps.insert(0, {"idx": len(laps) + 1, "elapsed_sec": snap["elapsed_sec"], "elapsed_str": snap["elapsed_str"]})
            self._stopwatch["laps"] = laps[:8]
            return self._sw_snap_unlocked(cur)

    def stopwatch_snapshot(self, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            return self._sw_snap_unlocked(cur)

    def _sw_snap_unlocked(self, cur: float) -> dict[str, Any]:
        elapsed = float(self._stopwatch["elapsed_sec"])
        if self._stopwatch["running"]:
            elapsed += max(0.0, cur - float(self._stopwatch["started_ts"]))
        return {
            "running": bool(self._stopwatch["running"]),
            "elapsed_sec": round(elapsed, 2),
            "elapsed_str": fmt_duration(elapsed),
            "laps": list(self._stopwatch["laps"]),
        }


def _windows_power_request(keep_display: bool):
    """Return a release callback for a process-owned Windows power request."""
    import ctypes
    from ctypes import wintypes

    # The union includes the detailed reason layout for native alignment and
    # size, even though this request uses only the simple reason string.
    class DetailedReason(ctypes.Structure):
        _fields_ = [("module", wintypes.HMODULE), ("reason_id", wintypes.ULONG),
                    ("count", wintypes.ULONG), ("strings", ctypes.POINTER(wintypes.LPWSTR))]

    class Reason(ctypes.Union):
        _fields_ = [("simple", wintypes.LPWSTR), ("detailed", DetailedReason)]

    class Context(ctypes.Structure):
        _fields_ = [("version", wintypes.ULONG), ("flags", wintypes.DWORD), ("reason", Reason)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create, set_request, clear, close = (kernel.PowerCreateRequest, kernel.PowerSetRequest,
                                        kernel.PowerClearRequest, kernel.CloseHandle)
    create.argtypes, create.restype = (ctypes.POINTER(Context),), wintypes.HANDLE
    for call in (set_request, clear):
        call.argtypes, call.restype = (wintypes.HANDLE, ctypes.c_int), wintypes.BOOL
    close.argtypes, close.restype = (wintypes.HANDLE,), wintypes.BOOL
    context = Context(0, 1, Reason(simple="Noah Keep Awake"))
    handle = create(ctypes.byref(context))
    if not handle or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    applied = []

    def release():
        try:
            for request_type in reversed(applied):
                clear(handle, request_type)
        finally:
            if not close(handle):
                raise ctypes.WinError(ctypes.get_last_error())

    try:
        for request_type in ((1, 0) if keep_display else (1,)):
            if not set_request(handle, request_type):
                raise ctypes.WinError(ctypes.get_last_error())
            applied.append(request_type)
    except Exception:
        release()
        raise
    return release


class KeepAwakeController:
    """Нативное предотвращение засыпания ОС и экрана («Кофе-режим») без сторонних утилит."""

    def __init__(self, *, spawn_inhibit_process: bool = True) -> None:
        self._lock = threading.RLock()
        self._enabled = False
        self._keep_display = True
        self._expires_mono = 0.0
        self._duration_min = 0
        self._backend = "state"
        self._proc: subprocess.Popen | None = None
        self._spawn_inhibit = bool(spawn_inhibit_process)
        self._windows_release = None
        self._timer: threading.Timer | None = None
        self._error = ""

    def _apply_os_unlocked(self, enable: bool, keep_display: bool) -> str:
        # Завершаем предыдущий ингибитор на Linux, если был запущен
        if self._proc is not None:
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
                else:
                    self._proc.terminate()
                self._proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._proc.kill()
                    self._proc.wait(timeout=1.5)
                except Exception:
                    pass
            self._proc = None

        self._error = ""
        if self._windows_release is not None:
            try:
                self._windows_release()
            except OSError:
                self._error = "Windows не подтвердил освобождение запроса питания."
                return "windows:power-request"
            self._windows_release = None

        if not self._spawn_inhibit:
            return "state"
        if sys.platform.startswith("win"):
            if enable:
                try:
                    self._windows_release = _windows_power_request(keep_display)
                except OSError:
                    self._error = "Windows не принял запрос на предотвращение сна."
            return "windows:power-request"

        if sys.platform.startswith("linux"):
            inh = shutil.which("systemd-inhibit")
            if enable and inh and self._spawn_inhibit:
                try:
                    self._proc = subprocess.Popen(
                        [
                            inh,
                            "--what=idle:sleep",
                            "--who=Noah",
                            "--why=Noah Keep Awake",
                            "--mode=block",
                            "cat",
                        ],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    if self._proc.poll() is not None:
                        raise OSError("systemd-inhibit exited")
                    if not getattr(self, "_atexit_registered", False):
                        self._atexit_registered = True
                        ref = weakref.ref(self)

                        def _cleanup_inhibit(r=ref) -> None:
                            obj = r()
                            if obj is not None:
                                try:
                                    obj.disable()
                                except Exception:
                                    pass

                        atexit.register(_cleanup_inhibit)
                    return "linux:systemd-inhibit"
                except Exception:
                    self._proc = None
            if enable:
                self._error = "Не удалось запустить systemd-inhibit."
            return "linux:state"

        if enable:
            self._error = "Предотвращение сна недоступно на этой платформе."
        return "state"

    def _cancel_timer_unlocked(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def enable(
        self,
        *,
        duration_min: int = 0,
        keep_display: bool = True,
        now: float | None = None,
    ) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        try:
            if isinstance(duration_min, bool):
                mins = 0
            else:
                mf = float(duration_min or 0)
                mins = 0 if not math.isfinite(mf) else max(0, min(1440, int(round(mf))))
        except (TypeError, ValueError, OverflowError):
            mins = 0
        with self._lock:
            self._cancel_timer_unlocked()
            self._enabled = True
            self._keep_display = bool(keep_display)
            self._duration_min = mins
            self._expires_mono = (cur + mins * 60.0) if mins > 0 else 0.0
            self._backend = self._apply_os_unlocked(True, self._keep_display)
            if self._error:
                self._enabled = False
                self._duration_min = 0
                self._expires_mono = 0.0
            elif mins > 0 and now is None and (self._windows_release is not None or self._proc is not None):
                self._timer = threading.Timer(mins * 60, self.status)
                self._timer.daemon = True
                self._timer.start()
            return self._status_unlocked(cur)

    def disable(self, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            self._cancel_timer_unlocked()
            self._enabled = False
            self._expires_mono = 0.0
            self._duration_min = 0
            self._backend = self._apply_os_unlocked(False, False)
            return self._status_unlocked(cur)

    def toggle(
        self,
        *,
        duration_min: int = 0,
        keep_display: bool = True,
        now: float | None = None,
    ) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            if self.status(now=cur)["enabled"]:
                return self.disable(now=cur)
            return self.enable(duration_min=duration_min, keep_display=keep_display, now=now)

    def status(self, now: float | None = None) -> dict[str, Any]:
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            if self._enabled and self._expires_mono > 0.0 and cur >= self._expires_mono:
                self._cancel_timer_unlocked()
                self._enabled = False
                self._expires_mono = 0.0
                self._duration_min = 0
                self._backend = self._apply_os_unlocked(False, False)
            elif self._enabled and self._proc is not None and self._proc.poll() is not None:
                self._proc = None
                self._enabled = False
                self._expires_mono = 0.0
                self._duration_min = 0
                self._error = "Процесс systemd-inhibit завершился; сон не заблокирован."
            return self._status_unlocked(cur)

    def _status_unlocked(self, cur: float) -> dict[str, Any]:
        rem = max(0, int(round(self._expires_mono - cur))) if (self._enabled and self._expires_mono > 0.0) else 0
        if self._error:
            summary = self._error
        elif not self._enabled:
            summary = "Режим «Не спать» выключен."
        elif rem > 0:
            summary = f"Кофе-режим активен (осталось {fmt_duration(rem)})."
        else:
            summary = "Кофе-режим активен (без ограничения времени)."
        return {
            "ok": not self._error,
            "error": self._error,
            "enabled": bool(self._enabled),
            "keep_display": bool(self._keep_display),
            "duration_min": int(self._duration_min),
            "remaining_sec": rem,
            "remaining_str": fmt_duration(rem) if rem > 0 else "∞",
            "backend": self._backend,
            "summary": summary,
        }


class TelemetrySampler:
    """Живой кольцевой буфер телеметрии ПК для графиков Островка."""

    def __init__(self, max_points: int = 24) -> None:
        self._lock = threading.Lock()
        self._max = max(2, int(max_points))
        self._cpu_hist: deque[float] = deque(maxlen=self._max)
        self._ram_hist: deque[float] = deque(maxlen=self._max)
        self._gpu_hist: deque[float] = deque(maxlen=self._max)
        self._net_hist: deque[float] = deque(maxlen=self._max)
        self._last_net_ts: float = 0.0
        self._last_rx: int = 0
        self._last_tx: int = 0

    def push_values(
        self,
        *,
        cpu_pct: float,
        ram_pct: float,
        gpu_util_pct: float | None = None,
        net_rx_kbps: float = 0.0,
        net_tx_kbps: float = 0.0,
        ram_used_gb: float = 0.0,
        ram_total_gb: float = 0.0,
        disk_free_gb: float | None = None,
        disk_used_pct: float | None = None,
        battery_pct: int | None = None,
        battery_plugged: bool | None = None,
        battery_secs_left: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            def _fin_pct(val: Any) -> float:
                try:
                    f = float(0.0 if val is None else val)
                    return round(max(0.0, min(100.0, f)), 1) if math.isfinite(f) else 0.0
                except (TypeError, ValueError):
                    return 0.0

            def _fin_pos(val: Any) -> float:
                try:
                    f = float(0.0 if val is None else val)
                    return round(max(0.0, f), 1) if math.isfinite(f) else 0.0
                except (TypeError, ValueError):
                    return 0.0

            cpu_v = _fin_pct(cpu_pct)
            ram_v = _fin_pct(ram_pct)
            gpu_v = _fin_pct(gpu_util_pct) if gpu_util_pct is not None else None
            rx_v = _fin_pos(net_rx_kbps)
            tx_v = _fin_pos(net_tx_kbps)
            self._cpu_hist.append(cpu_v)
            self._ram_hist.append(ram_v)
            if gpu_v is not None:
                self._gpu_hist.append(gpu_v)
            self._net_hist.append(round(rx_v + tx_v, 1))
            return {
                "cpu_pct": cpu_v,
                "ram_pct": ram_v,
                "ram_used_gb": _fin_pos(ram_used_gb),
                "ram_total_gb": _fin_pos(ram_total_gb),
                "gpu_util_pct": gpu_v,
                "net_rx_kbps": rx_v,
                "net_tx_kbps": tx_v,
                "disk_free_gb": disk_free_gb,
                "disk_used_pct": disk_used_pct,
                "battery_pct": battery_pct,
                "battery_plugged": battery_plugged,
                "battery_secs_left": battery_secs_left,
                "cpu_history": list(self._cpu_hist),
                "ram_history": list(self._ram_hist),
                "gpu_history": list(self._gpu_hist),
                "net_history": list(self._net_hist),
            }

    def sample(self, *, include_gpu: bool = True, include_disk: bool = True) -> dict[str, Any]:
        cpu_pct = 0.0
        ram_pct = 0.0
        ram_used_gb = 0.0
        ram_total_gb = 0.0
        rx_kbps = 0.0
        tx_kbps = 0.0
        batt_pct = None
        batt_plugged = None
        batt_secs = None
        disk_free_gb = None
        disk_used_pct = None
        gpu_util_pct = None

        try:
            import psutil
            cpu_pct = float(psutil.cpu_percent(interval=None))
            vm = psutil.virtual_memory()
            ram_pct = float(vm.percent)
            ram_used_gb = float(vm.used) / (1024 ** 3)
            ram_total_gb = float(vm.total) / (1024 ** 3)

            now_m = time.monotonic()
            nio = psutil.net_io_counters()
            if nio is not None:
                with self._lock:
                    if self._last_net_ts > 0.0 and (now_m - self._last_net_ts) > 0.05:
                        dt = now_m - self._last_net_ts
                        rx_kbps = max(0.0, (int(nio.bytes_recv) - self._last_rx) / 1024.0 / dt)
                        tx_kbps = max(0.0, (int(nio.bytes_sent) - self._last_tx) / 1024.0 / dt)
                    self._last_net_ts = now_m
                    self._last_rx = int(nio.bytes_recv)
                    self._last_tx = int(nio.bytes_sent)

            batt = psutil.sensors_battery()
            if batt is not None:
                batt_pct = int(round(float(batt.percent)))
                batt_plugged = bool(batt.power_plugged)
                if getattr(batt, "secsleft", None) is not None and int(batt.secsleft) > 0:
                    batt_secs = int(batt.secsleft)
        except Exception:
            pass

        if include_disk:
            try:
                root = os.path.abspath(os.sep)
                du = shutil.disk_usage(root)
                disk_free_gb = round(float(du.free) / (1024 ** 3), 1)
                if du.total > 0:
                    disk_used_pct = round(100.0 * float(du.used) / float(du.total), 1)
            except Exception:
                pass

        if include_gpu:
            try:
                from noah.gpu_cache import _read_gpu_cached
                _gname, gload = _read_gpu_cached()
                if isinstance(gload, dict) and gload.get("util_pct") is not None:
                    gpu_util_pct = float(gload["util_pct"])
            except Exception:
                pass

        return self.push_values(
            cpu_pct=cpu_pct,
            ram_pct=ram_pct,
            gpu_util_pct=gpu_util_pct,
            net_rx_kbps=rx_kbps,
            net_tx_kbps=tx_kbps,
            ram_used_gb=ram_used_gb,
            ram_total_gb=ram_total_gb,
            disk_free_gb=disk_free_gb,
            disk_used_pct=disk_used_pct,
            battery_pct=batt_pct,
            battery_plugged=batt_plugged,
            battery_secs_left=batt_secs,
        )


_KEEP_AWAKE_SINGLETON: KeepAwakeController | None = None
_TELEMETRY_SINGLETON: TelemetrySampler | None = None
_TIMER_MGR_SINGLETON: TimerManager | None = None
_SINGLETON_LOCK = threading.Lock()


def get_keep_awake_controller() -> KeepAwakeController:
    global _KEEP_AWAKE_SINGLETON
    with _SINGLETON_LOCK:
        if _KEEP_AWAKE_SINGLETON is None:
            _KEEP_AWAKE_SINGLETON = KeepAwakeController()
        return _KEEP_AWAKE_SINGLETON


def get_telemetry_sampler() -> TelemetrySampler:
    global _TELEMETRY_SINGLETON
    with _SINGLETON_LOCK:
        if _TELEMETRY_SINGLETON is None:
            _TELEMETRY_SINGLETON = TelemetrySampler()
        return _TELEMETRY_SINGLETON


def get_timer_manager() -> TimerManager:
    global _TIMER_MGR_SINGLETON
    with _SINGLETON_LOCK:
        if _TIMER_MGR_SINGLETON is None:
            _TIMER_MGR_SINGLETON = TimerManager()
        return _TIMER_MGR_SINGLETON
