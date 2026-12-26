"""Голосовой ввод текста (диктовка) Ноя — clean-room (Блок 2).

Возможности:
  • clean_dictation_text: очистка и пунктуация продиктованного текста
    («запятая», «точка», «вопросительный знак», «восклицательный знак»,
    «новая строка», заглавные буквы после конца предложения);
  • set_clipboard_text / paste_to_active_window: копирование в буфер и вставка
    в текущее активное окно (Win32 ctypes или Linux xclip/wl-copy + xdotool);
  • DictationManager: управление режимом диктовки через локальные уши Ноя
    (noah.voice.Listener -> GigaAM-v3 / faster-whisper) с историей диктовок.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque

log = logging.getLogger("noah.dictation")

_TARGETS = {"active_window", "clipboard", "chat"}
_CLIPBOARD_LOCK = threading.Lock()

_PUNCT_REPLACEMENTS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:новая строка|с новой строки|абзац)\b", re.IGNORECASE), "\n"),
    (re.compile(r"\b(?:вопросительный знак|знак вопроса)\b", re.IGNORECASE), "?"),
    (re.compile(r"\b(?:восклицательный знак|знак восклицания)\b", re.IGNORECASE), "!"),
    (re.compile(r"\b(?:многоточие|троеточие)\b", re.IGNORECASE), "…"),
    (re.compile(r"\bточка с запятой\b", re.IGNORECASE), ";"),
    (re.compile(r"\bдвоеточие\b", re.IGNORECASE), ":"),
    (re.compile(r"\bзапятая\b", re.IGNORECASE), ","),
    (re.compile(r"\bточка\b", re.IGNORECASE), "."),
    (re.compile(r"\bтире\b", re.IGNORECASE), " — "),
]


def clean_dictation_text(raw: str, capitalize: bool = True) -> str:
    """Превратить распознанную речь в аккуратный текст с пунктуацией."""
    text = str(raw or "").strip()
    if not text:
        return ""

    for rx, rep in _PUNCT_REPLACEMENTS:
        text = rx.sub(rep, text)

    # Убираем пробелы перед знаками препинания и нормализуем переносы
    # Защищаем числа (3.14, 1,5, 10:30) и веб-ссылки от разрыва пробелами
    text = re.sub(r"[ \t]+([.,!?;:…])", r"\1", text)
    _url_spans = [m.span() for m in re.finditer(r"https?://\S+", text, re.IGNORECASE)]

    def _space_after_punct(m: re.Match) -> str:
        ch = m.group(1)
        pos = m.start()
        if any(a <= pos < b for a, b in _url_spans):
            return ch
        prev_ch = text[pos - 1] if pos > 0 else ""
        next_ch = text[pos + 1] if pos + 1 < len(text) else ""
        if ch in ".,:" and prev_ch.isdigit() and next_ch.isdigit():
            return ch
        if ch == ":" and text[pos:pos + 3] == "://":
            return ch
        return ch + " "

    text = re.sub(r"([.,!?;:])(?=[^\s\n.,!?;:…\"'»)])", _space_after_punct, text)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()

    if capitalize and text:
        _cap_url_spans = [m.span() for m in re.finditer(r"https?://\S+", text, re.IGNORECASE)]
        out_chars = list(text)
        cap_next = True
        for idx, ch in enumerate(out_chars):
            if any(a <= idx < b for a, b in _cap_url_spans):
                cap_next = False
                continue
            if cap_next and ch.isalpha():
                out_chars[idx] = ch.upper()
                cap_next = False
            elif ch in ".!?…\n":
                cap_next = True
            elif not ch.isspace():
                cap_next = False
        text = "".join(out_chars)

    return text


def _set_clipboard_win32(text: str) -> bool:
    import ctypes
    from ctypes import wintypes

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    data = (text + "\x00").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(h_mem)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, h_mem))
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Положить текст в системный буфер обмена (Windows / Linux / Qt)."""
    val = str(text or "")
    if sys.platform.startswith("win"):
        try:
            if _set_clipboard_win32(val):
                return True
        except Exception:
            pass

    if sys.platform.startswith("linux"):
        for tool, args in (
            ("wl-copy", []),
            ("xclip", ["-selection", "clipboard"]),
            ("xsel", ["--clipboard", "--input"]),
        ):
            exe = shutil.which(tool)
            if exe:
                try:
                    res = subprocess.run([exe, *args], input=val.encode("utf-8"), timeout=3, check=False)
                    if res.returncode == 0:
                        return True
                except Exception:
                    pass

    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None and threading.current_thread() is threading.main_thread():
            cb = app.clipboard()
            if cb is not None:
                cb.setText(val)
                return True
    except Exception:
        pass
    return False


