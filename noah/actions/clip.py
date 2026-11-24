"""Действия Ной: память буфера обмена (Фаза 4) — «помнит буфер».

История копирований ведётся локально (data/cliplog.db, максимум 500 записей,
событийно — без опроса и без нагрузки). Облаку она недоступна никогда.
"""
import base64
import subprocess
import sys
import time

from noah import DATA_DIR
from noah.actions import Action, register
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


def copy_to_clipboard(text: str = "") -> str:
    """Положить текст в буфер обмена (нужно для шагов навыков)."""
    text = str(text or "")
    if not text:
        return "Пустой текст — копировать нечего."
    try:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(text)
        return f"Скопировано в буфер ({len(text)} знаков)."
    except Exception:
        pass
    try:
        if sys.platform == "win32":
            subprocess.run("clip", input=text.encode("utf-16-le"), check=True)
        elif sys.platform == "darwin":
            subprocess.run("pbcopy", input=text.encode("utf-8"), check=True)
        else:
            subprocess.run(["xclip", "-selection", "clipboard"],
                           input=text.encode("utf-8"), check=True)
        return f"Скопировано в буфер ({len(text)} знаков)."
    except Exception as e:
        return f"Не удалось скопировать: {e}"


def clipboard_history(limit: int = 10) -> str:
    """Показать недавние копирования."""
    items = get_store().recent(limit)
    if not items:
        return "История буфера пока пуста — я запоминаю то, что вы копируете (Ctrl+C), начиная с запуска панели."
    lines = [f"Недавние копирования ({len(items)}):"]
    for it in items:
        when = time.strftime("%H:%M:%S", time.localtime(it["ts"]))
        lines.append(f"  #{it['id']} · {when} · {_short(it['text'])}")
    return "\n".join(lines)


def clipboard_history_details(args: dict) -> list[str]:
    return ["Чтение локальной истории буфера обмена (только на этом ПК)."]


def _read_clipboard_win() -> str:
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
                           capture_output=True, timeout=10)
        return r.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def restore_previous_clip() -> str:
    """Вернуть предыдущий фрагмент в буфер («вставь предыдущее»)."""
    if sys.platform != "win32":
        return "Ошибка: вставка в буфер работает на Windows (здесь другая ОС)."
    store = get_store()
    current = _read_clipboard_win()
    prev = store.previous(before_text=current) or store.previous()
    if prev is None:
        return "Предыдущего фрагмента нет — история пуста или состоит из одной записи."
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
    return (f"Вернул в буфер фрагмент #{prev['id']} (скопирован "
            f"{time.strftime('%H:%M:%S', time.localtime(prev['ts']))}): «{_short(prev['text'], 120)}». "
            "Жмите Ctrl+V.")


register(Action(
    name="clipboard_history",
    description="Показать недавние копирования из локальной истории буфера обмена.",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Сколько последних записей показать (по умолчанию 10)"},
        },
        "required": [],
    },
    risk="safe",
    func=clipboard_history,
    details_fn=clipboard_history_details,
))

register(Action(
    name="restore_previous_clip",
    description="«Вставь предыдущее» — вернуть в буфер обмена предыдущий скопированный фрагмент.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=restore_previous_clip,
))

register(Action(
    name="copy_to_clipboard",
    description="Положить заданный текст в буфер обмена (например, чтобы переслать).",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Текст для копирования"},
        },
        "required": ["text"],
    },
    risk="safe",
    func=copy_to_clipboard,
))
