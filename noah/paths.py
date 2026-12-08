"""Единая папка данных Ной (v0.9.13) — одно место для ВСЕХ больших файлов.

Ной.exe лежит в dist\\Noah\\, а запуск из исходников — в папке проекта;
у каждого свой BASE_DIR. Чтобы тяжёлые артефакты не дублировались, ВСЁ
большое живёт в ОДНОЙ папке независимо от способа запуска:

    Windows:  %LOCALAPPDATA%\\Noah          (C:\\Users\\<вы>\\AppData\\Local\\Noah)
    прочие:   <папка проекта>/data (песочница/тесты)

Тонкости:
  • можно принудительно задать папку переменной окружения NOAH_DATA_DIR
    (тесты так изолируются от хозяина);
  • v0.20.0: голос живёт в speech_root() — bluev3/, gigaam/, stt/;
    всё качается один раз через noah/dlman.py (прогресс — в полосе
    панели). v0.36.4: Kokoro удалён — папка kokoro/ больше не нужна. Папка старого Voicebox (data/voicebox) больше не нужна:
    сервер выведен из тракта, модуль noah/voicebox.py удалён;
  • базы (memory.db и прочие) остаются в data/ рядом с программой.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# v0.30.0 «Пути данных — один источник правды» (аудит п.1.4): решение
# «где лежат данные» принимается ВСЁГДА здесь, в paths.py. Никто больше
# не вычисляет data/ сам (core.py читала несуществующую секцию
# config["paths"], journal.py — свой копии логики, memory.db — относила
# к рабочей папке). app_data_dir() — прикладная папка (журнал, базы,
# Разум, скриншоты); data_root() — общая папка тяжёлых файлов (речь,
# кеши). Обе функции кешируются и ни при каком сбое не бросают.
_app_data_cache: "Path | None" = None
_app_data_done = False
_config_override: "str | None" = None   # пути из config["paths"]["data_dir"]


def set_data_dir_override(path) -> None:
    """v0.30.0: принудительно задать прикладную папку данных (config.json
    paths.data_dir). Сбрасывает кеш app_data_dir() — звать до первого
    вызова app_data_dir(), чтобы решение принять заново."""
    global _app_data_cache, _app_data_done, _config_override
    if path:
        _config_override = str(path)
        _app_data_cache = None
        _app_data_done = False


def data_root() -> Path:
    """Корень общих данных: %PROGRAMDATA%\\Noah (Windows) или data/ (прочие).

    v0.22.0: %LOCALAPPDATA% → %PROGRAMDATA% (C:\\ProgramData\\Noah).
    Причина: путь без кириллицы и без личной папки пользователя — прежний
    голосовой движок падал с 0xC0000409 на путях с кириллицей.
    ProgramData один для всех способов запуска, имя всегда ASCII.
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


def app_data_dir() -> Path:
    """Прикладная папка данных: data/ рядом с программой.

    v0.30.0 «Пути данных — один источник правды» (аудит п.1.4): это
    ТАК ЖЕ папка, где живёт журнал (noah/journal.py) — решение
    "где лежат данные" принимается ОДИН раз, здесь. Приоритет:
      1) NOAH_DATA_DIR — переменная окружения (тесты так изолируются);
      2) data/ рядом с программой: папка проекта (исходники) или папка
         exe (собранный Ной.exe); если записать туда нельзя
         (read-only диск, установка в Program Files) —
      3) data_root() — общая папка общих данных (C:/ProgramData/Noah).

    Всё, что относится к приложению (журнал, memory.db, cliplog.db,
    fileindex.db, data/mind Разума, скриншоты), идёт ОТСЮДА.
    """
    global _app_data_cache, _app_data_done
    env = str(os.environ.get("NOAH_DATA_DIR") or "").strip()
    if env and not _config_override:
        p = Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    if not _app_data_done:
        _app_data_done = True
        try:
            if _config_override:
                p = Path(_config_override)
                p.mkdir(parents=True, exist_ok=True)
                _app_data_cache = p
                return p
            if getattr(sys, "frozen", False):
                base = Path(sys.executable).resolve().parent
            else:
                base = Path(__file__).resolve().parent.parent
            d = base / "data"
            d.mkdir(parents=True, exist_ok=True)
            probe = d / ".noah_app_data_probe.tmp"   # папка реально записываема?
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            _app_data_cache = d
        except Exception:
            _app_data_cache = None
    if _app_data_cache is not None:
        return _app_data_cache
    return data_root()


def downloads_state_file() -> Path:
    """Журнал загрузок downloads.json — «что уже скачано» переживает запуск."""
    return data_root() / "downloads.json"


def speech_root() -> Path:
    """v0.20.0 «Дыхание»: папка собственного голоса Ной.

    Внутри (v0.36.4): bluev3/ (рот Blue TTS v3, ~388 МБ + 15 голосов),
    gigaam/ (основные уши GigaAM-v3, ~225 МБ), stt/ (запасные уши
    faster-whisper). Всё качается ОДИН раз, живёт в общей папке данных
    независимо от способа запуска.
    """
    p = data_root() / "speech"
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_zip_write(zf, src, arcname: str | None = None) -> None:
    """Потоково добавить файл в ZipFile, поджимая mtime < 1980-01-01 (иначе ValueError)."""
    import shutil
    import stat
    import time
    import zipfile

    fp = Path(src)
    st = fp.stat()
    arc = str(arcname) if arcname is not None else fp.name
    arc = arc.replace(os.sep, "/").lstrip("/")
    while os.path.splitdrive(arc)[0]:
        arc = os.path.splitdrive(arc)[1].lstrip("/")
    try:
        dt = time.localtime(st.st_mtime)[0:6]
    except (OSError, OverflowError, ValueError):
        dt = (1980, 1, 1, 0, 0, 0)
    if dt[0] < 1980:
        dt = (1980, 1, 1, 0, 0, 0)
    zinfo = zipfile.ZipInfo(arc, dt)
    zinfo.external_attr = (st.st_mode & 0xFFFF) << 16
    if stat.S_ISDIR(st.st_mode):
        zinfo.external_attr |= 0x10
    zinfo.compress_type = zf.compression
    with fp.open("rb") as f_in, zf.open(zinfo, "w") as f_out:
        shutil.copyfileobj(f_in, f_out, length=262144)