def _send_ctrl_v() -> bool:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            VK_CONTROL = 0x11
            VK_V = 0x56
            KEYEVENTF_KEYUP = 0x0002
            u = ctypes.windll.user32
            u.keybd_event(VK_CONTROL, 0, 0, 0)
            u.keybd_event(VK_V, 0, 0, 0)
            time.sleep(0.03)
            u.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
            u.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
            return True
        except Exception:
            return False

    if sys.platform.startswith("linux"):
        for cmd in (["xdotool", "key", "--clearmodifiers", "ctrl+v"], ["wtype", "-M", "ctrl", "v", "-m", "ctrl"]):
            exe = shutil.which(cmd[0])
            if exe:
                try:
                    res = subprocess.run([exe, *cmd[1:]], capture_output=True, timeout=3, check=False)
                    if res.returncode == 0:
                        return True
                except Exception:
                    pass
    return False


def insert_text_into_active_window(text: str, paste_mode: str = "clipboard_paste") -> dict:
    """Скопировать текст в буфер и (по запросу) вставить в активное окно Ctrl+V."""
    clean = str(text or "")
    if not clean:
        return {"ok": False, "copied": False, "pasted": False, "text": "", "message": "Пустой текст для вставки."}

    with _CLIPBOARD_LOCK:
        copied = set_clipboard_text(clean)
        if not copied:
            return {"ok": False, "copied": False, "pasted": False, "text": clean,
                    "message": "Не удалось поместить текст в буфер обмена."}
        pasted = False
        if paste_mode == "clipboard_paste":
            time.sleep(0.05)
            pasted = _send_ctrl_v()

    if pasted:
        msg = "Текст вставлен в активное окно."
    else:
        msg = "Текст скопирован в буфер обмена (нажмите Ctrl+V для вставки)."
    return {"ok": True, "copied": True, "pasted": pasted, "text": clean, "message": msg}


