"""Метаданные активности рабочего стола без захвата содержимого.

Источник читает только имя foreground-процесса и оценку простоя. Он не
читает заголовки окон, URL, ввод с клавиатуры, буфер обмена или изображения.
Windows поддерживается через Win32; Linux/X11 — при наличии xdotool и
xprintidle. На неподдерживаемых сессиях сбор тихо отключается.
"""
from __future__ import annotations

import datetime as dt
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Callable

try:
    from .selfdev_protocol import normalise_app_exclusions, normalise_identifier
except ImportError:  # direct source execution by selfdev_worker.py
    from selfdev_protocol import normalise_app_exclusions, normalise_identifier

_IGNORED_APP_IDS = frozenset({
    "lockapp.exe",
    "logonui.exe",
    "winlogon.exe",
    "screensaver.scr",
})


def _time_bucket(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def _period_key(value: dt.datetime) -> tuple[str, str]:
    local = value.astimezone() if value.tzinfo is None else value.astimezone()
    return local.date().isoformat(), _time_bucket(local.hour)


@lru_cache(maxsize=1)
def _windows_api():
    import ctypes
    from ctypes import wintypes

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
    user32.GetLastInputInfo.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetTickCount.restype = wintypes.DWORD
    return ctypes, wintypes, _LASTINPUTINFO, user32, kernel32


def _read_windows_activity() -> tuple[str | None, float | None]:
    try:
        ctypes, wintypes, last_input_type, user32, kernel32 = _windows_api()
        idle_info = last_input_type()
        idle_info.cbSize = ctypes.sizeof(last_input_type)
        if not user32.GetLastInputInfo(ctypes.byref(idle_info)):
            return None, None
        tick_now = int(kernel32.GetTickCount())
        idle_seconds = ((tick_now - int(idle_info.dwTime)) & 0xFFFFFFFF) / 1000.0

        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None, idle_seconds
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None, idle_seconds

        process = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not process:
            return None, idle_seconds
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
                return None, idle_seconds
            app_id = buffer.value[:size.value].replace("\\", "/").rsplit("/", 1)[-1]
        finally:
            kernel32.CloseHandle(process)
        if app_id.casefold() in _IGNORED_APP_IDS:
            return None, idle_seconds
        return normalise_identifier(app_id, source="os_app"), idle_seconds
    except Exception:
        return None, None


@lru_cache(maxsize=1)
def _linux_tools() -> tuple[str | None, str | None]:
    return shutil.which("xdotool"), shutil.which("xprintidle")


def _read_linux_activity() -> tuple[str | None, float | None]:
    # Wayland does not expose foreground windows through this X11-only path.
    if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
        return None, None
    xdotool, xprintidle = _linux_tools()
    if not xdotool or not xprintidle:
        return None, None
    try:
        window_id = subprocess.check_output(
            [xdotool, "getactivewindow"],
            text=True,
            timeout=0.5,
            stderr=subprocess.DEVNULL,
        ).strip()
        pid_text = subprocess.check_output(
            [xdotool, "getwindowpid", window_id],
            text=True,
            timeout=0.5,
            stderr=subprocess.DEVNULL,
        ).strip()
        idle_ms = subprocess.check_output(
            [xprintidle],
            text=True,
            timeout=0.5,
            stderr=subprocess.DEVNULL,
        ).strip()
        pid = int(pid_text)
        app_id = Path(f"/proc/{pid}/comm").read_text(
            encoding="utf-8", errors="replace",
        ).strip()
        idle_seconds = max(0.0, float(idle_ms) / 1000.0)
        if not app_id:
            return None, idle_seconds
        return normalise_identifier(app_id, source="os_app"), idle_seconds
    except Exception:
        return None, None


def activity_source_supported() -> bool:
    if os.name == "nt":
        return True
    if sys.platform.startswith("linux"):
        return all(_linux_tools())
    return False


def read_foreground_activity() -> tuple[str | None, float | None]:
    """Return (process-name ID, seconds since last input), never window content."""
    if os.name == "nt":
        return _read_windows_activity()
    if sys.platform.startswith("linux"):
        return _read_linux_activity()
    return None, None


class DesktopActivityMonitor:
    """Периодически агрегирует foreground-приложение и активное время."""

    def __init__(
        self,
        record_segment: Callable[[str, int, bool, dt.datetime], None],
        *,
        idle_after_seconds: int = 120,
        poll_interval_s: float = 5.0,
        flush_interval_s: float = 30.0,
        observer: Callable[[], tuple[str | None, float | None]] | None = None,
        excluded_apps: object = (),
    ) -> None:
        self.record_segment = record_segment
        self.idle_after_seconds = max(30, min(3600, int(idle_after_seconds)))
        self.poll_interval_s = max(1.0, min(30.0, float(poll_interval_s)))
        self.flush_interval_s = max(self.poll_interval_s, min(300.0, float(flush_interval_s)))
        self.observer = observer or read_foreground_activity
        self.excluded_apps = frozenset(normalise_app_exclusions(excluded_apps))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_monotonic: float | None = None
        self._current_app: str | None = None
        self._segment_period: tuple[str, str] | None = None
        self._segment_wall: dt.datetime | None = None
        self._segment_seconds = 0.0
        self._session_pending = False

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        if not activity_source_supported():
            return False
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="noah-desktop-activity",
        )
        self._thread.start()
        return True

    def _run(self) -> None:
        try:
            while not self._stop_event.is_set():
                self.sample_once()
                if self._stop_event.wait(self.poll_interval_s):
                    break
        finally:
            self._flush()

    def sample_once(self) -> None:
        try:
            app_id, idle_seconds = self.observer()
        except Exception:
            app_id, idle_seconds = None, None
        self.step(app_id, idle_seconds)

    def step(
        self,
        app_id: str | None,
        idle_seconds: float | None,
        *,
        monotonic_now: float | None = None,
        wall_now: dt.datetime | None = None,
    ) -> None:
        """One deterministic sampling step; public for simulation and tests."""
        mono = time.monotonic() if monotonic_now is None else float(monotonic_now)
        wall = wall_now or dt.datetime.now().astimezone()
        period = _period_key(wall)
        try:
            normalised = normalise_identifier(app_id, source="os_app") if app_id else None
        except (TypeError, ValueError):
            normalised = None
        try:
            idle = float(idle_seconds) if idle_seconds is not None else math.inf
        except (TypeError, ValueError, OverflowError):
            idle = math.inf
        active_app = (
            normalised
            if normalised is not None and normalised not in self.excluded_apps
            and math.isfinite(idle)
            and 0 <= idle < self.idle_after_seconds
            else None
        )

        if self._last_monotonic is None:
            self._last_monotonic = mono
            if active_app is not None:
                self._begin_segment(active_app, wall, new_session=True)
            return

        elapsed = max(0.0, min(mono - self._last_monotonic, self.poll_interval_s * 2.0))
        self._last_monotonic = mono

        if self._current_app is None:
            if active_app is not None:
                self._begin_segment(active_app, wall, new_session=True)
            return

        if active_app == self._current_app:
            self._segment_seconds += elapsed
            if self._segment_period != period:
                self._flush()
                self._segment_period = period
                self._segment_wall = wall
            elif self._segment_seconds >= self.flush_interval_s:
                self._flush()
                self._segment_wall = wall
            return

        # Attribute the final polling interval to the last observed foreground app.
        self._segment_seconds += elapsed
        self._flush()
        self._current_app = None
        self._segment_period = None
        self._segment_wall = None
        if active_app is not None:
            self._begin_segment(active_app, wall, new_session=True)

    def _begin_segment(self, app_id: str, wall: dt.datetime, *, new_session: bool) -> None:
        self._current_app = app_id
        self._segment_period = _period_key(wall)
        self._segment_wall = wall
        self._segment_seconds = 0.0
        self._session_pending = bool(new_session)

    def _flush(self) -> None:
        app_id = self._current_app
        when = self._segment_wall
        session_pending = self._session_pending
        seconds = max(0, int(round(self._segment_seconds)))
        if app_id is not None and when is not None and (seconds > 0 or session_pending):
            try:
                self.record_segment(app_id, seconds, session_pending, when)
            except Exception:
                pass
        self._segment_seconds = 0.0
        self._session_pending = False

    def stop(self, timeout_s: float = 2.0) -> bool:
        """Stop sampling and report whether its thread fully terminated."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, float(timeout_s)))
            return not thread.is_alive()
        if thread is None:
            self._flush()
            return True
        return False
