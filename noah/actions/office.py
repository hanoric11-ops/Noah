"""Office-действия Ноя (Work with office files: Word/Excel/PowerPoint/PDF).

Работа с офисными файлами из действий Ноя — без внешней программы:
- Word (.docx) — чтение текста, создание документа (python-docx);
- Excel (.xlsx) — чтение таблицы, создание (openpyxl);
- PowerPoint (.pptx) — создание презентации (python-pptx);
- PDF — чтение текста (pypdf).

Библиотеки опциональные (опциональные зависимости Noah): если не
установлена — честный пропуск с инструкцией по установке.office_status — safe: какие библиотеки доступны.
office_docx_read / office_xlsx_read / office_pdf_read — safe: чтение.
office_docx_create / office_xlsx_create / office_pptx_create — confirm:
    создание файла (подпись/подтверждение — пишется файл на ПК).

Безопасность: пути читаются/создаются в data/office/ (или переданный
файл), ограничение размера (office_pdf_read — 200 страниц), внешних
ссылок не раскрывается. Все действия локальны.
"""
import os

from noah.actions import Action, register
from noah.paths import app_data_dir

LIMIT_PDF_PAGES = 200
LIMIT_CHARS = 20000


def _office_dir() -> str:
    d = os.path.join(str(app_data_dir()), "office")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _resolve_path(path: str) -> str:
    """Путь к файлу: абсолютный или относительно data/office/."""
    p = str(path or "").strip()
    if not p:
        raise ValueError("нужен путь к файлу")
    if os.path.isabs(p):
        return os.path.abspath(p)
    return os.path.join(_office_dir(), os.path.basename(p) or "file")


def _have(module: str) -> bool:
    try:
        __import__(module)
        return True
    except Exception:
        return False


def _libs() -> dict:
    return {
        "python-docx": _have("docx"),
        "openpyxl": _have("openpyxl"),
        "python-pptx": _have("pptx"),
        "pypdf": _have("pypdf"),
    }


def office_status() -> str:
    """Доступность библиотек офис-действий (safe)."""
    libs = _libs()
    rows = [f"{'✅' if ok else '❌'} {name}" for name, ok in libs.items()]
    ok_all = all(libs.values())
    return (f"Office-действия: {'всё доступно' if ok_all else 'некоторые библиотеки отсутствуют'}.\n"
            + "Библиотеки: " + ", ".join(rows)
            + "\nКаталог: " + _office_dir() +
            (f"\nУстановить: pip install {' '.join(n for n, o in libs.items() if not o)}"
             if not ok_all else ""))


def office_docx_read(path: str) -> str:
    """Прочитать текст .docx (safe)."""
    if not _have("docx"):
        return "Office: нет python-docx — pip install python-docx"
    try:
        from docx import Document
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        doc = Document(p)
        parts = [para.text for para in doc.paragraphs if para.text.strip()]
        text = "\n".join(parts)
        return f"Office (docx): {p}\n{text[:LIMIT_CHARS]}" + (
            "… (обрезано)" if len(text) > LIMIT_CHARS else "")
    except Exception as exc:
        return f"Office (docx): ошибка — {type(exc).__name__}: {exc}"


def office_docx_create(path: str, title: str = "", content: str = "") -> str:
    """Создать .docx (confirm)."""
    if not _have("docx"):
        return "Office: нет python-docx — pip install python-docx"
    try:
        from docx import Document
        p = _resolve_path(path)
        doc = Document()
        if title:
            doc.add_heading(str(title).strip()[:200], level=1)
        for para in str(content or "").splitlines():
            if para.strip():
                doc.add_paragraph(para.strip())
        doc.save(p)
        return f"Office: документ готов — {p}"
    except Exception as exc:
        return f"Office (docx): ошибка — {type(exc).__name__}: {exc}"


def office_xlsx_read(path: str) -> str:
    """Прочитать таблицу .xlsx (safe)."""
    if not _have("openpyxl"):
        return "Office: нет openpyxl — pip install openpyxl"
    try:
        import openpyxl
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        lines = []
        for sheet in wb.worksheets:
            lines.append(f"[{sheet.title}]")
            for row in sheet.iter_rows(max_row=100, values_only=True):
                vals = [str(v) if v is not None else "" for v in row]
                if any(v.strip() for v in vals):
                    lines.append("  " + " | ".join(vals))
        wb.close()
        text = "\n".join(lines)
        return f"Office (xlsx): {p}\n{text[:LIMIT_CHARS]}" + (
            "… (обрезано)" if len(text) > LIMIT_CHARS else "")
    except Exception as exc:
        return f"Office (xlsx): ошибка — {type(exc).__name__}: {exc}"


