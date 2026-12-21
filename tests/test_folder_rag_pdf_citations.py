import sqlite3

import pytest

from noah.folder_rag import FolderRAGStore, extract_file_chunks


def _pdf(path):
    fpdf = pytest.importorskip('fpdf')
    pytest.importorskip('pypdf')
    doc = fpdf.FPDF()
    for text in ('Orchard watering schedule for autumn.', 'Workshop maintenance code is CEDAR-724.'):
        doc.add_page()
        doc.set_font('Helvetica', size=12)
        doc.cell(0, 10, text)
    doc.output(str(path))


def test_pdf_citations_keep_page_boundaries_and_migrate(tmp_path):
    folder = tmp_path / 'docs'
    folder.mkdir()
    pdf = folder / 'manual.pdf'
    _pdf(pdf)
    chunks = extract_file_chunks(pdf)
    assert [chunk['page'] for chunk in chunks] == [1, 2]
    assert 'CEDAR' not in chunks[0]['text']
    db = tmp_path / 'rag.sqlite'
    store = FolderRAGStore(db)
    try:
        assert store.index_folder(folder)['indexed_files'] == 1
        assert store.index_folder(folder)['skipped_unchanged'] == 1
    finally:
        store.close()
    # Simulate a pre-page index, preserving cached file mtime/size.
    with sqlite3.connect(db) as conn:
        conn.execute('ALTER TABLE rag_chunks DROP COLUMN page')
    store = FolderRAGStore(db)
    try:
        assert store.index_folder(folder)['indexed_files'] == 1
        hits = store.query('CEDAR-724', folder_filter=str(folder))['hits']
        assert hits[0]['page'] == 2
        assert hits[0]['citation'] == 'manual.pdf:p.2'
        pdf.unlink()
        assert store.index_folder(folder)['removed_files'] == 1
        assert not store.query('CEDAR-724')['hits']
    finally:
        store.close()


def test_scanned_only_pdf_reports_missing_text(tmp_path):
    fpdf = pytest.importorskip('fpdf')
    pytest.importorskip('pypdf')
    from PIL import Image

    folder = tmp_path / 'docs'
    folder.mkdir()
    sample = tmp_path / 'scan.png'
    Image.new('RGB', (100, 100), 'white').save(sample)
    doc = fpdf.FPDF()
    doc.add_page()
    doc.image(str(sample), w=30)
    doc.output(str(folder / 'scan.pdf'))
    store = FolderRAGStore(tmp_path / 'rag.sqlite')
    try:
        report = store.index_folder(folder)
        assert report['files_without_text'] == 1
        assert report['pdf_warnings'] == [{'file': 'scan.pdf', 'warnings': ['pdf_pages_without_text']}]
        assert not store.query('invented results')['hits']
        second = store.index_folder(folder)
        assert second['skipped_unchanged'] == second['files_without_text'] == 1
        assert second['pdf_warnings'][0]['warnings'] == ['pdf_no_indexed_text']
    finally:
        store.close()


def test_pdf_ocr_is_opt_in_and_keeps_page_metadata(tmp_path, monkeypatch):
    from types import SimpleNamespace

    class Page:
        rect = SimpleNamespace(width=595, height=842)
        def get_text(self, kind, *, sort=False, textpage=None):
            return 'Recognized warehouse inventory CEDAR-724.' if textpage else ''
        def get_textpage_ocr(self, **kwargs):
            assert kwargs == {'language': 'rus+eng', 'dpi': 120, 'full': True}
            return object()

    class Doc:
        def __enter__(self):
            return iter([Page()] * 7)
        def __exit__(self, *args):
            pass

    monkeypatch.setitem(__import__('sys').modules, 'fitz', SimpleNamespace(open=lambda path: Doc()))
    file = tmp_path / 'scan.pdf'
    file.touch()
    assert not extract_file_chunks(file)
    warnings = []
    chunks = extract_file_chunks(file, pdf_ocr=True, diagnostics=warnings)
    assert [chunk['page'] for chunk in chunks] == [1, 2, 3, 4, 5, 6]
    assert warnings == ['ocr_page_limit', 'pdf_pages_without_text']


def test_pdf_layout_keeps_table_row_together(tmp_path, monkeypatch):
    import sys
    fpdf = pytest.importorskip('fpdf')
    pytest.importorskip('pypdf')
    monkeypatch.setitem(sys.modules, 'fitz', None)
    pdf = tmp_path / 'inventory.pdf'
    doc = fpdf.FPDF()
    doc.add_page()
    doc.set_font('Helvetica', size=12)
    for y, left, right in [(20, 'Hardware item', 'Warehouse code'),
                            (30, 'Blue replacement valve', 'CEDAR-724'),
                            (40, 'Red emergency gasket', 'SPRUCE-388')]:
        doc.text(20, y, left)
        doc.text(120, y, right)
    doc.output(str(pdf))
    [chunk] = extract_file_chunks(pdf)
    assert chunk['page'] == 1
    lines = chunk['text'].splitlines()
    assert any('Blue replacement valve' in line and 'CEDAR-724' in line for line in lines)
    assert not any('Blue replacement valve' in line and 'SPRUCE-388' in line for line in lines)
