"""Regression tests for FileIndex's batched FTS refresh path."""
from __future__ import annotations

import os
import time

import pytest


def test_fts_snippet_reads_only_the_same_unicode_prefix(tmp_path):
    from noah.fileindex import FileIndex

    snippet_file = tmp_path / "unicode.txt"
    content = ("Ёлка\r\n" + "Привет мир! " * 900).encode("utf-8")
    snippet_file.write_bytes(b"\xff" + content + b"\xff")
    expected = snippet_file.read_text(encoding="utf-8", errors="ignore")[:8000]
    expected = expected.replace("ё", "е").replace("Ё", "Е")

    actual = FileIndex._read_snippet_for_fts(
        str(snippet_file), ".txt", snippet_file.stat().st_size,
    )

    assert len(actual) == 8000
    assert actual == expected


def test_batch_fts_skips_delete_for_new_rows_and_replaces_changed_content(
    tmp_path, monkeypatch,
):
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "docs"
    root.mkdir()
    report = root / "report.txt"
    report.write_text("legacyneedle original text", encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={"index_enabled": False, "index_roots": [str(root)]},
    )
    if not index._has_fts5:
        index.close()
        pytest.skip("SQLite FTS5 is unavailable")

    statements: list[str] = []
    index._conn.set_trace_callback(statements.append)
    try:
        index._scan_all()
        assert index._total() == 1
        assert not any(
            statement.lstrip().upper().startswith("DELETE FROM FILES_FTS")
            for statement in statements
        )
        assert any(
            item["path"] == str(report)
            for item in index.search_content("legacyneedle", limit=5)
        )

        report.write_text("replacementneedle updated text", encoding="utf-8")
        new_mtime = max(time.time(), report.stat().st_mtime + 2.0) + 2.0
        os.utime(report, (new_mtime, new_mtime))
        statements.clear()
        index._scan_all()

        assert any(
            statement.lstrip().upper().startswith("DELETE FROM FILES_FTS")
            for statement in statements
        )
        assert any(
            item["path"] == str(report)
            for item in index.search_content("replacementneedle", limit=5)
        )
        assert not index.search_content("legacyneedle", limit=5)
    finally:
        index.close()


def test_fts_batch_boundary_keeps_file_and_content_rows_in_sync(tmp_path, monkeypatch):
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "many-docs"
    root.mkdir()
    file_count = fileindex._INDEX_WRITE_BATCH_ROWS + 1
    for file_index in range(file_count):
        (root / f"batch-{file_index:04d}.txt").write_text(
            "batchboundaryneedle indexed text", encoding="utf-8",
        )

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={"index_enabled": False, "index_roots": [str(root)]},
    )
    if not index._has_fts5:
        index.close()
        pytest.skip("SQLite FTS5 is unavailable")

    try:
        index._scan_all()
        assert index._total() == file_count
        with index._lock:
            fts_count = index._conn.execute(
                "SELECT COUNT(*) FROM files_fts",
            ).fetchone()[0]
        assert fts_count == file_count
        results = index.search_content("batchboundaryneedle", limit=5)
        assert len(results) == 5
        assert all("batchboundaryneedle" in item["snippet"] for item in results)
    finally:
        index.close()


def test_batch_fts_detects_rows_added_after_scan_snapshot(tmp_path, monkeypatch):
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "docs"
    root.mkdir()
    report = root / "report.txt"
    report.write_text("concurrentinsert unique text", encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={"index_enabled": False, "index_roots": [str(root)]},
    )
    if not index._has_fts5:
        index.close()
        pytest.skip("SQLite FTS5 is unavailable")

    original_scan_dir = index._scan_dir
    interleaved = False

    def _scan_after_external_insert(directory, *args, **kwargs):
        nonlocal interleaved
        if not interleaved:
            # _scan_all has already snapshotted an empty files table. Model a
            # concurrent scan_folder() inserting this row before its batch flush.
            assert index.scan_folder(root) == 1
            interleaved = True
        return original_scan_dir(directory, *args, **kwargs)

    monkeypatch.setattr(index, "_scan_dir", _scan_after_external_insert)
    try:
        index._scan_all()
        assert index._count == 1
        with index._lock:
            fts_rows = index._conn.execute(
                "SELECT COUNT(*) FROM files_fts WHERE path = ?", (str(report),),
            ).fetchone()[0]
        assert fts_rows == 1
    finally:
        index.close()


@pytest.mark.parametrize('scan_mode', ['background', 'folder'])
def test_index_refreshes_subsecond_edits_and_size_changes_without_duplicate_fts_rows(tmp_path, monkeypatch, scan_mode):
    from noah import fileindex

    monkeypatch.setattr(fileindex, 'SCAN_PAUSE_S', 0)
    root = tmp_path / 'docs'
    root.mkdir()
    report = root / 'report.txt'
    report.write_text('previousneedle', encoding='utf-8')
    os.utime(report, ns=(1_700_000_000_000_000_000,) * 2)
    index_path = tmp_path / 'index.db'
    config = {'index_enabled': False, 'index_roots': [str(root)]}
    index = fileindex.FileIndex(index_path, cfg=config)
    if not index._has_fts5:
        index.close()
        pytest.skip('SQLite FTS5 is unavailable')

    def scan():
        if scan_mode == 'background':
            index._scan_all()
        else:
            assert index.scan_folder(root) == 1

    try:
        scan()
        assert [item['path'] for item in index.search_content('previousneedle')] == [str(report)]
        first_stat = report.stat()
        report.write_text('modifiedneedle', encoding='utf-8')  # same size, < 1s newer
        os.utime(report, ns=(first_stat.st_atime_ns, first_stat.st_mtime_ns + 500_000_000))
        scan()
        assert not index.search_content('previousneedle')
        assert index.search_content('modifiedneedle')[0]['path'] == str(report)
        second_stat = report.stat()
        report.write_text('synchronizedneedle plus more text', encoding='utf-8')
        os.utime(report, ns=(second_stat.st_atime_ns, second_stat.st_mtime_ns))
        scan()
        assert not index.search_content('modifiedneedle')
        assert index.search_content('synchronizedneedle')[0]['size'] == report.stat().st_size
        with monkeypatch.context() as patch:
            patch.setattr(index, '_read_snippet_for_fts', lambda *_: pytest.fail('unchanged file was reread'))
            scan()
        assert index._conn.execute('SELECT count(*) FROM files_fts').fetchone()[0] == 1
    finally:
        index.close()
    reopened = fileindex.FileIndex(index_path, cfg=config)
    try:
        assert reopened.search_content('synchronizedneedle')[0]['path'] == str(report)
        report.unlink()
        reopened.rebuild()
        assert not reopened.search_content('synchronizedneedle')
    finally:
        reopened.close()
