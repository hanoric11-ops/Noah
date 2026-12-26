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


def test_xlsx_failed_edit_preserves_original_and_cleans_temporary_file(tmp_path, monkeypatch):
    import pytest

    from noah.actions import office

    openpyxl = pytest.importorskip('openpyxl')
    path = tmp_path / 'budget.xlsx'
    wb = openpyxl.Workbook()
    wb.active['A1'] = 10
    wb.save(path)
    wb.close()
    original = path.read_bytes()

    def broken_save(_workbook, stream):
        stream.write(b'incomplete ZIP')
        raise OSError('simulated storage failure')

    with monkeypatch.context() as patch:
        patch.setattr(openpyxl.Workbook, 'save', broken_save)
        assert 'ошибка' in office.office_xlsx_edit(str(path), cell='A1', value='20')
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    assert 'обновлена' in office.office_xlsx_edit(str(path), cell='A1', value='20')
    reopened = openpyxl.load_workbook(path)
    try:
        assert reopened.active['A1'].value == 20
    finally:
        reopened.close()


def test_failed_office_replace_preserves_destination(tmp_path, monkeypatch):
    import pytest

    from noah.actions import office

    path = tmp_path / 'document.docx'
    path.write_bytes(b'original')

    def locked(_source, _target):
        raise PermissionError('destination is open')

    monkeypatch.setattr(office.os, 'replace', locked)
    with pytest.raises(PermissionError):
        office._save_office_file(str(path), lambda stream: stream.write(b'replacement'))
    assert path.read_bytes() == b'original'
    assert list(tmp_path.iterdir()) == [path]


def test_pdf_merge_and_split_reopen_after_atomic_write(tmp_path):
    import pytest

    from noah.actions import office

    pypdf = pytest.importorskip('pypdf')
    inputs = [tmp_path / name for name in ('first.pdf', 'second.pdf')]
    for index, file in enumerate(inputs):
        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=100 + index, height=100)
        writer.write(file)
        writer.close()
    merged, split = tmp_path / 'merged.pdf', tmp_path / 'split.pdf'
    assert 'объединено 2' in office.office_pdf_merge(str(merged), '|'.join(map(str, inputs)))
    assert 'извлечено 1' in office.office_pdf_split(str(merged), '2', str(split))
    assert len(pypdf.PdfReader(merged).pages) == 2
    assert pypdf.PdfReader(split).pages[0].mediabox.width == 101


def test_word_and_powerpoint_roundtrip_after_atomic_edits(tmp_path):
    import pytest

    from noah.actions import office

    docx = pytest.importorskip('docx')
    pptx = pytest.importorskip('pptx')
    doc, slides = tmp_path / 'report.docx', tmp_path / 'review.pptx'
    assert 'готов' in office.office_docx_create(str(doc), content='Исходный текст')
    assert 'обновлён' in office.office_docx_edit(str(doc), replace_from='Исходный', replace_to='Новый')
    assert any(p.text == 'Новый текст' for p in docx.Document(doc).paragraphs)
    assert 'готова' in office.office_pptx_create(str(slides), title='Первый слайд')
    assert 'обновлена' in office.office_pptx_edit(str(slides), title='Второй слайд', add_slide=True)
    assert pptx.Presentation(slides).slides[-1].shapes.title.text == 'Второй слайд'


def test_word_replacement_preserves_runs_and_table_paragraphs(tmp_path):
    import pytest

    from noah.actions import office

    docx = pytest.importorskip('docx')
    path = tmp_path / 'formatted.docx'
    document = docx.Document()
    paragraph = document.add_paragraph()
    paragraph.add_run('До ').underline = True
    paragraph.add_run('ста').bold = True
    paragraph.add_run('рое после').italic = True
    cell = document.add_table(rows=1, cols=1).cell(0, 0)
    cell.paragraphs[0].add_run('старое').bold = True
    cell.add_paragraph('Отдельный абзац')
    document.save(path)

    assert 'обновлён' in office.office_docx_edit(str(path), replace_from='старое', replace_to='новое')
    updated = docx.Document(path)
    runs = updated.paragraphs[0].runs
    assert [(r.text, r.underline, r.bold, r.italic) for r in runs] == [
        ('До ', True, None, None), ('новое', None, True, None), (' после', None, None, True),
    ]
    paragraphs = updated.tables[0].cell(0, 0).paragraphs
    assert [p.text for p in paragraphs] == ['новое', 'Отдельный абзац']
    assert paragraphs[0].runs[0].bold


