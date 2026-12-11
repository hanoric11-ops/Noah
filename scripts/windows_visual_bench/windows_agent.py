#!/usr/bin/env python3
"""Temporary Windows-side agent for the Noah visual-QA bench.

The agent captures only a top-level Noah application window with PrintWindow;
it never falls back to desktop/full-screen capture. It accepts only the bridge's
semantic navigation, scroll, chat, fixed test-profile, and policy-checked action
commands. The Noah API token is read locally and never sent to the bench server.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.remote.visual_qa_policy import classify_action, validate_chat_command
from scripts.windows_visual_bench.test_profiles import (
    build_test_command,
    build_test_environment,
    get_test_profile,
)


class _NoRedirect(HTTPRedirectHandler):
    """Do not forward either bridge or Noah credentials to a redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        return None


_HTTP = build_opener(_NoRedirect)
# Never let a workstation's HTTP_PROXY route the master token off-device.
_LOCAL_HTTP = build_opener(ProxyHandler({}), _NoRedirect())


class BridgeRequestError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class BridgeClosedError(RuntimeError):
    """The owner closed or the one-hour bridge session expired."""


def _normalize_bench_url(raw: str) -> str:
    parsed = urlsplit(str(raw or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Укажите корневой URL стенда с http:// или https://.")
    try:
        _ = parsed.port
    except ValueError:
        raise ValueError("В URL стенда указан некорректный порт.") from None
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("URL стенда не должен содержать логин, пароль, query или fragment.")
    if parsed.path not in {"", "/"}:
        raise ValueError("Передайте только корневой URL стенда, без дополнительного пути.")
    host = parsed.hostname.lower().rstrip(".")
    if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Для удалённого стенда требуется HTTPS; HTTP разрешён только на loopback.")
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")


def _normalize_local_noah_url(raw: str) -> str:
    parsed = urlsplit(str(raw or "").strip())
    if parsed.scheme != "http" or not parsed.hostname:
        raise ValueError("Локальный Noah API должен использовать http://localhost.")
    try:
        _ = parsed.port
    except ValueError:
        raise ValueError("В URL локального API указан некорректный порт.") from None
    if parsed.hostname.lower() not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Токен Noah разрешено отправлять только локальному loopback API.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("URL локального API не должен содержать учётные данные, query или fragment.")
    if parsed.path not in {"", "/"}:
        raise ValueError("Укажите корневой URL локального Noah API.")
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", "")).rstrip("/")


def _read_json_response(response) -> dict[str, Any]:
    raw = response.read(2 * 1024 * 1024)
    try:
        value = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Сервер вернул некорректный JSON.") from None
    if not isinstance(value, dict):
        raise RuntimeError("Сервер вернул ответ неожиданного формата.")
    return value


def _http_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None,
               headers: dict[str, str] | None = None, timeout: float = 10.0,
               opener=_HTTP) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") if payload is not None else None
    req_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    request = Request(url, data=body, headers=req_headers, method=method)
    try:
        with opener.open(request, timeout=timeout) as response:
            return _read_json_response(response)
    except HTTPError as exc:
        try:
            payload_error = _read_json_response(exc)
            message = str(payload_error.get("error") or payload_error.get("message") or f"HTTP {exc.code}")
        except Exception:
            message = f"HTTP {exc.code}"
        raise BridgeRequestError(int(exc.code), message[:800]) from None
    except URLError as exc:
        reason = getattr(exc, "reason", "сеть недоступна")
        raise RuntimeError(f"Не удалось подключиться к {urlsplit(url).hostname}: {reason}") from None
    except TimeoutError:
        raise RuntimeError("Истекло время ожидания ответа сервера.") from None


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    left: int
    top: int
    width: int
    height: int
    minimized: bool


def _matches_noah_window_title(title: str, title_contains: str = "Noah") -> bool:
    folded = str(title or "").strip().casefold()
    if not ("noah" in folded or "ной" in folded):
        return False
    if any(marker in folded for marker in ("visual bench", "windows-style", "live qa")):
        return False

    needle = str(title_contains or "Noah").strip().casefold()
    if not needle or needle in folded:
        return True
    # The app localizes its Russian window title to "Ной …", while the agent's
    # default filter is the English brand "Noah". Treat those as equivalent.
    return needle == "noah" and "ной" in folded


def _matches_noah_window_target(
    title: str, class_name: str, title_contains: str = "Noah",
) -> bool:
    # Only capture Noah's native Qt top-level window. A matching title alone is
    # not enough: console and browser windows can contain "Noah" in the title.
    if not str(class_name or "").strip().casefold().startswith("qt"):
        return False
    return _matches_noah_window_title(title, title_contains)


def find_noah_window(title_contains: str = "Noah") -> WindowInfo | None:
    """Find a visible Noah main window; never chooses the browser bench itself."""
    if os.name != "nt":
        raise RuntimeError("Захват окна доступен только в Windows.")

    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL

    found: list[WindowInfo] = []

    @enum_proc_type
    def visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title_buf = ctypes.create_unicode_buffer(512)
        if user32.GetWindowTextW(hwnd, title_buf, len(title_buf)) <= 0:
            return True
        title = title_buf.value.strip()
        class_buf = ctypes.create_unicode_buffer(256)
        if user32.GetClassNameW(hwnd, class_buf, len(class_buf)) <= 0:
            return True
        class_name = class_buf.value.strip()
        if not _matches_noah_window_target(title, class_name, title_contains):
            return True
        rect = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width < 160 or height < 120 or width > 8192 or height > 8192:
            return True
        found.append(WindowInfo(
            hwnd=int(hwnd), title=title, class_name=class_name,
            left=int(rect.left), top=int(rect.top), width=width, height=height,
            minimized=bool(user32.IsIconic(hwnd)),
        ))
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        return None
    # Prefer an unminimized window, then the largest Noah top-level window.
    found.sort(key=lambda item: (not item.minimized, item.width * item.height), reverse=True)
    return found[0]


def capture_noah_window(window: WindowInfo) -> bytes:
    """Return PNG pixels from this HWND only; do not fall back to screen capture."""
    if os.name != "nt":
        raise RuntimeError("Захват окна доступен только в Windows.")
    if window.minimized:
        raise RuntimeError("Окно Noah свёрнуто; разверните его, чтобы получить кадр.")

    from ctypes import wintypes
    try:
        from PIL import Image
    except Exception as exc:  # Pillow is already part of Noah's runtime requirements.
        raise RuntimeError("Для передачи кадров установите Pillow из requirements.txt.") from exc

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class RGBQUAD(ctypes.Structure):
        _fields_ = [("rgbBlue", wintypes.BYTE), ("rgbGreen", wintypes.BYTE),
                    ("rgbRed", wintypes.BYTE), ("rgbReserved", wintypes.BYTE)]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    HANDLE = ctypes.c_void_p
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = HANDLE
    user32.ReleaseDC.argtypes = [wintypes.HWND, HANDLE]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.PrintWindow.argtypes = [wintypes.HWND, HANDLE, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    gdi32.CreateCompatibleDC.argtypes = [HANDLE]
    gdi32.CreateCompatibleDC.restype = HANDLE
    gdi32.CreateCompatibleBitmap.argtypes = [HANDLE, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = HANDLE
    gdi32.SelectObject.argtypes = [HANDLE, HANDLE]
    gdi32.SelectObject.restype = HANDLE
    gdi32.DeleteObject.argtypes = [HANDLE]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [HANDLE]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [HANDLE, HANDLE, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int

    width, height = int(window.width), int(window.height)
    screen_dc = user32.GetDC(None)
    if not screen_dc:
        raise RuntimeError("Windows не выдал контекст захвата окна.")
    memory_dc = None
    bitmap = None
    old_object = None
    try:
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        if not memory_dc or not bitmap:
            raise RuntimeError("Не удалось выделить буфер для кадра Noah.")
        old_object = gdi32.SelectObject(memory_dc, bitmap)
        if not old_object:
            raise RuntimeError("Не удалось выбрать буфер кадра Noah.")
        hwnd = wintypes.HWND(window.hwnd)
        rendered = bool(user32.PrintWindow(hwnd, memory_dc, 0x00000002))  # PW_RENDERFULLCONTENT
        if not rendered:
            rendered = bool(user32.PrintWindow(hwnd, memory_dc, 0))
        if not rendered:
            raise RuntimeError("Windows не смогла отрисовать окно Noah через PrintWindow.")

        gdi32.SelectObject(memory_dc, old_object)
        old_object = None
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # top-down DIB
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0  # BI_RGB
        info.bmiHeader.biSizeImage = width * height * 4
        pixels = ctypes.create_string_buffer(width * height * 4)
        rows = gdi32.GetDIBits(screen_dc, bitmap, 0, height, pixels, ctypes.byref(info), 0)
        if rows != height:
            raise RuntimeError("Не удалось прочитать пиксели окна Noah.")

        image = Image.frombytes("RGB", (width, height), pixels.raw, "raw", "BGRX", 0, 1)
        output = bytearray()
        image.thumbnail((2200, 1800), Image.Resampling.LANCZOS)
        for bound in ((2200, 1800), (1800, 1400), (1400, 1100), (1100, 900)):
            image.thumbnail(bound, Image.Resampling.LANCZOS)
            output.clear()
            from io import BytesIO
            buff = BytesIO()
            image.save(buff, format="PNG", optimize=True, compress_level=6)
            output.extend(buff.getvalue())
            if len(output) <= 5 * 1024 * 1024:
                return bytes(output)
        raise RuntimeError("Кадр окна Noah превышает лимит 5 МиБ после сжатия.")
    finally:
        if old_object and memory_dc:
            try:
                gdi32.SelectObject(memory_dc, old_object)
            except Exception:
                pass
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(None, screen_dc)


def _window_wheel(window: WindowInfo, delta: int) -> None:
    """Post a wheel event to the Noah HWND; never generates arbitrary clicks."""
    if os.name != "nt":
        raise RuntimeError("Прокрутка окна доступна только в Windows.")
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    x = window.left + window.width // 2
    y = window.top + window.height // 2
    packed_xy = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
    packed_delta = (int(delta) & 0xFFFF) << 16
    if not user32.PostMessageW(wintypes.HWND(window.hwnd), 0x020A, packed_delta, packed_xy):
        raise RuntimeError("Windows не приняла событие прокрутки окна Noah.")


def _confirm_on_this_pc(name: str, args: dict[str, Any]) -> bool:
    """Show a local, default-No Windows confirmation for one action."""
    if os.name != "nt":
        return False
    from ctypes import wintypes
    preview = json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(preview) > 1000:
        preview = preview[:997] + "..."
    message = (
        "Временный Visual QA мост запрашивает действие в Noah.\n\n"
        f"Действие: {name}\nПараметры: {preview}\n\n"
        "Разрешить выполнить это действие ОДИН РАЗ на этом ПК?"
    )
    title = "Noah — подтверждение удалённого действия"
    MB_YESNO = 0x00000004
    MB_ICONWARNING = 0x00000030
    MB_DEFBUTTON2 = 0x00000100
    MB_SETFOREGROUND = 0x00010000
    MB_TOPMOST = 0x00040000
    IDYES = 6
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
        user32.MessageBoxW.restype = ctypes.c_int
        return int(user32.MessageBoxW(None, message, title,
                                      MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 |
                                      MB_SETFOREGROUND | MB_TOPMOST)) == IDYES
    except Exception:
        # A missing/failed native confirmation UI is a hard denial.
        return False


class LocalNoahAPI:
    def __init__(self, base_url: str, token_file: str = ""):
        self.base_url = _normalize_local_noah_url(base_url)
        self._token_file = Path(token_file).expanduser() if token_file else None
        self._token: str | None = None

    def _load_token(self) -> str:
        if self._token:
            return self._token
        path = self._token_file
        if path is None:
            from noah.paths import app_data_dir
            path = Path(app_data_dir()) / "noah.token"
        try:
            token = path.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if not (16 <= len(token) <= 512):
            raise RuntimeError(
                "Не найден локальный data/noah.token. Запустите Noah API на этом ПК "
                "или укажите --token-file; сам токен в live-мост не передаётся."
            )
        self._token = token
        return token

    def post(self, path: str, payload: dict[str, Any], *, timeout: float = 45.0) -> dict[str, Any]:
        if path not in {"/api/chat", "/api/action"}:
            raise ValueError("Локальному Noah разрешены только chat и action API.")
        token = self._load_token()
        return _http_json(
            self.base_url + path,
            method="POST",
            payload=payload,
            headers={"X-Noah-Token": token},
            timeout=timeout,
            opener=_LOCAL_HTTP,
        )


class NoahBusNavigator:
    """Send a finite page-name command through Noah's authenticated local bus."""
    def __init__(self, bus_url: str = "ws://127.0.0.1:8765"):
        self.bus_url = bus_url
        self._client = None
        self._lock = threading.Condition()
        self._results: dict[str, dict[str, Any]] = {}

    def _on_message(self, message: dict[str, Any]) -> None:
        if str(message.get("type") or "") != "visual_qa.navigate_result":
            return
        request_id = str(message.get("id") or "")
        if not request_id:
            return
        with self._lock:
            self._results[request_id] = dict(message)
            self._lock.notify_all()

    def _ensure_connected(self) -> None:
        if self._client is None:
            from noah.bus import BusClient
            self._client = BusClient(self.bus_url, origin="visual_qa", on_message=self._on_message)
            self._client.start()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._client.connected:
                return
            time.sleep(0.1)
        raise RuntimeError("Шина Noah на localhost:8765 недоступна или не запущена.")

    def navigate(self, page: str) -> str:
        self._ensure_connected()
        request_id = uuid.uuid4().hex[:20]
        with self._lock:
            self._results.pop(request_id, None)
        sent = self._client.send({"type": "visual_qa.navigate", "id": request_id, "page": page})
        if not sent:
            raise RuntimeError("Команда навигации не отправлена в локальную шину Noah.")
        deadline = time.monotonic() + 5.0
        with self._lock:
            while request_id not in self._results:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("Команда передана, но подтверждение от панели Noah не получено.")
                self._lock.wait(timeout=remaining)
            result = self._results.pop(request_id)
        if not result.get("ok"):
            raise RuntimeError(str(result.get("error") or "Панель Noah отклонила раздел."))
        return f"Открыт раздел Noah: {page}."

    def close(self) -> None:
        if self._client is not None:
            self._client.stop()
            self._client = None


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_TEST_LOG_TAIL_BYTES = 96 * 1024
_TEST_RESULT_TAIL_CHARS = 5600


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    """Best-effort termination for a fixed test profile and its children."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _redact_test_output(text: str) -> str:
    clean = _ANSI_ESCAPE_RE.sub("", str(text or ""))
    replacements = ((str(ROOT), "<repo>"), (str(Path.home()), "<user-home>"))
    for original, replacement in replacements:
        if original:
            clean = clean.replace(original, replacement)
    return clean


def run_fixed_test_profile(
    profile: str,
    *,
    closing_event: threading.Event,
    process_callback=None,
) -> tuple[str, str, str]:
    """Run one hard-coded test profile with isolated data and no shell."""
    spec = get_test_profile(profile)
    if spec is None:
        return "denied", "Неизвестный профиль тестирования.", ""
    if not ((ROOT / ".git").exists() and (ROOT / "tests").is_dir()):
        return "error", "Корень checkout Noah не прошёл проверку.", ""

    artifact_dir = ROOT / "ci_artifacts" / f"windows_visual_qa_{uuid.uuid4().hex[:12]}" if spec.full_check else None
    start = time.monotonic()
    proc = None
    timed_out = False
    cancelled = False
    return_code = -1
    try:
        with tempfile.TemporaryDirectory(prefix="noah-visual-qa-test-") as temp_name:
            run_root = Path(temp_name)
            if artifact_dir is None:
                artifact_dir = run_root / "artifacts"
            command = build_test_command(profile, sys.executable)
            env = build_test_environment(
                profile,
                base_env=os.environ,
                repo_root=ROOT,
                run_root=run_root,
                artifacts_dir=artifact_dir,
            )
            if command is None or env is None:
                return "denied", "Профиль не прошёл локальную проверку allowlist.", ""

            with tempfile.TemporaryFile(mode="w+b") as log_file:
                try:
                    creationflags = (
                        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                        if os.name == "nt" else 0
                    )
                    proc = subprocess.Popen(
                        command,
                        cwd=str(ROOT),
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        shell=False,
                        creationflags=creationflags,
                    )
                except (OSError, ValueError) as exc:
                    return "error", f"Не удалось запустить профиль: {type(exc).__name__}: {exc}", ""
                if process_callback is not None:
                    process_callback(proc)

                deadline = start + spec.timeout_seconds
                while True:
                    if closing_event.is_set():
                        cancelled = True
                        _terminate_process_tree(proc)
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        _terminate_process_tree(proc)
                        break
                    try:
                        return_code = proc.wait(timeout=min(0.5, remaining))
                        break
                    except subprocess.TimeoutExpired:
                        continue

                if proc.poll() is None:
                    try:
                        return_code = proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        _terminate_process_tree(proc)
                        return_code = proc.poll() if proc.poll() is not None else -1
                log_file.flush()
                log_file.seek(0, os.SEEK_END)
                end = log_file.tell()
                log_file.seek(max(0, end - _TEST_LOG_TAIL_BYTES))
                log_tail = _redact_test_output(log_file.read().decode("utf-8", errors="replace"))

            elapsed = int(time.monotonic() - start)
            report_excerpt = ""
            if spec.full_check and artifact_dir is not None:
                report_file = artifact_dir / "verify_report.md"
                try:
                    report_excerpt = _redact_test_output(report_file.read_text(encoding="utf-8", errors="replace"))
                    report_excerpt = report_excerpt[:1800]
                except OSError:
                    report_excerpt = "Аппаратный отчёт не создан; подробности — в логе прогона."
            output_parts = []
            if report_excerpt:
                output_parts.append("Отчёт verify_report.md (фрагмент):\n" + report_excerpt)
            if log_tail:
                output_parts.append("Хвост вывода:\n" + log_tail[-_TEST_RESULT_TAIL_CHARS:])
            output = "\n\n".join(output_parts)[-_TEST_RESULT_TAIL_CHARS - 2200:]
            if cancelled:
                return "denied", "Прогон остановлен при закрытии временной сессии.", output
            if timed_out:
                return "error", f"Профиль превысил лимит {spec.timeout_seconds} с; процесс остановлен. Время: {elapsed} с.", output
            if return_code == 0:
                message = f"Профиль «{spec.label}» завершён успешно за {elapsed} с."
                if spec.full_check and artifact_dir is not None:
                    message += f" Отчёты сохранены в {artifact_dir.relative_to(ROOT)}."
                return "ok", message, output
            return "error", f"Профиль «{spec.label}» завершился с кодом {return_code} за {elapsed} с.", output
    finally:
        if proc is not None and proc.poll() is None:
            _terminate_process_tree(proc)
        if process_callback is not None:
            process_callback(None)


def _confirm_test_run(profile: str) -> bool:
    """Show a local default-No confirmation for each fixed test profile."""
    if os.name != "nt":
        return False
    spec = get_test_profile(profile)
    if spec is None:
        return False
    from ctypes import wintypes
    message = (
        "Временный Visual QA-мост запрашивает запуск фиксированной проверки.\n\n"
        f"Профиль: {spec.label}\n{spec.description}\n\n"
        "Будет запущен код из текущего checkout Noah от имени этой учётной записи. "
        "Произвольные команды и аргументы не принимаются; для Noah создаётся временная папка данных, "
        "а переменные с секретами не передаются. Полный профиль может загрузить CPU/GPU и открыть UI.\n\n"
        "Разрешить этот прогон один раз?"
    )
    MB_YESNO = 0x00000004
    MB_ICONWARNING = 0x00000030
    MB_DEFBUTTON2 = 0x00000100
    MB_SETFOREGROUND = 0x00010000
    MB_TOPMOST = 0x00040000
    IDYES = 6
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
        user32.MessageBoxW.restype = ctypes.c_int
        flags = MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_SETFOREGROUND | MB_TOPMOST
        return int(user32.MessageBoxW(None, message, "Noah — подтверждение тестового прогона", flags)) == IDYES
    except Exception:
        return False


class WindowsVisualQAAgent:
    def __init__(self, bench_url: str, code: str, *, noah_url: str,
                 token_file: str = "", window_title: str = "Noah",
                 frame_interval: float = 1.4):
        self.base_url = _normalize_bench_url(bench_url)
        self.code = str(code or "").strip().upper()
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        if len(self.code) != 12 or any(char not in alphabet for char in self.code):
            raise ValueError("Код сопряжения должен содержать 12 символов из консоли стенда.")
        self.noah_api = LocalNoahAPI(noah_url, token_file)
        self.window_title = str(window_title or "Noah").strip()
        self.frame_interval = max(0.8, min(float(frame_interval), 10.0))
        self.bridge_token = ""
        self.navigator: NoahBusNavigator | None = None
        self._last_window_notice = 0.0
        self._closing = threading.Event()
        self._test_lock = threading.Lock()
        self._test_process: subprocess.Popen | None = None
        self._test_thread: threading.Thread | None = None

    def _bridge_headers(self) -> dict[str, str]:
        return {"X-Bridge-Token": self.bridge_token} if self.bridge_token else {}

    def _set_test_process(self, proc: subprocess.Popen | None) -> None:
        with self._test_lock:
            self._test_process = proc

    def pair(self) -> None:
        reply = _http_json(
            self.base_url + "/api/bridge/pair",
            method="POST",
            payload={"role": "agent", "code": self.code},
            timeout=12.0,
        )
        token = str(reply.get("token") or "")
        if not reply.get("ok") or len(token) < 32:
            raise RuntimeError(str(reply.get("error") or "Сопряжение Windows-агента отклонено."))
        self.bridge_token = token
        # Drop the short pairing code from the object once it has been consumed.
        self.code = ""

    def _push_frame(self, window: WindowInfo, png: bytes) -> None:
        try:
            frame_width, frame_height = struct.unpack(">II", png[16:24])
        except (struct.error, IndexError):
            raise RuntimeError("Сформирован некорректный PNG-кадр Noah.") from None
        metadata = {
            "capturedAt": round(time.time(), 3),
            "windowFound": True,
            "minimized": False,
            "width": frame_width,
            "height": frame_height,
            "activePage": "",
        }
        request = Request(
            self.base_url + "/api/bridge/frame",
            data=png,
            headers={
                **self._bridge_headers(),
                "Content-Type": "image/png",
                "X-Bridge-Metadata": json.dumps(metadata, separators=(",", ":")),
            },
            method="POST",
        )
        try:
            with _HTTP.open(request, timeout=12.0) as response:
                _read_json_response(response)
        except HTTPError as exc:
            try:
                msg = _read_json_response(exc).get("error") or f"HTTP {exc.code}"
            except Exception:
                msg = f"HTTP {exc.code}"
            raise BridgeRequestError(int(exc.code), str(msg)) from None
        except URLError as exc:
            raise RuntimeError(f"Не удалось передать кадр в visual bench: {getattr(exc, 'reason', exc)}") from None

    def _next_command(self) -> dict[str, Any] | None:
        try:
            reply = _http_json(
                self.base_url + "/api/bridge/next?wait=1.2",
                headers=self._bridge_headers(),
                timeout=5.0,
            )
        except BridgeRequestError as exc:
            if exc.status in {401, 404, 410}:
                raise BridgeClosedError(f"Live-мост завершён: {exc}") from None
            raise
        command = reply.get("command")
        return command if isinstance(command, dict) else None

    def _ensure_agent_session(self) -> None:
        reply = _http_json(
            self.base_url + "/api/bridge/agent/heartbeat",
            headers=self._bridge_headers(),
            timeout=8.0,
        )
        if not reply.get("ok"):
            raise BridgeClosedError("Live-мост отозвал Windows-агента.")

    def _complete(self, command_id: str, status: str, message: str, output: str = "") -> None:
        try:
            _http_json(
                self.base_url + "/api/bridge/result",
                method="POST",
                payload={"id": command_id, "result": {
                    "status": status, "message": str(message)[:8000], "output": str(output)[:8000],
                }},
                headers=self._bridge_headers(),
                timeout=12.0,
            )
        except Exception as exc:
            print(f"[agent] Не удалось вернуть результат команды: {exc}", flush=True)

    def _execute(self, command: dict[str, Any]) -> tuple[str, str, str]:
        self._ensure_agent_session()
        kind = str(command.get("type") or "").strip().lower()
        if kind == "test.run":
            profile = command.get("profile")
            if get_test_profile(profile) is None or command.get("approvalRequired") is not True:
                return "denied", "Профиль или обязательное подтверждение теста недействительны.", ""
            if not _confirm_test_run(profile):
                return "denied", "Тестовый прогон отклонён на Windows-ПК или окно подтверждения недоступно.", ""
            self._ensure_agent_session()
            return run_fixed_test_profile(
                profile,
                closing_event=self._closing,
                process_callback=self._set_test_process,
            )
        if kind == "navigate":
            page = str(command.get("page") or "").strip().lower()
            if self.navigator is None:
                self.navigator = NoahBusNavigator()
            return "ok", self.navigator.navigate(page), ""
        if kind == "scroll":
            delta = command.get("delta")
            if isinstance(delta, bool) or not isinstance(delta, int) or not delta or abs(delta) > 1600:
                return "denied", "Параметры прокрутки отклонены агентом.", ""
            window = find_noah_window(self.window_title)
            if window is None:
                return "error", "Видимое окно Noah не найдено.", ""
            _window_wheel(window, delta)
            return "ok", f"Прокрутка окна Noah отправлена ({delta}).", ""
        if kind == "chat.send":
            text = str(command.get("text") or "")
            ok, reason = validate_chat_command(text, max_chars=2000)
            if not ok:
                return "denied", reason, ""
            response = self.noah_api.post("/api/chat", {
                "text": text,
                "rid": f"visual-qa-{uuid.uuid4().hex[:12]}",
                "channel": "visual_qa",
            }, timeout=40.0)
            answer = str(response.get("answer") or response.get("error") or "")
            return ("ok" if response.get("ok", False) else "error"), "Ответ Noah получен.", answer
        if kind == "action.run":
            name = str(command.get("name") or "").strip()
            args = command.get("args")
            if not name or not isinstance(args, dict):
                return "denied", "Имя действия и JSON-объект args обязательны.", ""
            try:
                from noah.config import load as load_config
                config = load_config() or {}
            except Exception:
                config = {}
            decision = classify_action(name, args, config)
            if decision["decision"] == "deny":
                return "denied", str(decision["reason"]), ""
            requires_confirmation = bool(command.get("approvalRequired")) or decision["decision"] == "confirm"
            if requires_confirmation:
                if not _confirm_on_this_pc(name, args):
                    return "denied", "Пользователь отклонил подтверждение на этом ПК или окно подтверждения недоступно.", ""
                # Revocation may happen while the Windows confirmation dialog is
                # open. Recheck before touching Noah so closing the bridge wins.
                self._ensure_agent_session()
            response = self.noah_api.post(
                "/api/action",
                {"name": name, "args": args, "confirmed": True},
                timeout=10 * 60,
            )
            if not response.get("ok", False):
                return "error", str(response.get("error") or "Локальный Noah API отклонил действие."), ""
            output = str(response.get("result") or "")
            return "ok", f"Действие «{name}» передано локальному Noah.", output
        return "denied", "Этот тип команды не разрешён агентом.", ""

    def _execute_and_complete(self, command_id: str, command: dict[str, Any]) -> None:
        try:
            status, message, output = self._execute(command)
        except BridgeClosedError as exc:
            self._closing.set()
            status, message, output = "denied", str(exc), ""
        except BridgeRequestError as exc:
            if exc.status in {401, 404, 410}:
                self._closing.set()
                status, message, output = "denied", f"Live-мост завершён: {exc}", ""
            else:
                status, message, output = "error", f"Запрос к live-мосту отклонён: {exc}", ""
        except Exception as exc:
            status, message, output = "error", f"Команда не выполнена: {type(exc).__name__}: {exc}", ""
        self._complete(command_id, status, message, output)
        if str(command.get("type") or "").strip().lower() == "test.run":
            with self._test_lock:
                if self._test_thread is threading.current_thread():
                    self._test_thread = None

    def run(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Windows-агент запускается только в Windows.")
        self.pair()
        print("[agent] Windows-агент сопряжён. Токен стенда хранится только в памяти; Ctrl+C завершает сессию.", flush=True)
        last_frame = 0.0
        last_target: tuple[int, str] | None = None
        while not self._closing.is_set():
            now = time.monotonic()
            if now - last_frame >= self.frame_interval:
                last_frame = now
                try:
                    window = find_noah_window(self.window_title)
                    if window is not None and not window.minimized:
                        target = (window.hwnd, window.title)
                        if target != last_target:
                            print(
                                f"[agent] Захватываю только Qt-окно Noah: {window.title!r} "
                                f"[{window.class_name}], {window.width}×{window.height}.",
                                flush=True,
                            )
                            last_target = target
                        png = capture_noah_window(window)
                        self._push_frame(window, png)
                    else:
                        if last_target is not None:
                            print("[agent] Окно Noah скрыто или свёрнуто; новые кадры не отправляются.", flush=True)
                            last_target = None
                        if now - self._last_window_notice >= 15:
                            self._last_window_notice = now
                            print("[agent] Видимое Qt-окно Noah не найдено; консоль и полный экран не снимаются.", flush=True)
                except BridgeRequestError as exc:
                    if exc.status in {401, 404, 410}:
                        self._closing.set()
                        raise BridgeClosedError(f"Live-мост завершён: {exc}") from None
                    if now - self._last_window_notice >= 15:
                        self._last_window_notice = now
                        print(f"[agent] Кадр пока не передан: {exc}", flush=True)
                except Exception as exc:
                    if now - self._last_window_notice >= 15:
                        self._last_window_notice = now
                        print(f"[agent] Кадр пока не передан: {exc}", flush=True)

            try:
                command = self._next_command()
            except BridgeClosedError:
                self._closing.set()
                raise
            except BridgeRequestError as exc:
                if exc.status in {401, 404, 410}:
                    self._closing.set()
                    raise BridgeClosedError(f"Live-мост завершён: {exc}") from None
                if now - self._last_window_notice >= 15:
                    self._last_window_notice = now
                    print(f"[agent] Временная ошибка связи со стендом: {exc}", flush=True)
                time.sleep(1.0)
                continue
            except Exception as exc:
                if now - self._last_window_notice >= 15:
                    self._last_window_notice = now
                    print(f"[agent] Временная ошибка связи со стендом: {exc}", flush=True)
                time.sleep(1.0)
                continue
            if not command:
                continue
            command_id = str(command.get("id") or "")[:32]
            if str(command.get("type") or "").strip().lower() == "test.run":
                with self._test_lock:
                    if self._test_thread is not None and self._test_thread.is_alive():
                        self._complete(command_id, "denied", "Тестовый профиль уже выполняется.")
                        continue
                    worker = threading.Thread(
                        target=self._execute_and_complete,
                        args=(command_id, command),
                        name="noah-visual-qa-test",
                        daemon=True,
                    )
                    self._test_thread = worker
                    worker.start()
                continue
            self._execute_and_complete(command_id, command)

    def close(self) -> None:
        self._closing.set()
        with self._test_lock:
            proc = self._test_process
        if proc is not None:
            _terminate_process_tree(proc)
        if self._test_thread is not None and self._test_thread is not threading.current_thread():
            self._test_thread.join(timeout=5.0)
        if self.navigator is not None:
            self.navigator.close()
        self.bridge_token = ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench-url", required=True, help="Корневой HTTPS URL визуального стенда.")
    parser.add_argument("--code", required=True, help="Одноразовый код из консоли Visual Bench.")
    parser.add_argument("--noah-url", default="http://127.0.0.1:8800", help="Локальный Noah Remote API; loopback only.")
    parser.add_argument("--token-file", default="", help="Локальный файл data/noah.token (не передаётся в стенд).")
    parser.add_argument("--window-title", default="Noah", help="Подстрока заголовка окна Noah для захвата.")
    parser.add_argument("--frame-interval", type=float, default=1.4, help="Интервал кадров в секундах (0.8–10).")
    args = parser.parse_args()
    agent = WindowsVisualQAAgent(
        args.bench_url, args.code, noah_url=args.noah_url,
        token_file=args.token_file, window_title=args.window_title,
        frame_interval=args.frame_interval,
    )
    try:
        agent.run()
    except KeyboardInterrupt:
        print("\n[agent] Останавливаю Windows-агент.", flush=True)
    except Exception as exc:
        print(f"[agent] {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        agent.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
