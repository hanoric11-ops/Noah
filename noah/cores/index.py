"""File index core/service.

Responsibilities: background filesystem scanning and local search index.
Runs as an in-process lifecycle service owned by the main core.
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.fileindex import FileIndex  # noqa: F401

        return {"ok": True, "importable": True}
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="index",
    role="file-index",
    description=(
        "Ядро индексации файлов: фоновое сканирование и быстрый локальный поиск "
        "по именам/содержимому (in-process сервис)."
    ),
    process_isolated=False,
    entrypoint="noah.fileindex:FileIndex",
    protocol="in-process Python API",
    owns=("file-scan", "name-search", "content-search"),
    health=_health,
)
