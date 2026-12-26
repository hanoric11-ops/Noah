"""Действия Ной: память буфера обмена (Фаза 4) — «помнит буфер».

v0.34.0 «Оптимизация количества»: все операции с буфером объединены в
ОДНО действие `clipboard` (под-действия: read / write / history /
restore / copy). История копирований ведётся локально
(data/cliplog.db, максимум 500 записей, событийно — без опроса и без
нагрузки). Облаку она недоступна никогда.
"""
import shutil
import subprocess
import sys
import time

from noah import DATA_DIR
from noah.actions.registry import Action, register
from noah.cliplog import ClipStore

_store: ClipStore | None = None


def get_store() -> ClipStore:
    global _store
    if _store is None:
        _store = ClipStore(DATA_DIR / "cliplog.db")
    return _store


def _short(text: str, n: int = 80) -> str:
    text = text.replace("\n", " ⏎ ")
    return text[:n] + ("…" if len(text) > n else "")


_PS = ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-Command"]
_PS_CLIPBOARD = "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; "
_EMPTY = "(буфер обмена пуст)"
_WRITE_ACTIONS = {"write", "copy", "write_clipboard", "copy_to_clipboard"}


def _qt_clipboard():
    import threading
    if threading.current_thread() is threading.main_thread():
        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if isinstance(app, QApplication):
                return app.clipboard()
        except ImportError:
            pass
    return None


def _run_backend(commands, payload=None):
    last_error = None
    for cmd in commands:
        if not shutil.which(cmd[0]):
            continue
        try:
            return subprocess.run(cmd, input=payload,
                                  stdout=subprocess.PIPE if payload is None else subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, check=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            last_error = exc
    # CalledProcessError can contain clipboard-related command arguments.
    raise RuntimeError("системный буфер недоступен") from last_error


def _read_clipboard_raw() -> str:
    cb = _qt_clipboard()
    if cb is not None:
        return cb.text()
    if sys.platform == "win32":
        commands = [_PS + [_PS_CLIPBOARD +
                           "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
                           "[Console]::Write([Windows.Forms.Clipboard]::GetText())"]]
    elif sys.platform == "darwin":
        commands = [["pbpaste"]]
    else:
        commands = [["wl-paste", "--no-newline"], ["xclip", "-o", "-selection", "clipboard"], ["xsel", "-ob"]]
    return _run_backend(commands).decode("utf-8", errors="replace")


def _clipboard_read(max_chars: int = 4000) -> str:
    try:
        return _read_clipboard_raw()[:max_chars] or _EMPTY
    except (RuntimeError, OSError):
        return "Ошибка чтения: системный буфер недоступен."


def _write_clipboard_raw(text: str) -> None:
    cb = _qt_clipboard()
    if cb is not None:
        cb.setText(text)
        return
    if sys.platform == "win32":
        commands = [_PS + [_PS_CLIPBOARD +
                           "[Console]::InputEncoding=[Text.UTF8Encoding]::new($false); "
                           "$text=[Console]::In.ReadToEnd(); "
                           "if ($text.Length) { [Windows.Forms.Clipboard]::SetText($text) } "
                           "else { [Windows.Forms.Clipboard]::Clear() }"]]
    elif sys.platform == "darwin":
        commands = [["pbcopy"]]
    else:
        commands = [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]]
    _run_backend(commands, text.encode("utf-8"))


def _clipboard_write(text: str) -> str:
    text = str(text or "")
    try:
        _write_clipboard_raw(text)
    except (RuntimeError, OSError):
        return "Не удалось положить текст: системный буфер недоступен."
    return f"Текст ({len(text)} символов) помещён в буфер обмена."


def clipboard(action: str = "history", text: str = "", limit: int = 10) -> str:
    """Одно действие для всего буфера обмена.

    Под-действия:
      - read      — прочитать текущий текст буфера;
      - write     — положить текст в буфер;
      - copy      — то же, что write;
      - history   — недавние копирования (локальная история);
      - restore   — «вставь предыдущее» — вернуть в буфер прошлый фрагмент.
    """
    a = str(action or "history").strip().lower()
    if a in ("read", "read_clipboard"):
        return _clipboard_read()
    if a in _WRITE_ACTIONS:
        return _clipboard_write(text)
    if a == "history":
        items = get_store().recent(max(1, min(int(limit or 10), 50)))
        if not items:
            return ("История буфера пока пуста — я запоминаю то, что вы "
                    "копируете (Ctrl+C), начиная с запуска панели.")
        lines = [f"Недавние копирования ({len(items)}):"]
        for it in items:
            when = time.strftime("%H:%M:%S", time.localtime(it["ts"]))
            lines.append(f"  #{it['id']} · {when} · {_short(it['text'])}")
        return "\n".join(lines)
    if a in ("restore", "restore_previous_clip"):
        store = get_store()
        try:
            current = _read_clipboard_raw()
        except (RuntimeError, OSError):
            return "Ошибка чтения: системный буфер недоступен."
        prev = store.previous(before_text=current)
        if prev is None:
            return "Предыдущего отличающегося фрагмента нет."
        try:
            _write_clipboard_raw(prev["text"])
        except (RuntimeError, OSError):
            return "Ошибка возврата: системный буфер недоступен."
        return (f"Вернул в буфер фрагмент #{prev['id']} (скопирован "
                f"{time.strftime('%H:%M:%S', time.localtime(prev['ts']))}): "
                f"«{_short(prev['text'], 120)}». Жмите Ctrl+V.")
    return (f"Буфер: неизвестное под-действие «{a}». "
            "Доступны: read, write, copy, history, restore.")


register(Action(
    name="clipboard",
    description="Буфер обмена: прочитать, положить, история копирований, возврат предыдущего.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "read/write/copy/history/restore.", "default": "history"},
            "text": {"type": "string", "description": "Текст для write/copy.", "default": ""},
            "limit": {"type": "integer", "description": "Сколько записей истории показать (1-50).", "default": 10},
        },
        "required": [],
    },
    risk=lambda a: "confirm" if str(a.get("action", "history")).strip().lower() in _WRITE_ACTIONS else "safe",
    func=clipboard,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'history')}",
                          f"Текст: {str(a.get('text', ''))[:100]}"],
))