def test_xlsm_edit_preserves_vba_project_without_running_it(tmp_path):
    from zipfile import ZipFile

    import pytest

    from noah.actions import office

    openpyxl = pytest.importorskip('openpyxl')
    workbook = openpyxl.Workbook()
    xlsx, xlsm = tmp_path / 'base.xlsx', tmp_path / 'macro.xlsm'
    workbook.save(xlsx)
    workbook.close()
    project = b'opaque VBA fixture; not executable'
    with ZipFile(xlsx) as source, ZipFile(xlsm, 'w') as output:
        for name in source.namelist():
            data = source.read(name)
            if name == '[Content_Types].xml':
                data = data.replace(b'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml',
                                    b'application/vnd.ms-excel.sheet.macroEnabled.main+xml')
                data = data.replace(b'</Types>', b'<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/></Types>')
            output.writestr(name, data)
        output.writestr('xl/vbaProject.bin', project)

    assert 'обновлена' in office.office_xlsx_edit(str(xlsm), cell='A1', value='42')
    with ZipFile(xlsm) as result:
        assert result.read('xl/vbaProject.bin') == project
        assert b'macroEnabled.main+xml' in result.read('[Content_Types].xml')
    updated = openpyxl.load_workbook(xlsm)
    try:
        assert updated.active['A1'].value == 42
    finally:
        updated.close()
    assert 'существующий файл' in office.office_xlsx_create(str(xlsm))
    with ZipFile(xlsm) as result:
        assert result.read('xl/vbaProject.bin') == project


def test_word_edit_does_not_overwrite_newer_version(tmp_path, monkeypatch):
    import pytest

    from noah.actions import office

    docx = pytest.importorskip('docx')
    from docx.document import Document

    path = tmp_path / 'report.docx'
    original = docx.Document()
    original.add_paragraph('Original')
    original.save(path)
    concurrent = docx.Document()
    concurrent.add_paragraph('Newer edit from Word')
    save = Document.save

    def save_with_concurrent_write(document, target):
        save(document, target)
        save(concurrent, path)

    monkeypatch.setattr(Document, 'save', save_with_concurrent_write)
    result = office.office_docx_edit(str(path), append='Noah edit')
    assert 'файл изменился после открытия' in result
    assert [p.text for p in docx.Document(path).paragraphs] == ['Newer edit from Word']
    assert list(tmp_path.iterdir()) == [path]


def test_pdf_page_ranges_are_clipped_and_keep_requested_order():
    from noah.actions.office import _parse_page_spec

    assert _parse_page_spec('2,1000000000000-1,1-1000000000000,2', 3) == [1, 2, 0]
    assert _parse_page_spec('1000000000000-999999999999,8-9', 3) == []
    assert _parse_page_spec('1-1000000000000', 0) == []


def test_powerpoint_edits_decline_invalid_targets_without_modifying_document(tmp_path):
    import pytest
    pptx = pytest.importorskip('pptx')
    from pptx.util import Inches
    from noah.actions import office

    path = tmp_path / 'custom.pptx'
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # title only
    slide.shapes.title.text = 'Original title'
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(3), Inches(1)).text = 'Do not overwrite'
    prs.save(path)
    original = path.read_bytes()
    assert 'не найден' in office.office_pptx_edit(str(path), slide_index=99, title='Wrong slide')
    assert 'не найден' in office.office_pptx_edit(str(path), slide_index=-1, title='Wrong slide')
    assert 'не изменена' in office.office_pptx_edit(str(path), slide_index=1)
    assert 'не изменена' in office.office_pptx_edit(str(path), slide_index=1, title='New', content='Body')
    assert path.read_bytes() == original
    assert 'обновлена' in office.office_pptx_edit(str(path), slide_index=1, title='New')
    updated = pptx.Presentation(path)
    assert len(updated.slides) == 1
    assert updated.slides[0].shapes.title.text == 'New'
    assert updated.slides[0].shapes[-1].text == 'Do not overwrite'
    assert 'добавлен' in office.office_pptx_edit(str(path), add_slide=True, title='Second', content='Body')
    assert pptx.Presentation(path).slides[1].placeholders[1].text == 'Body'


