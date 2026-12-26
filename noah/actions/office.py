"""Office-действия Ноя (Work with office files: Word/Excel/PowerPoint/PDF).

Полноценная локальная работа с офисными файлами из действий Ноя — без внешней программы:
- Word (.docx) — чтение, создание, редактирование (замена текста и добавление абзацев) через python-docx;
- Excel (.xlsx) — чтение, создание, редактирование (ячейки/листы/добавление строк) через openpyxl;
- PowerPoint (.pptx) — чтение слайдов, создание, редактирование/добавление слайдов через python-pptx;
- PDF (.pdf) — чтение (pypdf), создание UTF-8/кириллических PDF (fpdf2), объединение (pdf_merge) и разделение (pdf_split).

Библиотеки включены в requirements.txt и сборку; если на нестандартном окружении
чего-то нет — возвращается честная подсказка.

Риски:
- status / docx_read / xlsx_read / pptx_read / pdf_read — safe;
- *_create / *_edit / pdf_merge / pdf_split — confirm.
"""
from __future__ import annotations

import json
import math
import re
import os
import stat
import tempfile
from threading import Lock
from collections.abc import Callable
from typing import BinaryIO
from pathlib import Path

from noah.actions.registry import Action, register
from noah.paths import app_data_dir

LIMIT_PDF_PAGES = 200
LIMIT_CHARS = 20000
_OFFICE_PUBLISH_LOCK = Lock()


def _office_revision(path: str | Path) -> tuple[int, int, int, int, int]:
    info = Path(path).lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("для редактирования нужен обычный файл, не ссылка")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _save_office_file(path: str, write: Callable[[BinaryIO], object], *,
                      original: tuple[int, int, int, int, int] | None = None,
                      create_only: bool = False) -> None:
    """Serialize beside the destination, then replace only on success."""
    target = Path(path)
    if target.is_symlink():
        raise ValueError("нельзя сохранять документ поверх символической ссылки")
    try:
        mode = stat.S_IMODE(target.stat().st_mode) & 0o777
    except FileNotFoundError:
        mode = None
    with tempfile.NamedTemporaryFile(mode="w+b", prefix=".noah-office-", suffix=".tmp",
                                     dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()  # Windows needs the handle closed before replace.
            if mode is not None and os.name != "nt":
                temporary.chmod(mode)
            with _OFFICE_PUBLISH_LOCK:
                if original is not None:
                    try:
                        current = _office_revision(target)
                    except (FileNotFoundError, ValueError):
                        current = None
                    if current != original:
                        raise ValueError("файл изменился после открытия; повторите редактирование с актуальной версией")
                if create_only:
                    os.link(temporary, target)  # publish atomically without overwriting
                else:
                    os.replace(temporary, target)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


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
        "fpdf2": _have("fpdf"),
    }


