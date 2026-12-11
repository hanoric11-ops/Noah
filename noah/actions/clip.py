"""Действия Ной: память буфера обмена (Фаза 4) — «помнит буфер».

v0.34.0 «Оптимизация количества»: все операции с буфером объединены в
ОДНО действие `clipboard` (под-действия: read / write / history /
restore / copy). История копирований ведётся локально
(data/cliplog.db, максимум 500 записей, событийно — без опроса и без
нагрузки). Облаку она недоступна никогда.
"""
import base64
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


def _ps_error() -> str:
    return "Это действие доступно только на Windows (здесь другая операционная система)."


def _ps_run(cmd: str, timeout: int = 15) -> str:
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-Command", cmd],
        capture_output=True, timeout=timeout,
    )
    return r.stdout.decode("utf-8", errors="replace").strip()


def _clipboard_read(max_chars: int = 4000) -> str:
    """Прочитать текст из буфера обмена (Windows, Linux X11/Wayland, macOS)."""
    import threading
    limit = max(200, min(int(max_chars or 4000), 20000))
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None and threading.current_thread() is threading.main_thread():
            cb = app.clipboard()
            if cb is not None:
                text = str(cb.text() or "")
                if text:
                    return text[:limit]
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            text = _ps_run("Get-Clipboard -Format Text | Out-String")
            text = text.strip("\r\n ")
            if text:
                return text[:limit]
        except Exception as e:
            return f"Ошибка чтения буфера: {e}"
    elif sys.platform == "darwin":
        try:
            r = subprocess.run(["pbpaste"], capture_output=True, timeout=10)
            text = r.stdout.decode("utf-8", errors="replace").strip()
            if text:
                return text[:limit]
        except Exception:
            pass
    else:
        for cmd in (
            ["wl-paste", "--no-newline"],
            ["xclip", "-o", "-selection", "clipboard"],
            ["xsel", "-ob"],
        ):
            if not shutil.which(cmd[0]):
                continue
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=10)
                if r.returncode == 0:
                    text = r.stdout.decode("utf-8", errors="replace").strip()
                    if text:
                        return text[:limit]
            except Exception:
                continue
    return "(буфер обмена пуст)"


def _clipboard_write(text: str) -> str:
    """Положить текст в буфер обмена (Windows, Linux X11/Wayland, macOS)."""
    import threading
    text = str(text or "")
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None and threading.current_thread() is threading.main_thread():
            cb = app.clipboard()
            if cb is not None:
                cb.setText(text)
                return f"Текст ({len(text)} символов) помещён в буфер обмена."
    except Exception:
        pass
    try:
        if sys.platform == "win32":
            subprocess.run("clip", input=text.encode("utf-16-le"),
                           check=True, timeout=15)
            return f"Текст ({len(text)} символов) помещён в буфер обмена."
        elif sys.platform == "darwin":
            subprocess.run("pbcopy", input=text.encode("utf-8"),
                           check=True, timeout=15)
            return f"Текст ({len(text)} символов) помещён в буфер обмена."
        else:
            for cmd in (
                ["wl-copy"],
                ["xclip", "-selection", "clipboard"],
                ["xsel", "-ib"],
            ):
                if not shutil.which(cmd[0]):
                    continue
                subprocess.run(cmd, input=text.encode("utf-8"),
                               check=True, timeout=15)
                return f"Текст ({len(text)} символов) помещён в буфер обмена."
            return "Не удалось положить в буфер: установите xclip, xsel или wl-copy."
    except Exception as e:
        return f"Не удалось положить в буфер: {e}"


def _read_clipboard_raw() -> str:
    if sys.platform == "win32":
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                               capture_output=True, timeout=10)
            return r.stdout.decode("utf-8", errors="replace").strip()
        except Exception:
            return ""
    res = _clipboard_read()
    return "" if res in ("(буфер обмена пуст)",) or res.startswith("Ошибка ") else res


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
    if a in ("write", "copy", "write_clipboard", "copy_to_clipboard"):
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
        current = _read_clipboard_raw()
        prev = store.previous(before_text=current) or store.previous()
        if prev is None:
            return "Предыдущего фрагмента нет — история пуста или состоит из одной записи."
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "Set-Clipboard -Value ([System.Text.Encoding]::UTF8.GetString"
                     "([Convert]::FromBase64String('"
                     + base64.b64encode(prev["text"].encode("utf-8")).decode("ascii")
                     + "')))"],
                    capture_output=True, timeout=15,
                )
            except Exception as e:
                return f"Ошибка возврата в буфер: {e}"
        else:
            res = _clipboard_write(prev["text"])
            if not res.startswith("Текст"):
                return res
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
    risk=lambda a: "confirm" if str(a.get("action", "history")).lower() in ("write", "copy") else "safe",
    func=clipboard,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'history')}",
                          f"Текст: {str(a.get('text', ''))[:100]}"],
))