class DictationManager:
    """Контроллер режима голосовой диктовки поверх локальных ушей Ноя."""

    def __init__(self, on_result=None, on_error=None, input_device=None) -> None:
        self._on_result = on_result or (lambda _res: None)
        self._on_error = on_error or (lambda _err: None)
        self._input_device = input_device
        self._listener = None
        self._lock = threading.Lock()
        self._lifecycle = threading.RLock()
        self._session = 0
        self._state = "idle"
        self._start_error = ""
        self._active = False
        self._target = "active_window"
        self._history: deque[dict] = deque(maxlen=25)

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def target(self) -> str:
        with self._lock:
            return self._target

    def history(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._history]

    def process_recognized_text(self, raw_text: str, target: str | None = None) -> dict:
        with self._lock:
            cur_target = self._target
        tgt = str(target or cur_target or "active_window").strip().lower()
        if tgt not in _TARGETS:
            return {"ok": False, "text": "", "target": tgt, "message": "Неизвестная цель диктовки."}
        clean = clean_dictation_text(raw_text)
        if not clean:
            return {"ok": False, "text": "", "target": tgt, "message": "Речь не распознана."}

        if tgt == "active_window":
            ins = insert_text_into_active_window(clean, paste_mode="clipboard_paste")
            res = {"ok": bool(ins.get("ok")), "text": clean, "target": tgt, **ins}
        elif tgt == "clipboard":
            ins = insert_text_into_active_window(clean, paste_mode="clipboard_only")
            res = {"ok": bool(ins.get("ok")), "text": clean, "target": tgt, **ins}
        else:
            res = {"ok": True, "text": clean, "target": "chat", "copied": False, "pasted": False, "message": "Текст продиктован."}

        res["ts"] = int(time.time())
        with self._lock:
            self._history.appendleft(dict(res))
        return res

    def _complete(self, session: int, target: str, *, text: str = "", error: str = "") -> None:
        with self._lock:
            if session != self._session:
                return
            if self._state == "starting" and error:
                self._start_error = error
                return
            if self._state != "recognizing":
                return
            self._state = "delivering"
        try:
            if error:
                self._on_error(error)
            else:
                result = self.process_recognized_text(text, target=target)
                if result.get("ok"):
                    self._on_result(result)
                else:
                    self._on_error(str(result.get("message") or "Не удалось распознать речь."))
        finally:
            with self._lock:
                if session == self._session:
                    self._state = "idle"

    def start(self, target: str = "active_window", input_device=None) -> dict:
        target = str(target or "active_window").strip().lower()
        if target not in _TARGETS:
            return {"ok": False, "active": self.active, "error": "Неизвестная цель диктовки."}
        with self._lifecycle:
            with self._lock:
                if self._active:
                    return {"ok": True, "active": True, "target": self._target, "message": "Диктовка уже идёт."}
                if self._state != "idle":
                    return {"ok": False, "active": False, "busy": True, "error": "Предыдущая диктовка ещё распознаётся."}
                self._state = "starting"
                self._start_error = ""
                self._session += 1
                session = self._session
            dev = input_device if input_device is not None else self._input_device
            try:
                from noah.voice import Listener
                lst = Listener(
                    on_text=lambda raw: self._complete(session, target, text=raw),
                    on_error=lambda err: self._complete(session, target, error=str(err) or "Ошибка диктовки."),
                    input_device=dev,
                    min_seconds=0.35,
                )
                opened = lst.start()
            except Exception as exc:
                opened = False
                with self._lock:
                    self._start_error = f"Не удалось открыть микрофон: {type(exc).__name__}."
            with self._lock:
                if not opened:
                    self._state = "idle"
                    return {"ok": False, "active": False, "error": self._start_error or "Микрофон недоступен или не открылся."}
                self._listener = lst
                self._target = target
                self._active = True
                self._state = "recording"
            return {"ok": True, "active": True, "target": target, "message": "Диктовка запущена — говорите…"}

    def stop(self) -> dict:
        with self._lifecycle:
            with self._lock:
                lst = self._listener
                was_active = self._active
                self._listener = None
                self._active = False
                if lst is not None:
                    self._state = "recognizing"
            if lst is not None:
                try:
                    lst.stop()
                except Exception as exc:
                    with self._lock:
                        self._state = "idle"
                    return {"ok": False, "active": False, "error": str(exc)}
        return {
            "ok": True,
            "active": False,
            "was_active": was_active,
            "message": "Диктовка остановлена — распознаю…" if was_active else "Диктовка не была активна.",
        }

    def toggle(self, target: str = "active_window", input_device=None) -> dict:
        with self._lifecycle:
            return self.stop() if self.active else self.start(target=target, input_device=input_device)

    def status(self) -> dict:
        with self._lock:
            return {
                "ok": True,
                "active": self._active,
                "state": self._state,
                "target": self._target,
                "history_count": len(self._history),
                "last": dict(self._history[0]) if self._history else None,
            }


_DEFAULT_MANAGER = DictationManager()


def get_dictation_manager() -> DictationManager:
    return _DEFAULT_MANAGER
