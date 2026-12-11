"""Regression tests for FileIndex's batched FTS refresh path."""
from __future__ import annotations

import os
import time

import pytest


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
        with index._lock:
            fts_rows = index._conn.execute(
                "SELECT COUNT(*) FROM files_fts WHERE path = ?", (str(report),),
            ).fetchone()[0]
        assert fts_rows == 1
    finally:
        index.close()
