"""Безопасность обработки Office/PDF-файлов (пункт дипсику №14).

Ной читает и создаёт офисные/PDF-документы через навыки (pdf-processing,
docx-editing, ocr-extraction) и действия файлов. Разрешаемые действия
ограничены: макросы НЕ выполняются, Zip-фильтрация против zip-бомб и
проверка пути (path traversal) при распаковке.

Это защита от случайной вредоносной офисной файла (макросы, разрыв
архива, обход папок). Целенаправленный взлом — риск Ной, исходя из
доверия к входящим файлам (см. threat model в NOAH_PLAN.md).
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

# ---- Документированные лимиты (пункт дипсику №14) ----------------------

#: Макросы в Office-документах НЕ выполняются — Ной только читает текст/
#: структуру, не запускает VBA/office-скрипты.
MACROS_EXECUTED: bool = False

#: Максимальное число файлов в Office-архиве (.docx/.xlsx/.pptx = zip).
#: Ограничение против «zip-бомб» (разрыв archive + кластерный DOS).
MAX_ARCHIVE_FILES = 2000

#: Максимальный суммарный размер распакованного архива в символах/bytes
#: (ограничение декомпрессии).
MAX_ARCHIVE_TOTAL_BYTES = 200 * 1024 * 1024  # 200 МБ

#: Максимальный размер одного распакованного файла.
MAX_ARCHIVE_FILE_BYTES = 64 * 1024 * 1024    # 64 МБ

#: Максимальная вложенность в архиве (path traversal + рекурсия).
MAX_ARCHIVE_DEPTH = 32

#: Признаки path traversal в имени файла внутри архива.
_TRAVERSAL_RE = re.compile(
    r"(^|[/\\])(?:\.{1,2}[/\\]|[^/\\]*\.{1,2}(?:/|\\|$))"
)

_OFFICE_EXTS = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}


class OfficeFileError(Exception):
    """Ошибка безопасности Office/PDF-файла."""


def _check_archive_path(name: str, depth: int, base: Path) -> None:
    """Проверка имени файла внутри архива: path traversal + лимиты."""
    if _TRAVERSAL_RE.search(name):
        raise OfficeFileError(
            f"подозрительное имя в архиве (path traversal): {name}")
    if depth > MAX_ARCHIVE_DEPTH:
        raise OfficeFileError(
            f"вложенность арива слишком глубокая (>{MAX_ARCHIVE_DEPTH}): {name}")


def open_office_archive(path: str | Path, base_dir: str | Path | None = None,
                        *, extract_text: bool = True) -> dict:
    """v0.33: безопасная распаковка Office-архива (.docx/.xlsx/...).

    ПРОВЕРЯЕТ: лимит количества/размера файлов, path traversal.
    НЕ выполняет макросы — только чтение text/структуры.
    Вывод: {"files": {"name": bytes}, "count": int, "total_bytes": int}.
    """
    p = Path(path)
    if p.suffix.lower() not in _OFFICE_EXTS:
        raise OfficeFileError(
            f"не Office-архив: {p.suffix} (поддерживаются "
            f"{', '.join(sorted(_OFFICE_EXTS))})")
    base = Path(base_dir) if base_dir else p.parent

    files: dict[str, bytes] = {}
    total = 0
    with zipfile.ZipFile(p, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_FILES:
            raise OfficeFileError(
                f"архив содержит слишком много файлов: "
                f"{len(infos)} > {MAX_ARCHIVE_FILES}")
        for info in infos:
            depth = info.filename.count("/") + info.filename.count("\\")
            _check_archive_path(info.filename, depth, base)
            # Directory entry — пропускаем
            if info.is_dir() or info.filename.endswith("/"):
                continue
            data = zf.read(info.filename)
            if len(data) > MAX_ARCHIVE_FILE_BYTES:
                raise OfficeFileError(
                    f"файл в архиве слишком большой: "
                    f"{info.filename} ({len(data)} > "
                    f"{MAX_ARCHIVE_FILE_BYTES})")
            total += len(data)
            if total > MAX_ARCHIVE_TOTAL_BYTES:
                raise OfficeFileError(
                    f"суммарный размер распаковки превышает лимит: "
                    f"{total} > {MAX_ARCHIVE_TOTAL_BYTES}")
            files[info.filename] = data
    return {"files": files, "count": len(files), "total_bytes": total}


def limits_as_text() -> str:
    """Текстовые лимиты — для документации/UI."""
    return (
        f"Office/PDF-безопасность (пункт дипсику №14):\n"
        f"• макросы НЕ выполняются (MACROS_EXECUTED=False)\n"
        f"• лимит файлов в Office-архиве: {MAX_ARCHIVE_FILES}\n"
        f"• лимит одного распакованного файла: "
        f"{MAX_ARCHIVE_FILE_BYTES // 1024 // 1024} МБ\n"
        f"• лимит суммарного размера распаковки: "
        f"{MAX_ARCHIVE_TOTAL_BYTES // 1024 // 1024} МБ\n"
        f"• лимит вложенности: {MAX_ARCHIVE_DEPTH}\n"
        f"• фильтрация path traversal: включена\n"
    )
