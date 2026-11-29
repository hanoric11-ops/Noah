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


# ---------------------------------------------------------------- единый фасад `office` (v0.34.0)
# Оптимизация количества: офисные операции объединены в ОДНО действие `office`
# (ранее — 7 отдельных). Под-действия: status / docx_read / docx_create /
# xlsx_read / xlsx_create / pptx_create / pdf_read.

def office(action: str = "status", path: str = "", title: str = "", content: str = "") -> str:
    """Единый фасад офис-действий. read — safe, create — confirm."""
    a = str(action or "status").strip().lower()
    if a in ("status", "office_status"):
        return office_status()
    if a in ("docx_read", "office_docx_read"):
        return office_docx_read(path)
    if a in ("docx_create", "office_docx_create"):
        return office_docx_create(path, title=title, content=content)
    if a in ("xlsx_read", "office_xlsx_read"):
        return office_xlsx_read(path)
    if a in ("xlsx_create", "office_xlsx_create"):
        return office_xlsx_create(path, title=title, content=content)
    if a in ("pptx_create", "office_pptx_create"):
        return office_pptx_create(path, title=title, content=content)
    if a in ("pdf_read", "office_pdf_read"):
        return office_pdf_read(path)
    return (f"Office: неизвестное под-действие «{a}». "
            "Доступны: status, docx_read, docx_create, xlsx_read, "
            "xlsx_create, pptx_create, pdf_read.")


def _office_risk(a: dict) -> str:
    """create-поддействия требуют подтверждения."""
    return "confirm" if str(a.get("action", "")).strip().lower().endswith("_create") else "safe"


register(Action(
    name="office",
    description="Office: статус, Word/Excel/PowerPoint/PDF. Под-действия: "
                "status, docx_read/create, xlsx_read/create, pptx_create, pdf_read.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "Под-действие office.", "default": "status"},
            "path": {"type": "string", "description": "Путь к файлу."},
            "title": {"type": "string", "description": "Заголовок/имя страницы."},
            "content": {"type": "string", "description": "Текст/данные."},
        },
        "required": [],
    },
    risk=_office_risk,
    func=office,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'status')}",
                          f"Файл: {a.get('path', '')}"],
))