def test_excel_edit_preserves_identifier_text_and_refuses_invalid_coordinates(tmp_path):
    import pytest
    openpyxl = pytest.importorskip('openpyxl')
    from noah.actions import office

    path = tmp_path / 'identifiers.xlsx'
    assert 'готова' in office.office_xlsx_create(str(path), content='initial')
    original = path.read_bytes()
    for cell in ('XFE1', 'A1048577', 'A1:B2'):
        assert 'недопустимый адрес' in office.office_xlsx_edit(str(path), cell=cell, value='42', append_rows='extra')
        assert path.read_bytes() == original
    assert 'не изменена' in office.office_xlsx_edit(str(path), sheet='Unrequested sheet')
    assert path.read_bytes() == original
    assert 'обновлена' in office.office_xlsx_edit(
        str(path), cell='A1', value='00123', append_rows='1234567890123456|NaN|1e999|42|2.5|=D2+E2',
    )
    workbook = openpyxl.load_workbook(path)
    try:
        assert workbook.active['A1'].value == '00123'
        assert [cell.value for cell in workbook.active[2]][:6] == ['1234567890123456', 'NaN', '1e999', 42, 2.5, '=D2+E2']
    finally:
        workbook.close()


def test_pdf_merge_accepts_commas_in_paths_and_never_replaces_input(tmp_path):
    import pytest
    from noah.actions import office
    pypdf = pytest.importorskip('pypdf')

    first, second = tmp_path / 'Report, July.pdf', tmp_path / 'Report, August.pdf'
    for path, width in ((first, 100), (second, 200)):
        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=width, height=150)
        writer.write(path)
        writer.close()
    sources = f'{first}|{second}'
    original = first.read_bytes()
    alias = tmp_path / 'same-input.pdf'
    os.link(first, alias)
    for destination in (first, alias):
        assert 'совпадает' in office.office_pdf_merge(str(destination), sources)
        assert 'совпадает' in office.office_pdf_split(str(first), '1', str(destination))
        assert first.read_bytes() == destination.read_bytes() == original
    merged = tmp_path / 'merged.pdf'
    assert 'объединено 2' in office.office_pdf_merge(str(merged), sources)
    split = tmp_path / 'split.pdf'
    assert 'извлечено 2' in office.office_pdf_split(str(merged), '2,1', str(split))
    assert [page.mediabox.width for page in pypdf.PdfReader(split).pages] == [200, 100]


def test_word_replace_updates_existing_headers_and_footers_without_rewriting_noops(tmp_path):
    import pytest
    docx = pytest.importorskip('docx')
    from noah.actions import office

    path = tmp_path / 'sections.docx'
    doc = docx.Document()
    section = doc.sections[0]
    header = section.header.paragraphs[0]
    header.add_run('Old').bold = True
    header.add_run(' title').italic = True
    section.footer.paragraphs[0].text = 'Old title'
    doc.add_section()
    doc.save(path)
    original = path.read_bytes()
    assert 'не изменён' in office.office_docx_edit(str(path), replace_from='Absent', replace_to='New')
    assert 'не изменён' in office.office_docx_edit(str(path), replace_from='Old title', replace_to='Old title')
    assert path.read_bytes() == original
    assert 'заменено блоков: 2' in office.office_docx_edit(str(path), replace_from='Old title', replace_to='New')
    updated = docx.Document(path)
    assert updated.sections[0].header.paragraphs[0].text == 'New'
    assert updated.sections[0].header.paragraphs[0].runs[0].bold
    assert updated.sections[0].footer.paragraphs[0].text == 'New'
    assert updated.sections[1].header.is_linked_to_previous
    assert updated.sections[0].first_page_header.is_linked_to_previous
