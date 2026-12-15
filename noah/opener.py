"""Открытие путей системным обработчиком (лист без зависимостей от actions).

Вынесен из ``noah.actions.files``: ``noah.fileindex.FileIndex.open_result``
открывает найденное, а actions.files зависит от fileindex — прямой импорт
замыкал цикл. ``noah.actions.files`` переэкспортирует оба имени.
"""
from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path


def norm_path(path: str) -> Path:
    p = Path(str(path)).expanduser()
    p = Path(os.path.expandvars(str(p)))
    return p


def open_path(path: str) -> str:
    p = norm_path(path)
    if not p.exists():
        return f"Не найдено: {p}"
    try:
        if os.name == "nt":
            os.startfile(str(p))  # noqa
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return f"Открыто: {p}"
    except Exception as e:
        return f"Не удалось открыть: {e}"