def office_xlsx_create(path: str, title: str = "", content: str = "") -> str:
    """Создать .xlsx (confirm)."""
    if not _have("openpyxl"):
        return "Office: нет openpyxl — pip install openpyxl"
    try:
        import openpyxl
        p = _resolve_path(path)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = str(title).strip()[:30] or "Sheet"
        for line in str(content or "").splitlines():
            if not line.strip():
                continue
            ws.append([c.strip() for c in line.split("|")])
        wb.save(p)
        return f"Office: таблица готова — {p}"
    except Exception as exc:
        return f"Office (xlsx): ошибка — {type(exc).__name__}: {exc}"


def office_pptx_create(path: str, title: str = "", content: str = "") -> str:
    """Создать .pptx (confirm)."""
    if not _have("pptx"):
        return "Office: нет python-pptx — pip install python-pptx"
    try:
        from pptx import Presentation
        p = _resolve_path(path)
        prs = Presentation()
        if title:
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            slide.shapes.title.text = str(title).strip()[:120]
        for para in str(content or "").splitlines():
            if para.strip():
                slide = prs.slides.add_slide(prs.slide_layouts[1])
                slide.shapes.title.text = para.strip()[:120]
        prs.save(p)
        return f"Office: презентация готова — {p}"
    except Exception as exc:
        return f"Office (pptx): ошибка — {type(exc).__name__}: {exc}"


def office_pdf_read(path: str) -> str:
    """Прочитать текст PDF (safe, лимит страниц)."""
    if not _have("pypdf"):
        return "Office: нет pypdf — pip install pypdf"
    try:
        from pypdf import PdfReader
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        reader = PdfReader(p)
        n = min(len(reader.pages), LIMIT_PDF_PAGES)
        parts = []
        for i in range(n):
            try:
                parts.append(reader.pages[i].extract_text() or "")
            except Exception:
                parts.append("")
        text = "\n".join(parts).strip()
        suffix = (f"\n… (обрезано: {len(reader.pages)} страниц)"
                  if len(reader.pages) > LIMIT_PDF_PAGES else "")
        return f"Office (pdf): {p} ({len(reader.pages)} стр.)\n{text[:LIMIT_CHARS]}{suffix}"
    except Exception as exc:
        return f"Office (pdf): ошибка — {type(exc).__name__}: {exc}"


register(Action(
    name="office_status",
    description="Проверить доступность офис-действий Ноя (Word/Excel/PowerPoint/PDF).",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=office_status,
))

register(Action(
    name="office_docx_read",
    description="Прочитать текст Word-документа (.docx).",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string", "description": "Путь к .docx."}},
        "required": ["path"],
    },
    risk="safe",
    func=office_docx_read,
))

register(Action(
    name="office_docx_create",
    description="Создать Word-документ (.docx) (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к .docx (или имя в data/office/)."},
            "title": {"type": "string", "description": "Заголовок."},
            "content": {"type": "string", "description": "Текст построчно."},
        },
        "required": ["path"],
    },
    risk="confirm",
    func=office_docx_create,
    details_fn=lambda a: [f"Файл: {a.get('path')}",
                          f"Заголовок: {a.get('title', '')}",
                          f"Текст: {str(a.get('content', ''))[:200]}"],
))

register(Action(
    name="office_xlsx_read",
    description="Прочитать таблицу Excel (.xlsx).",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string", "description": "Путь к .xlsx."}},
        "required": ["path"],
    },
    risk="safe",
    func=office_xlsx_read,
))

register(Action(
    name="office_xlsx_create",
    description="Создать таблицу Excel (.xlsx) (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к .xlsx (или имя в data/office/)."},
            "title": {"type": "string", "description": "Имя страницы."},
            "content": {"type": "string", "description": "Строки через | (по строкам)."},
        },
        "required": ["path"],
    },
    risk="confirm",
    func=office_xlsx_create,
    details_fn=lambda a: [f"Файл: {a.get('path')}",
                          f"Страница: {a.get('title', '')}",
                          f"Данные: {str(a.get('content', ''))[:200]}"],
))

register(Action(
    name="office_pptx_create",
    description="Создать презентацию PowerPoint (.pptx) (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Путь к .pptx (или имя в data/office/)."},
            "title": {"type": "string", "description": "Заголовок (первая слайд-туза)."},
            "content": {"type": "string", "description": "Текст построчно (по слайдам)."},
        },
        "required": ["path"],
    },
    risk="confirm",
    func=office_pptx_create,
    details_fn=lambda a: [f"Файл: {a.get('path')}",
                          f"Слайды: {str(a.get('content', '')).count(chr(10)) + 1}"],
))

register(Action(
    name="office_pdf_read",
    description="Прочитать текст PDF (с лимитом страниц).",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string", "description": "Путь к PDF."}},
        "required": ["path"],
    },
    risk="safe",
    func=office_pdf_read,
))