def _unicode_ttf_candidates() -> list[str]:
    """Список доступных TrueType шрифтов с поддержкой кириллицы/Unicode."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    win_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    candidates.extend([
        os.path.join(win_root, "Fonts", "arial.ttf"),
        os.path.join(win_root, "Fonts", "segoeui.ttf"),
        os.path.join(win_root, "Fonts", "calibri.ttf"),
        os.path.join(win_root, "Fonts", "tahoma.ttf"),
        os.path.join(win_root, "Fonts", "verdana.ttf"),
        os.path.join(win_root, "Fonts", "times.ttf"),
    ])
    return [c for c in candidates if c and os.path.isfile(c)]


def _find_unicode_ttf() -> str | None:
    """Найти системный TrueType шрифт с поддержкой кириллицы/Unicode."""
    cands = _unicode_ttf_candidates()
    return cands[0] if cands else None


def _parse_extra(extra: str | dict | None) -> dict:
    if isinstance(extra, dict):
        return dict(extra)
    raw = str(extra or "").strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {"raw": raw}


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
    """Прочитать текст и таблицы .docx (safe)."""
    if not _have("docx"):
        return "Office: нет python-docx — pip install python-docx"
    try:
        from docx import Document
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        doc = Document(p)
        parts = [para.text for para in doc.paragraphs if para.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                vals = [c.text.strip() for c in row.cells]
                if any(vals):
                    parts.append(" | ".join(vals))
        text = "\n".join(parts)
        return f"Office (docx): {p}\n{text[:LIMIT_CHARS]}" + (
            "… (обрезано)" if len(text) > LIMIT_CHARS else "")
    except Exception as exc:
        return f"Office (docx): ошибка — {type(exc).__name__}: {exc}"


def office_docx_create(path: str, title: str = "", content: str = "") -> str:
    """Создать .docx (confirm)."""
    if not _have("docx"):
        return "Office: нет python-docx — pip install python-docx"
    import re
    try:
        from docx import Document
        p = _resolve_path(path)
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        doc = Document()
        def _clean_xml(s: str) -> str:
            return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(s))

        if title:
            doc.add_heading(_clean_xml(title).strip()[:200], level=1)
        for para in str(content or "").splitlines():
            t = _clean_xml(para).strip()
            if t:
                doc.add_paragraph(t)
        _save_office_file(p, doc.save)
        return f"Office: документ готов — {p}"
    except Exception as exc:
        return f"Office (docx): ошибка — {type(exc).__name__}: {exc}"


def _replace_docx_paragraph(paragraph, source: str, replacement: str) -> bool:
    """Replace across adjacent text runs without flattening the paragraph."""
    from bisect import bisect_right
    from docx.oxml.ns import qn
    from docx.text.run import Run

    changed = False
    group = []

    def replace_group() -> None:
        nonlocal changed
        text_parts = [run.text for run in group]
        text = "".join(text_parts)
        if source not in text:
            return
        offsets = [0]
        for part in text_parts:
            offsets.append(offsets[-1] + len(part))
        matches = []
        start = text.find(source)
        while start != -1:
            matches.append(start)
            start = text.find(source, start + len(source))
        for start in reversed(matches):
            end = start + len(source) - 1
            first = bisect_right(offsets, start) - 1
            last = bisect_right(offsets, end) - 1
            left = group[first].text[:start - offsets[first]]
            right = group[last].text[end - offsets[last] + 1:]
            if first == last:
                group[first].text = left + replacement + right
            else:
                group[first].text = left + replacement
                for run in group[first + 1:last]:
                    run.text = ""
                group[last].text = right
        changed = True

    run_tag = qn("w:r")
    text_tags = {qn("w:rPr"), qn("w:t")}
    for node in paragraph._p:
        if node.tag == run_tag and all(child.tag in text_tags for child in node):
            run = Run(node, paragraph)
            if run.text:
                group.append(run)
        else:
            # Never match across a hyperlink, drawing, field, or other non-text content.
            replace_group()
            group.clear()
    replace_group()
    return changed


def office_docx_edit(
    path: str,
    append: str = "",
    replace_from: str = "",
    replace_to: str = "",
    title: str = "",
) -> str:
    """Отредактировать существующий .docx: поиск/замена текста и/или добавление абзацев (confirm)."""
    if not _have("docx"):
        return "Office: нет python-docx — pip install python-docx"
    try:
        from docx import Document
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        original = _office_revision(p)
        doc = Document(p)
        replaced = 0
        src = str(replace_from or "")
        dst = str(replace_to or "")
        if src and src != dst:
            def replace_container(container) -> int:
                count = sum(_replace_docx_paragraph(p, src, dst) for p in container.paragraphs)
                seen_cells = set()
                for table in container.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            if cell._tc not in seen_cells:
                                seen_cells.add(cell._tc)
                                count += replace_container(cell)
                return count

            replaced = replace_container(doc)
            for section in doc.sections:
                for kind in ("header", "first_page_header", "even_page_header",
                             "footer", "first_page_footer", "even_page_footer"):
                    container = getattr(section, kind)
                    # Accessing paragraphs of a linked part can create a part
                    # or revisit a header inherited from an earlier section.
                    if not container.is_linked_to_previous:
                        replaced += replace_container(container)
        added = 0
        heading = str(title or "").strip()
        if heading:
            doc.add_heading(heading[:200], level=2)
            added += 1
        for line in str(append or "").splitlines():
            if line.strip():
                doc.add_paragraph(line.strip())
                added += 1
        if not replaced and not added:
            return "Office: нет подходящего текста или новых абзацев; документ не изменён."
        _save_office_file(p, doc.save, original=original)
        return (
            f"Office: документ .docx обновлён — {p} "
            f"(заменено блоков: {replaced}, добавлено абзацев: {added})."
        )
    except Exception as exc:
        return f"Office (docx_edit): ошибка — {type(exc).__name__}: {exc}"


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
        lines: list[str] = []
        remaining = LIMIT_CHARS

        def append(line: str) -> bool:
            nonlocal remaining
            if lines:
                line = "\n" + line
            lines.append(line[:remaining])
            if len(line) > remaining:
                return False
            remaining -= len(line)
            return True

        truncated = False
        try:
            for sheet in wb.worksheets:
                if not append(f"[{sheet.title}]"):
                    truncated = True
                    break
                for row in sheet.iter_rows(max_row=200, values_only=True):
                    vals = [str(v) if v is not None else "" for v in row]
                    if any(v.strip() for v in vals) and not append("  " + " | ".join(vals)):
                        truncated = True
                        break
                if truncated:
                    break
        finally:
            wb.close()
        return f"Office (xlsx): {p}\n" + "".join(lines) + ("… (обрезано)" if truncated else "")
    except Exception as exc:
        return f"Office (xlsx): ошибка — {type(exc).__name__}: {exc}"


def office_xlsx_create(path: str, title: str = "", content: str = "") -> str:
    """Создать .xlsx (confirm)."""
    if not _have("openpyxl"):
        return "Office: нет openpyxl — pip install openpyxl"
    try:
        import openpyxl
        p = _resolve_path(path)
        if Path(p).suffix.lower() == ".xlsm":
            return "Office: создание книги Excel поддерживается в формате .xlsx; для .xlsm используйте существующий файл."
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = str(title).strip()[:30] or "Sheet"
        for line in str(content or "").splitlines():
            if not line.strip():
                continue
            ws.append([c.strip() for c in line.split("|")])
        _save_office_file(p, wb.save)
        return f"Office: таблица готова — {p}"
    except Exception as exc:
        return f"Office (xlsx): ошибка — {type(exc).__name__}: {exc}"


def _xlsx_cell_value(value: str) -> object:
    text = str(value).strip()
    if re.fullmatch(r"[+-]?[0-9]+", text):
        digits = text.lstrip("+-")
        # Excel rounds long numbers; leading zeros and long IDs are text.
        if len(digits) > 15 or (len(digits) > 1 and digits.startswith("0")):
            return value
        return int(text)
    try:
        number = float(text)
    except (TypeError, ValueError):
        return value
    return number if math.isfinite(number) else value


def office_xlsx_edit(
    path: str,
    sheet: str = "",
    cell: str = "",
    value: str = "",
    append_rows: str = "",
) -> str:
    """Редактировать .xlsx: изменить ячейки и/или добавить строки (confirm)."""
    if not _have("openpyxl"):
        return "Office: нет openpyxl — pip install openpyxl"
    try:
        import openpyxl
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        coordinate = str(cell or "").strip().upper()
        lines = [line for line in str(append_rows or "").splitlines() if line.strip()]
        if not coordinate and not lines:
            return "Office: укажите ячейку или строки; таблица не изменена."
        if coordinate:
            match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", coordinate)
            if (match is None or int(match[2]) > 1_048_576
                    or openpyxl.utils.column_index_from_string(match[1]) > 16_384):
                return "Office: недопустимый адрес ячейки Excel; таблица не изменена."
        macro_enabled = Path(p).suffix.lower() == ".xlsm"
        original = _office_revision(p)
        wb = openpyxl.load_workbook(p, keep_vba=macro_enabled)
        try:
            if sheet and sheet in wb.sheetnames:
                ws = wb[sheet]
            elif sheet:
                ws = wb.create_sheet(title=str(sheet).strip()[:30])
            else:
                ws = wb.active

            if coordinate:
                ws[coordinate] = _xlsx_cell_value(value)

            for line in lines:
                if ws.max_row >= 1_048_576 or line.count("|") >= 16_384:
                    return "Office: добавляемые строки выходят за границы Excel; таблица не изменена."
                ws.append([_xlsx_cell_value(raw.strip()) for raw in line.split("|")])

            _save_office_file(p, wb.save, original=original)
        finally:
            wb.close()
            if wb.vba_archive is not None:
                wb.vba_archive.close()
        return (
            f"Office: таблица .xlsx обновлена — {p} "
            f"(лист={ws.title}, ячеек={int(bool(coordinate))}, добавлено строк={len(lines)})."
        )
    except Exception as exc:
        return f"Office (xlsx_edit): ошибка — {type(exc).__name__}: {exc}"


def office_pptx_read(path: str) -> str:
    """Прочитать текст, заголовки и заметки презентации .pptx (safe)."""
    if not _have("pptx"):
        return "Office: нет python-pptx — pip install python-pptx"
    try:
        from pptx import Presentation
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        prs = Presentation(p)
        lines = []
        for idx, slide in enumerate(prs.slides, 1):
            lines.append(f"[Слайд {idx}]")
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = str(shape.text_frame.text or "").strip()
                    if txt:
                        lines.append("  " + txt.replace("\n", " / "))
            try:
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                    notes = slide.notes_slide.notes_text_frame.text.strip()
                    if notes:
                        lines.append(f"  [Заметки]: {notes}")
            except Exception:
                pass
        text = "\n".join(lines)
        return f"Office (pptx): {p} ({len(prs.slides)} слайдов)\n{text[:LIMIT_CHARS]}" + (
            "… (обрезано)" if len(text) > LIMIT_CHARS else "")
    except Exception as exc:
        return f"Office (pptx_read): ошибка — {type(exc).__name__}: {exc}"


def office_pptx_create(path: str, title: str = "", content: str = "") -> str:
    """Создать .pptx (confirm)."""
    if not _have("pptx"):
        return "Office: нет python-pptx — pip install python-pptx"
    try:
        from pptx import Presentation
        p = _resolve_path(path)
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        prs = Presentation()
        if title:
            slide = prs.slides.add_slide(prs.slide_layouts[0])
            if slide.shapes.title is not None:
                slide.shapes.title.text = str(title).strip()[:120]
        for block in str(content or "").splitlines():
            if block.strip():
                slide = prs.slides.add_slide(prs.slide_layouts[1])
                if "::" in block:
                    stitle, sbody = block.split("::", 1)
                else:
                    stitle, sbody = block, ""
                if slide.shapes.title is not None:
                    slide.shapes.title.text = stitle.strip()[:120]
                if sbody.strip() and len(slide.placeholders) > 1:
                    slide.placeholders[1].text = sbody.strip()[:1500]
        _save_office_file(p, prs.save)
        return f"Office: презентация готова — {p}"
    except Exception as exc:
        return f"Office (pptx): ошибка — {type(exc).__name__}: {exc}"


def office_pptx_edit(
    path: str,
    slide_index: int = 0,
    title: str = "",
    content: str = "",
    add_slide: bool = False,
) -> str:
    """Отредактировать слайд .pptx (1-based slide_index) или добавить новый слайд (confirm)."""
    if not _have("pptx"):
        return "Office: нет python-pptx — pip install python-pptx"
    try:
        from pptx import Presentation
        from pptx.enum.shapes import PP_PLACEHOLDER
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        original = _office_revision(p)
        prs = Presentation(p)
        idx = int(slide_index or 0)
        if not add_slide and (idx < 0 or idx > len(prs.slides)):
            return f"Office: слайд #{idx} не найден; презентация не изменена."
        title_text = str(title or "").strip()
        body_text = str(content or "").strip()
        if add_slide or idx == 0:
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            action_note = f"добавлен слайд #{len(prs.slides)}"
        else:
            if not title_text and not body_text:
                return "Office: укажите заголовок или текст; презентация не изменена."
            slide = prs.slides[idx - 1]
            action_note = f"обновлён слайд #{idx}"
        title_shape = slide.shapes.title
        if title_text and title_shape is None:
            return "Office: на слайде нет поля заголовка; презентация не изменена."
        if body_text:
            body_types = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.SUBTITLE}
            targets = [ph for ph in slide.placeholders
                       if ph.has_text_frame and ph.placeholder_format.type in body_types]
            if len(targets) != 1:
                return "Office: на слайде нет однозначного поля для текста; презентация не изменена."
            targets[0].text_frame.text = body_text[:2000]
        if title_text:
            title_shape.text = title_text[:120]
        _save_office_file(p, prs.save, original=original)
        return f"Office: презентация .pptx обновлена — {p} ({action_note})."
    except Exception as exc:
        return f"Office (pptx_edit): ошибка — {type(exc).__name__}: {exc}"


def office_pdf_read(path: str) -> str:
    """Прочитать текст PDF (safe, лимит страниц)."""
    if not _have("pypdf"):
        return "Office: нет pypdf — pip install pypdf"
    try:
        from pypdf import PdfReader
        p = _resolve_path(path)
        if not os.path.isfile(p):
            return f"Office: файл не найден — {p}"
        with open(p, "rb") as stream:
            reader = PdfReader(stream)
            total = len(reader.pages)
            parts: list[str] = []
            remaining = LIMIT_CHARS
            truncated = total > LIMIT_PDF_PAGES
            text_truncated = False
            for i in range(min(total, LIMIT_PDF_PAGES)):
                try:
                    page_text = reader.pages[i].extract_text() or ""
                except Exception:
                    continue
                if not page_text.strip():
                    continue
                chunk = "\n" + page_text if parts else page_text.lstrip()
                parts.append(chunk[:remaining])
                if len(chunk) > remaining:
                    text_truncated = True
                    break
                remaining -= len(chunk)
        text = "".join(parts).rstrip()
        suffix = (f"\n… (обрезано: {total} страниц)" if truncated else
                  "\n… (обрезано)" if text_truncated else "")
        return f"Office (pdf): {p} ({total} стр.)\n{text}{suffix}"
    except Exception as exc:
        return f"Office (pdf): ошибка — {type(exc).__name__}: {exc}"


def office_pdf_create(path: str, title: str = "", content: str = "") -> str:
    """Создать PDF с поддержкой UTF-8 / кириллицы (confirm)."""
    if not _have("fpdf"):
        return "Office: нет fpdf2 — pip install fpdf2"
    import re
    try:
        from fpdf import FPDF
        p = _resolve_path(path)
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()

        has_ttf = False
        font_name = "Helvetica"
        for ttf in _unicode_ttf_candidates():
            try:
                pdf.add_font("NoahUnicode", "", ttf)
                font_name = "NoahUnicode"
                has_ttf = True
                break
            except Exception:
                continue
        pdf.set_font(font_name, size=16 if title else 11)

        def _clean_line(s: str) -> str:
            # Убираем управляющие символы и не-BMP эмодзи, которые ломают/засоряют обычные TTF
            out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(s))
            if has_ttf:
                out = "".join(ch for ch in out if ord(ch) <= 0xFFFF)
                # Простая очистка парной markdown-разметки внутри текста
                out = re.sub(r"\*\*(.+?)\*\*", r"\1", out)
                out = re.sub(r"__(.+?)__", r"\1", out)
                out = re.sub(r"(?<!\*)\*([^\s*][^*]*?)\*(?!\*)", r"\1", out)
                return out
            return out.encode("latin-1", "replace").decode("latin-1")

        def _write_wrapped(txt: str, line_h: float = 6.5) -> None:
            safe = _clean_line(txt)
            if not safe:
                return
            pdf.set_x(pdf.l_margin)
            try:
                pdf.multi_cell(pdf.epw, line_h, safe)
            except Exception:
                # Защита от слишком длинного неразрывного токена или редкого глифа
                broken = re.sub(r"(\S{40})(?=\S)", r"\1 ", safe)
                pdf.set_x(pdf.l_margin)
                try:
                    pdf.multi_cell(pdf.epw, line_h, broken)
                except Exception:
                    ascii_safe = broken.encode("ascii", "replace").decode("ascii")
                    pdf.set_x(pdf.l_margin)
                    pdf.multi_cell(pdf.epw, line_h, ascii_safe or " ")

        if title:
            pdf.set_font(font_name, size=16)
            _write_wrapped(str(title).strip()[:200], line_h=9.0)
            pdf.ln(3)

        pdf.set_font(font_name, size=11)
        body = str(content or "").strip() or " "
        for line in body.splitlines():
            raw_ln = line.rstrip()
            if not raw_ln.strip():
                pdf.ln(4)
                continue
            stripped = raw_ln.strip()
            if stripped.startswith("### "):
                pdf.ln(2)
                pdf.set_font(font_name, size=12)
                _write_wrapped(stripped[4:].strip(), line_h=7.0)
                pdf.set_font(font_name, size=11)
            elif stripped.startswith("## "):
                pdf.ln(3)
                pdf.set_font(font_name, size=13)
                _write_wrapped(stripped[3:].strip(), line_h=7.5)
                pdf.set_font(font_name, size=11)
                pdf.ln(1)
            elif stripped.startswith("# "):
                pdf.ln(3)
                pdf.set_font(font_name, size=15)
                _write_wrapped(stripped[2:].strip(), line_h=8.5)
                pdf.set_font(font_name, size=11)
                pdf.ln(2)
            elif stripped.startswith(("- ", "* ")):
                _write_wrapped("• " + stripped[2:].strip(), line_h=6.5)
            else:
                _write_wrapped(raw_ln, line_h=6.5)
        _save_office_file(p, lambda stream: stream.write(pdf.output()))
        return f"Office: PDF создан — {p}"
    except Exception as exc:
        return f"Office (pdf_create): ошибка — {type(exc).__name__}: {exc}"


def office_pdf_merge(path: str, inputs: str = "") -> str:
    """Объединить несколько PDF-файлов в `path` (inputs через '|' или ',') (confirm)."""
    if not _have("pypdf"):
        return "Office: нет pypdf — pip install pypdf"
    try:
        from pypdf import PdfWriter
        out_p = _resolve_path(path)
        raw = str(inputs or "")
        raw_list = [item.strip() for item in raw.split("|" if "|" in raw else ",") if item.strip()]
        if len(raw_list) < 2:
            return "Office (pdf_merge): передайте минимум 2 входных PDF через ',' или '|'."
        sources = [_resolve_path(item) for item in raw_list]
        for src in sources:
            if not os.path.isfile(src):
                return f"Office (pdf_merge): входной файл не найден — {src}"
            if os.path.exists(out_p) and os.path.samefile(src, out_p):
                return "Office (pdf_merge): выходной файл совпадает с входным; файлы не изменены."
        Path(out_p).parent.mkdir(parents=True, exist_ok=True)
        writer = PdfWriter()
        try:
            for src in sources:
                writer.append(src)
            _save_office_file(out_p, writer.write)
        finally:
            writer.close()
        return f"Office: объединено {len(sources)} PDF в {out_p}"
    except Exception as exc:
        return f"Office (pdf_merge): ошибка — {type(exc).__name__}: {exc}"


def _parse_page_spec(spec: str, total_pages: int) -> list[int]:
    """Разобрать '1-3,5' в 0-based индексы страниц."""
    pages: dict[int, None] = {}
    for part in str(spec or "").split(","):
        tok = part.strip()
        if not tok:
            continue
        if "-" in tok:
            a_s, b_s = tok.split("-", 1)
            a, b = int(a_s.strip()), int(b_s.strip())
            # Intersect before iterating, even if the requested endpoint is huge.
            if a <= b:
                rng = range(max(1, a), min(b, total_pages) + 1)
            else:
                rng = range(min(a, total_pages), max(1, b) - 1, -1)
            for pno in rng:
                pages.setdefault(pno - 1, None)
        else:
            pno = int(tok)
            if 1 <= pno <= total_pages:
                pages.setdefault(pno - 1, None)
    return list(pages)


def office_pdf_split(path: str, pages: str = "1", out_path: str = "") -> str:
    """Извлечь указанные страницы (например '1-3,5') из PDF в новый файл (confirm)."""
    if not _have("pypdf"):
        return "Office: нет pypdf — pip install pypdf"
    try:
        from pypdf import PdfReader, PdfWriter
        src = _resolve_path(path)
        if not os.path.isfile(src):
            return f"Office: файл не найден — {src}"
        if out_path:
            dst = _resolve_path(out_path)
        else:
            sp = Path(src)
            dst = str(sp.with_name(f"{sp.stem}_pages.pdf"))
        if os.path.exists(dst) and os.path.samefile(src, dst):
            return "Office (pdf_split): выходной файл совпадает с входным; файл не изменён."
        with open(src, "rb") as stream:
            reader = PdfReader(stream)
            indices = _parse_page_spec(pages, len(reader.pages))
            if not indices:
                return f"Office (pdf_split): не выбрано ни одной корректной страницы из {len(reader.pages)}."
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            writer = PdfWriter()
            try:
                for idx in indices:
                    writer.add_page(reader.pages[idx])
                _save_office_file(dst, writer.write)
            finally:
                writer.close()
        return f"Office: извлечено {len(indices)} стр. из {src} → {dst}"
    except Exception as exc:
        return f"Office (pdf_split): ошибка — {type(exc).__name__}: {exc}"


def read_office(path: str, max_chars: int = LIMIT_CHARS) -> str:
    """Универсальное чтение офисного документа (.docx/.xlsx/.pptx/.pdf) для вложений чата."""
    p = _resolve_path(path)
    ext = Path(p).suffix.lower()
    if ext == ".docx":
        res = office_docx_read(p)
    elif ext in (".xlsx", ".xlsm"):
        res = office_xlsx_read(p)
    elif ext == ".pptx":
        res = office_pptx_read(p)
    elif ext == ".pdf":
        res = office_pdf_read(p)
    else:
        res = f"Office: формат «{ext}» не поддерживается для чтения."
    limit = max(200, int(max_chars or LIMIT_CHARS))
    return res[:limit]


# ---------------------------------------------------------------- единый фасад `office`

_SAFE_OFFICE_ACTIONS = frozenset({
    "status", "office_status",
    "docx_read", "office_docx_read",
    "xlsx_read", "office_xlsx_read",
    "pptx_read", "office_pptx_read",
    "pdf_read", "office_pdf_read",
})


def office(
    action: str = "status",
    path: str = "",
    title: str = "",
    content: str = "",
    extra: str = "",
) -> str:
    """Единый фасад офис-действий. *_read/status — safe, *_create/*_edit/merge/split — confirm."""
    a = str(action or "status").strip().lower()
    ex = _parse_extra(extra)
    if a in ("status", "office_status"):
        return office_status()
    if a in ("docx_read", "office_docx_read"):
        return office_docx_read(path)
    if a in ("docx_create", "office_docx_create"):
        return office_docx_create(path, title=title, content=content)
    if a in ("docx_edit", "office_docx_edit"):
        return office_docx_edit(
            path,
            append=str(ex.get("append") if "append" in ex else content),
            replace_from=str(ex.get("replace_from") or ""),
            replace_to=str(ex.get("replace_to") or ""),
            title=title,
        )
    if a in ("xlsx_read", "office_xlsx_read"):
        return office_xlsx_read(path)
    if a in ("xlsx_create", "office_xlsx_create"):
        return office_xlsx_create(path, title=title, content=content)
    if a in ("xlsx_edit", "office_xlsx_edit"):
        return office_xlsx_edit(
            path,
            sheet=str(ex.get("sheet") or title),
            cell=str(ex.get("cell") or ""),
            value=str(ex.get("value") or ""),
            append_rows=str(ex.get("append_rows") if "append_rows" in ex else content),
        )
    if a in ("pptx_read", "office_pptx_read"):
        return office_pptx_read(path)
    if a in ("pptx_create", "office_pptx_create"):
        return office_pptx_create(path, title=title, content=content)
    if a in ("pptx_edit", "office_pptx_edit"):
        return office_pptx_edit(
            path,
            slide_index=int(ex.get("slide_index") or 0),
            title=title,
            content=content,
            add_slide=bool(ex.get("add_slide", False)),
        )
    if a in ("pdf_read", "office_pdf_read"):
        return office_pdf_read(path)
    if a in ("pdf_create", "office_pdf_create"):
        return office_pdf_create(path, title=title, content=content)
    if a in ("pdf_merge", "office_pdf_merge"):
        return office_pdf_merge(path, inputs=str(ex.get("inputs") or content))
    if a in ("pdf_split", "office_pdf_split"):
        return office_pdf_split(
            path,
            pages=str(ex.get("pages") or content or "1"),
            out_path=str(ex.get("out_path") or title),
        )
    return (
        f"Office: неизвестное под-действие «{a}». "
        "Доступны: status, docx_read/create/edit, xlsx_read/create/edit, "
        "pptx_read/create/edit, pdf_read/create/merge/split."
    )


def _office_risk(a: dict) -> str:
    act = str(a.get("action", "status") or "status").strip().lower()
    return "safe" if act in _SAFE_OFFICE_ACTIONS else "confirm"


register(Action(
    name="office",
    description="Office: статус, Word/Excel/PowerPoint/PDF (чтение, создание, редактирование, склейка и нарезка PDF). "
                "Под-действия: status, docx_read/create/edit, xlsx_read/create/edit, pptx_read/create/edit, pdf_read/create/merge/split.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "Под-действие office.", "default": "status"},
            "path": {"type": "string", "description": "Путь к файлу."},
            "title": {"type": "string", "description": "Заголовок/имя листа/выходной путь."},
            "content": {"type": "string", "description": "Текст/данные/список PDF/страницы."},
            "extra": {"type": "string", "description": "JSON-параметры для edit/merge/split (sheet, cell, value, replace_from/to, slide_index, add_slide, pages, out_path)."},
        },
        "required": [],
    },
    risk=_office_risk,
    func=office,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'status')}",
                          f"Файл: {a.get('path', '')}"],
))
