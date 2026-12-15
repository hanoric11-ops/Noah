"""Рабочий каталог данных NeMo Helix.

Вынесен из ``noah.helix.__init__``: подмодули (evals, hardener, traces,
synthesizer) используют ``helix_data_dir``, а пакет инициализирует их —
прямой импорт из ``noah.helix`` замыкал цикл. Пакет переэкспортирует
имя, существующие импорты продолжают работать.
"""
from __future__ import annotations

from pathlib import Path

from noah.paths import app_data_dir


def helix_data_dir(data_dir: str | Path | None = None) -> Path:
    """Вернуть и создать рабочий каталог для данных NeMo Helix внутри data_dir."""
    base = Path(data_dir) if data_dir is not None else Path(app_data_dir())
    out = base / "helix"
    out.mkdir(parents=True, exist_ok=True)
    return out
