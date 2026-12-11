"""Действия Ной: зрение (Фаза 4) — «что на экране?» и журнал изменений экрана.

Приватность: анализ экрана выполняется ТОЛЬКО локально — модель зрения через
собственную Ollama или встроенный OCR Windows. Облако не используется никогда,
даже если в настройках включён облачный мозг.
"""
from datetime import datetime

from noah import DATA_DIR
from noah.actions.registry import Action, register
from noah import config as cfgmod
from noah.screensense import ScreenWatcher

# ссылка на живого наблюдателя (устанавливает ядро при старте)
_watcher: ScreenWatcher | None = None


def set_watcher(w: ScreenWatcher | None) -> None:
    global _watcher
    _watcher = w


def _make_analyzer() -> ScreenWatcher:
    """Анализатор для разового вопроса (использует конфиг screensense)."""
    cfg = cfgmod.load()
    return ScreenWatcher(cfg, DATA_DIR)


def whats_on_screen(question: str = "") -> str:
    """Посмотреть на экран и рассказать (или ответить на вопрос о нём)."""
    q = str(question or "").strip()
    watcher = _watcher or _make_analyzer()
    return watcher.describe(q)


def screen_events() -> str:
    """Что я видел: как менялся экран за последнее время."""
    if _watcher is None:
        return ("Наблюдение за экраном сейчас не активировано. "
                "Включите его в Настройках (раздел «Зрение»).")
    info = _watcher.snapshot_info()
    if not info.get("enabled"):
        return "Зрение выключено в настройках."
    if not info.get("watching"):
        # v0.11.1: install.bat больше нет — честная инструкция по месту
        return ("Наблюдатель экрана не смог работать (не установлены mss/Pillow "
                "или нет доступа к экрану). В собранном Ной.exe библиотеки "
                "зашиты — проверьте, что запускаете именно exe; при запуске из "
                "исходников поставьте библиотеки из requirements.txt в "
                "окружение (.venv) вашим менеджером пакетов.")
    lines = [f"Слежу за экраном: взгляд каждые {info.get('interval_sec', 20)} с."]
    if info.get("last_change_ts"):
        when = datetime.fromtimestamp(info["last_change_ts"]).strftime("%H:%M:%S")
        lines.append(f"За последний час экран менялся {info.get('changes_per_hour', 0)} раз, "
                     f"последнее изменение в {when}.")
    else:
        lines.append("Пока я не заметил ни одного изменения экрана.")
    lines.append("Сама картинка никуда не отправляется — анализ только по вашему вопросу и только локально.")
    return "\n".join(lines)


register(Action(
    name="whats_on_screen",
    description=(
        "Посмотреть на текущий экран пользователя и ответить, что на нём. "
        "Вызывай, когда пользователь спрашивает «что на экране?», «что тут?», "
        "«что я вижу?», просит прочитать текст с экрана или описать происходящее. "
        "Анализ локальный: облако не используется."
    ),
    parameters={
        "type": "object",
        "properties": {
            "question": {"type": "string",
                         "description": "Необязательный уточняющий вопрос об экране"},
        },
        "required": [],
    },
    risk="safe",
    func=whats_on_screen,
))

register(Action(
    name="screen_events",
    description="Рассказать, как менялся экран пользователя за последнее время (журнал изменений).",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=screen_events,
))
