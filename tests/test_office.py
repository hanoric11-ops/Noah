"""Тесты офис-действий Ноя (Word/Excel/PowerPoint/PDF).

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- office_status показывает доступность библиотек;
- docx create + read;
- xlsx create + read;
- pptx create;
- pdf read (создаём PDF через pypdf-writer минимально);
- честный пропуск без библиотек (честный отчёт, не падение).
"""
import os
import sys
import types

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402


def test_office_actions_registered():
    assert "office" in A.REGISTRY, "не зарегистрировано office"


def test_office_risk_levels():
    for act in ("status", "docx_read", "xlsx_read", "pdf_read"):
        assert A.REGISTRY["office"].risk_for({"action": act}) == "safe", act
    for act in ("docx_create", "xlsx_create", "pptx_create"):
        assert A.REGISTRY["office"].risk_for({"action": act}) == "confirm", act


def test_office_status(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office", {"action": "status"})
    assert "Office-действия" in out
    # библиотеки установлены в test-venv — показываются как ✅/❌
    assert "docx" in out or "python-docx" in out


def test_docx_create_and_read(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office", {"action": "docx_create", "path": "тест.docx", "title": "Заголовок",
                                   "content": "Первый параграф\nВторой"})
    assert "готов" in out
    p = os.path.join(str(tmp_path), "office", "тест.docx")
    assert os.path.isfile(p)
    out = execute("office", {"action": "docx_read", "path": p})
    assert "Заголовок" in out and "Первый параграф" in out


def test_xlsx_create_and_read(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office", {"action": "xlsx_create", "path": "таблица.xlsx", "title": "Счет",
                                         "content": "Менеджер|Сумма\nАня|100\nБорис|250"})
    assert "готова" in out
    p = os.path.join(str(tmp_path), "office", "таблица.xlsx")
    assert os.path.isfile(p)
    out = execute("office", {"action": "xlsx_read", "path": p})
    assert "Аня" in out and "100" in out


def test_pptx_create(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office", {"action": "pptx_create", "path": "презентация.pptx", "title": "Слайд 1",
                                         "content": "Заголовок\nПодзаголовок"})
    assert "готова" in out
    assert os.path.isfile(os.path.join(str(tmp_path), "office", "презентация.pptx"))


def test_pdf_read(tmp_path):
    """Создаём PDF через pypdf — проверяем чтение."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    # минимальный PDF с текстом — через reportlab нет, pypdf не пишет текст.
    # Создаём через pypdf's PdfWriter (пустой) и проверяем корректный отчёт
    # о чтении (без паники).
    import pypdf
    os.makedirs(os.path.join(str(tmp_path), "office"), exist_ok=True)
    p = os.path.join(str(tmp_path), "office", "test.pdf")
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(p, "wb") as f:
        writer.write(f)
    out = execute("office", {"action": "pdf_read", "path": p})
    assert "Office (pdf)" in out


def test_office_missing_file_is_honest(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("office", {"action": "docx_read", "path": "нет_таки.docx"})
    assert "не найден" in out
    out = execute("office", {"action": "pdf_read", "path": "нет_таки.pdf"})
    assert "не найден" in out


def test_office_without_libs_skips_honestly(tmp_path, monkeypatch):
    """Без библиотек — честный пропуск с инструкцией."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    import noah.actions.office as off
    monkeypatch.setattr(off, "_have", lambda m: False)
    out = execute("office", {"action": "docx_read", "path": "x.docx"})
    assert "pip install" in out
    out = execute("office", {"action": "status"})
    assert "отсутствуют" in out


def test_xlsx_preview_stops_reading_after_output_budget(tmp_path, monkeypatch):
    import pytest

    from noah.actions import office

    openpyxl = pytest.importorskip('openpyxl')
    book = openpyxl.Workbook()
    book.active.title = 'Отчёт'
    book.active.append(['Кириллица' * 20])
    later = book.create_sheet('Не читать')
    later.append(['later'])
    path = tmp_path / 'report.xlsx'
    book.save(path)
    book.close()

    opened = openpyxl.load_workbook(path, read_only=True, data_only=True)
    monkeypatch.setattr(openpyxl, 'load_workbook', lambda *_args, **_kwargs: opened)
    monkeypatch.setattr(office, 'LIMIT_CHARS', 25)
    monkeypatch.setattr(opened.worksheets[1], 'iter_rows', lambda **_: pytest.fail('read beyond budget'))
    preview = office.office_xlsx_read(str(path))
    assert preview.split('\n', 1)[1] == ('[Отчёт]\n  ' + 'Кириллица' * 20)[:25] + '… (обрезано)'
    assert opened._archive.fp is None


def test_pdf_preview_stops_extracting_pages_and_closes_file(tmp_path, monkeypatch):
    import pytest

    from noah.actions import office

    pypdf = pytest.importorskip('pypdf')
    path = tmp_path / 'report.pdf'
    path.touch()
    streams = []

    class FirstPage:
        def extract_text(self):
            return 'A' * 100

    class LaterPage:
        def extract_text(self):
            pytest.fail('extracted a page beyond the preview budget')

    def reader(stream):
        streams.append(stream)
        return types.SimpleNamespace(pages=[FirstPage(), LaterPage()])

    monkeypatch.setattr(pypdf, 'PdfReader', reader)
    monkeypatch.setattr(office, 'LIMIT_CHARS', 20)
    assert office.office_pdf_read(str(path)).endswith(' (2 стр.)\n' + 'A' * 20 + '\n… (обрезано)')
    assert streams[0].closed
