"""Window Perching & Fullscreen Detector (clean-room, zero external deps).

Позволяет оверлей-аватару Ной:
  • находить видимые окна рабочего стола на Windows (Win32 + DWM cloaked check)
    или Linux (wmctrl/xdotool fallback);
  • безопасно подбирать точку «присаживания» (perch) на верхнюю кромку окна,
    не закрывая системные кнопки закрытия справа и саму панель Ноя;
  • определять полноэкранное приложение (игра, фильм, презентация), чтобы
    не мешать ни прыжками аватара, ни фоновыми импульсами Companion Life.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Iterable, Sequence

# Системные/невидимые классы окон Windows, на которые не нужно садиться
_IGNORED_WINDOW_CLASSES = frozenset({
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "Windows.UI.Core.CoreWindow",
    "ApplicationFrameWindow",
    "EdgeUiInputTopWndClass",
    "ForegroundStaging",
    "TopLevelWindowForOverflowXamlIsland",
    "TaskListThumbnailWnd",
})

_IGNORED_TITLE_FRAGMENTS = (
    "noah island",
    "островок ноя",
    "program manager",
    "windows input experience",
    "microsoft text input application",
)


@dataclass(frozen=True)
class DesktopWindow:
    hwnd: int
    title: str
    left: int
    top: int
    right: int
    bottom: int
    is_foreground: bool = False
    class_name: str = ""

    @property
    def width(self) -> int:
        return max(0, int(self.right) - int(self.left))

    @property
    def height(self) -> int:
        return max(0, int(self.bottom) - int(self.top))

    @property
    def area(self) -> int:
        return self.width * self.height


@dataclass(frozen=True)
class ScreenBounds:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(1, int(self.right) - int(self.left))

    @property
    def height(self) -> int:
        return max(1, int(self.bottom) - int(self.top))


def _is_ignored_window(
    title: str,
    class_name: str = "",
    exclude_titles: Sequence[str] = (),
) -> bool:
    t_low = (title or "").strip().lower()
    if not t_low:
        return True
    if class_name in _IGNORED_WINDOW_CLASSES:
        return True
    for frag in _IGNORED_TITLE_FRAGMENTS:
        if frag in t_low:
            return True
    for ex in exclude_titles or ():
        ex_low = str(ex or "").strip().lower()
        if ex_low and ex_low in t_low:
            return True
    return False


def _enumerate_windows_win32(
    exclude_pids: set[int],
    exclude_titles: Sequence[str],
    min_width: int,
    min_height: int,
) -> list[DesktopWindow]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    try:
        dwmapi = ctypes.windll.dwmapi
    except Exception:
        dwmapi = None

    fg_hwnd = int(user32.GetForegroundWindow() or 0)
    results: list[DesktopWindow] = []

    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        try:
            ihwnd = int(hwnd)
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True

            if dwmapi is not None:
                cloaked = ctypes.c_int(0)
                # DWMWA_CLOAKED = 14
                hr = dwmapi.DwmGetWindowAttribute(
                    hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
                )
                if hr == 0 and cloaked.value != 0:
                    return True

            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) in exclude_pids:
                return True

            tlen = int(user32.GetWindowTextLengthW(hwnd) or 0)
            if tlen <= 0:
                return True
            tbuf = ctypes.create_unicode_buffer(min(256, tlen + 1))
            user32.GetWindowTextW(hwnd, tbuf, len(tbuf))
            title = str(tbuf.value or "").strip()

            cbuf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, cbuf, len(cbuf))
            cls_name = str(cbuf.value or "").strip()

            if _is_ignored_window(title, cls_name, exclude_titles):
                return True

            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = int(rect.right) - int(rect.left)
            h = int(rect.bottom) - int(rect.top)
            if w < min_width or h < min_height:
                return True

            results.append(
                DesktopWindow(
                    hwnd=ihwnd,
                    title=title,
                    left=int(rect.left),
                    top=int(rect.top),
                    right=int(rect.right),
                    bottom=int(rect.bottom),
                    is_foreground=(ihwnd == fg_hwnd),
                    class_name=cls_name,
                )
            )
        except Exception:
            pass
        return True

    cb = enum_proc_type(_callback)
    user32.EnumWindows(cb, 0)
    return results


def _enumerate_windows_linux(
    exclude_pids: set[int],
    exclude_titles: Sequence[str],
    min_width: int,
    min_height: int,
) -> list[DesktopWindow]:
    wmctrl = shutil.which("wmctrl")
    if not wmctrl:
        return []
    active_id = 0
    xdotool = shutil.which("xdotool")
    if xdotool:
        try:
            out_act = subprocess.check_output(
                [xdotool, "getactivewindow"],
                text=True,
                timeout=0.35,
                stderr=subprocess.DEVNULL,
            ).strip()
            if out_act:
                active_id = int(out_act)
        except Exception:
            active_id = 0

    try:
        raw = subprocess.check_output(
            [wmctrl, "-lpG"],
            text=True,
            timeout=0.45,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return []

    windows: list[DesktopWindow] = []
    for line in raw.splitlines():
        parts = line.split(None, 8)
        if len(parts) < 8:
            continue
        try:
            wid = int(parts[0], 16)
            pid = int(parts[2])
            x, y, w, h = int(parts[3]), int(parts[4]), int(parts[5]), int(parts[6])
            title = (parts[8] if len(parts) >= 9 else parts[7]).strip()
        except Exception:
            continue
        if pid in exclude_pids or w < min_width or h < min_height:
            continue
        if _is_ignored_window(title, "", exclude_titles):
            continue
        windows.append(
            DesktopWindow(
                hwnd=wid,
                title=title,
                left=x,
                top=y,
                right=x + w,
                bottom=y + h,
                is_foreground=(active_id != 0 and wid == active_id),
            )
        )
    return windows


def enumerate_desktop_windows(
    exclude_pids: Iterable[int] | None = None,
    exclude_titles: Sequence[str] = (),
    min_width: int = 260,
    min_height: int = 160,
) -> list[DesktopWindow]:
    """Собрать список видимых окон рабочего стола (кроссплатформенно, безопасно)."""
    pids = {os.getpid()}
    if exclude_pids:
        pids.update(int(p) for p in exclude_pids if p is not None)
    try:
        if os.name == "nt":
            return _enumerate_windows_win32(pids, exclude_titles, min_width, min_height)
        return _enumerate_windows_linux(pids, exclude_titles, min_width, min_height)
    except Exception:
        return []


def is_fullscreen_app_active(
    windows: Sequence[DesktopWindow] | None = None,
    screen: ScreenBounds | None = None,
    tolerance: int = 16,
) -> bool:
    """True, если активное стороннее окно (не Ной/Островок) занимает весь экран."""
    if windows is None:
        windows = enumerate_desktop_windows(
            exclude_titles=("Ной", "Noah", "NoahIsland", "Noah Avatar", "Аватар Ной"),
        )
    if not windows:
        return False
    if screen is None:
        sw, sh = 1920, 1080
        if os.name == "nt":
            try:
                import ctypes
                sw = max(640, int(ctypes.windll.user32.GetSystemMetrics(0)))
                sh = max(480, int(ctypes.windll.user32.GetSystemMetrics(1)))
            except Exception:
                pass
        screen = ScreenBounds(0, 0, sw, sh)
    sw = screen.width
    sh = screen.height
    any_fg = any(getattr(x, "is_foreground", False) for x in windows)
    for w in windows:
        t_low = str(w.title or "").lower()
        if any(k in t_low for k in ("noah", "ной", "noahisland")):
            continue
        if any_fg and not w.is_foreground and len(windows) > 1:
            continue
        covers_x = w.left <= screen.left + tolerance and w.right >= screen.right - tolerance
        covers_y = w.top <= screen.top + tolerance and w.bottom >= screen.bottom - tolerance
        if covers_x and covers_y and w.width >= sw - tolerance * 2 and w.height >= sh - tolerance * 2:
            return True
    return False


def probe_fullscreen_context() -> bool:
    """Best-effort probe for proactive context: an app covers >=800x600 fully.

    Never raises — returns False when enumeration is unavailable. Lives here
    (not in a core runtime) because it depends on window enumeration; runtimes
    receive it as a callable, keeping their no-UI-back-edge boundary.
    """
    try:
        wins = enumerate_desktop_windows()
        if not wins:
            return False
        max_r = max(w.right for w in wins)
        max_b = max(w.bottom for w in wins)
        min_l = min(w.left for w in wins)
        min_t = min(w.top for w in wins)
        if max_r - min_l >= 800 and max_b - min_t >= 600:
            return bool(is_fullscreen_app_active(
                wins, ScreenBounds(min_l, min_t, max_r, max_b)
            ))
    except Exception:
        pass
    return False


def _rect_overlap_area(ax1: int, ay1: int, ax2: int, ay2: int, bx1: int, by1: int, bx2: int, by2: int) -> int:
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0
    return (ix2 - ix1) * (iy2 - iy1)


def select_perch_spot(
    windows: Sequence[DesktopWindow],
    screen: ScreenBounds,
    avatar_w: int,
    avatar_h: int,
    cur_pos: tuple[int, int] | None = None,
    avoid_rects: Sequence[tuple[int, int, int, int]] = (),
    min_distance: int = 60,
) -> tuple[int, int, str] | None:
    """Подобрать (x, y, window_title) для присаживания аватара на верхнюю кромку окна.

    Учитывает:
      • не садиться, если окно развёрнуто почти под самый верх экрана (нет места голове);
      • не перекрывать правую группу кнопок окна (закрытие/свернуть — отступ 165 px)
        и левый угол с иконкой (отступ 28 px);
      • не наезжать на панель Ноя (avoid_rects).
    """
    if not windows or is_fullscreen_app_active(windows, screen):
        return None

    # Сколько верхней высоты аватара «сидит» над рамкой окна (ноги у кромки окна)
    seat_offset = int(round(avatar_h * 0.78))
    candidates: list[tuple[float, int, int, str]] = []

    # Window managers can report duplicate/zero-area entries; retain one usable
    # candidate per native handle and reject windows mostly outside the screen.
    seen_handles: set[int] = set()
    for win in windows:
        if win.hwnd in seen_handles or win.width < max(280, avatar_w + 180) or win.height < 120:
            continue
        seen_handles.add(win.hwnd)
        visible_w = max(0, min(win.right, screen.right) - max(win.left, screen.left))
        visible_h = max(0, min(win.bottom, screen.bottom) - max(win.top, screen.top))
        if visible_w < max(200, avatar_w + 96) or visible_h < 120:
            continue
        ty = int(win.top) - seat_offset
        if ty < screen.top + 4 or ty + avatar_h > screen.bottom - 10:
            continue

        x_min = max(screen.left + 8, int(win.left) + 28)
        x_max = min(screen.right - avatar_w - 8, int(win.right) - avatar_w - 165)
        if x_max < x_min:
            # Для средне-узких окон допускаем чуть ближе к краю, но с защитой
            x_max = min(screen.right - avatar_w - 8, int(win.right) - avatar_w - 96)
        if x_max < x_min:
            continue

        # Кандидаты вдоль верхней кромки: ближе к левой части, центру или правой безопасной зоне
        spots_x = sorted({
            x_min + min(36, max(0, (x_max - x_min) // 5)),
            (x_min + x_max) // 2,
            max(x_min, x_max - min(40, max(0, (x_max - x_min) // 5))),
        })

        for tx in spots_x:
            overlap = 0
            for ar in avoid_rects or ():
                overlap += _rect_overlap_area(
                    tx, ty, tx + avatar_w, ty + avatar_h,
                    int(ar[0]), int(ar[1]), int(ar[2]), int(ar[3]),
                )
            if overlap > (avatar_w * avatar_h) // 4:
                continue

            dist = 999.0
            if cur_pos is not None:
                dx = tx - int(cur_pos[0])
                dy = ty - int(cur_pos[1])
                dist = (dx * dx + dy * dy) ** 0.5
                if dist < min_distance:
                    continue

            # Оценка: приоритет активному окну и минимальному перекрытию
            score = 0.0
            if win.is_foreground:
                score += 40.0
            score -= overlap * 0.02
            score += min(18.0, win.width / 100.0)
            # Prefer a nearby spot; the previous inverse preference made remote
            # windows win despite an otherwise better foreground candidate.
            if cur_pos is not None:
                score += max(-18.0, 12.0 - dist / 90.0)
            candidates.append((score, int(tx), int(ty), win.title))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, best_x, best_y, best_title = candidates[0]
    return best_x, best_y, best_title
