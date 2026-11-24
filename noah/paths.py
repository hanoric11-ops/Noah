"""Единая папка данных Ной (v0.9.13) — одно место для ВСЕХ больших файлов.

Ной.exe лежит в dist\\Noah\\, а запуск из исходников — в папке проекта;
у каждого свой BASE_DIR. Чтобы тяжёлые артефакты не дублировались, ВСЁ
большое живёт в ОДНОЙ папке независимо от способа запуска:

    Windows:  %LOCALAPPDATA%\\Noah          (C:\\Users\\<вы>\\AppData\\Local\\Noah)
    прочие:   <папка проекта>/data (песочница/тесты)

Тонкости:
  • можно принудительно задать папку переменной окружения NOAH_DATA_DIR
    (тесты так изолируются от хозяина);
  • v0.20.0: голос живёт в speech_root() — piper/, voices/, stt/;
    всё качается один раз через noah/dlman.py (прогресс — в полосе
    панели). Папка старого Voicebox (data/voicebox) больше не нужна:
    сервер выведен из тракта, модуль noah/voicebox.py удалён;
  • базы (memory.db и прочие) остаются в data/ рядом с программой.
"""
from __future__ import annotations

import os
from pathlib import Path


def data_root() -> Path:
    """Корень общих данных: %PROGRAMDATA%\\Noah (Windows) или data/ (прочие).

    v0.22.0: %LOCALAPPDATA% → %PROGRAMDATA% (C:\\ProgramData\\Noah).
    Причина: путь без кириллицы и без личной папки хозяина — Пайпер
    (espeak-ng-data) падал с 0xC0000409 на путях вида
    C:\\Users\\Илья\\… (журнал хозяина 30–31.10). ProgramData один
    для всех способов запуска, имя всегда ASCII.
    """
    env = str(os.environ.get("NOAH_DATA_DIR") or "").strip()
    if env:
        p = Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    if os.name == "nt":
        base = str(os.environ.get("PROGRAMDATA") or "")
        if not base:
            sysroot = str(os.environ.get("SystemRoot") or r"C:\Windows")
            base = str(Path(sysroot).parent / "ProgramData")
        p = Path(base) / "Noah"
        p.mkdir(parents=True, exist_ok=True)
        return p
    # не-Windows (песочница/тесты): держим всё в проекте, как раньше
    p = Path(__file__).resolve().parent.parent / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def downloads_state_file() -> Path:
    """Журнал загрузок downloads.json — «что уже скачано» переживает запуск."""
    return data_root() / "downloads.json"


def speech_root() -> Path:
    """v0.20.0 «Дыхание»: папка собственного голоса Ной.

    Внутри: piper/ (синтезатор Пайпер, ~25 МБ), voices/ (русские голоса
    Пайпера, по ~63 МБ), stt/ (модели ушей faster-whisper). Всё качается
    ОДИН раз, живёт в общей папке данных независимо от способа запуска.
    """
    p = data_root() / "speech"
    p.mkdir(parents=True, exist_ok=True)
    return p

