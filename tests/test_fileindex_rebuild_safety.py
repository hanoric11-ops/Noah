"""Rebuilds must not prune rows from incomplete or unavailable scans."""
from __future__ import annotations


def test_capped_rebuild_preserves_existing_rows_over_limit(tmp_path, monkeypatch):
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "docs"
    root.mkdir()
    for number in range(3):
        (root / f"doc-{number}.txt").write_text(str(number), encoding="utf-8")

    db_path = tmp_path / "fileindex.db"
    full_index = fileindex.FileIndex(
        db_path,
        cfg={"index_enabled": False, "index_roots": [str(root)]},
    )
    try:
        full_index._scan_all()
        assert full_index._total() == 3
    finally:
        full_index.close()

    # Model a user lowering the configured cap after a complete index already
    # exists. The rebuilt scan must preserve indexed paths even when the old
    # database is already above the newly configured cap.
    capped_index = fileindex.FileIndex(
        db_path,
        cfg={
            "index_enabled": False,
            "index_roots": [str(root)],
            "index_max_files": 2,
        },
    )
    try:
        capped_index._scan_all(prune=True)
        assert capped_index._total() == 3
    finally:
        capped_index.close()


def test_initial_scan_does_not_exceed_configured_file_cap(tmp_path, monkeypatch):
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "docs"
    root.mkdir()
    for number in range(5):
        (root / f"doc-{number}.txt").write_text(str(number), encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={
            "index_enabled": False,
            "index_roots": [str(root)],
            "index_max_files": 2,
        },
    )
    try:
        index._scan_all()
        assert index._total() == 2
    finally:
        index.close()


def test_capped_rebuild_updates_known_rows_and_prunes_deleted_files(tmp_path, monkeypatch):
    import os
    import time

    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "docs"
    root.mkdir()
    stale = root / "stale.txt"
    current = root / "current.txt"
    stale.write_text("stale", encoding="utf-8")
    current.write_text("before", encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={
            "index_enabled": False,
            "index_roots": [str(root)],
            "index_max_files": 2,
        },
    )
    try:
        index._scan_all()
        assert index._total() == 2
        old_mtime = index._conn.execute(
            "SELECT mtime FROM files WHERE path = ?", (str(current),),
        ).fetchone()[0]
        stale.unlink()
        current.write_text("after", encoding="utf-8")
        new_mtime = max(time.time(), old_mtime + 2.0) + 2.0
        os.utime(current, (new_mtime, new_mtime))

        index._scan_all(prune=True)
        assert index._total() == 1
        updated_mtime = index._conn.execute(
            "SELECT mtime FROM files WHERE path = ?", (str(current),),
        ).fetchone()[0]
        assert updated_mtime == new_mtime
        assert index._conn.execute(
            "SELECT 1 FROM files WHERE path = ?", (str(stale),),
        ).fetchone() is None
    finally:
        index.close()


def test_inaccessible_subdirectory_disables_pruning(tmp_path, monkeypatch):
    import os

    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    root = tmp_path / "docs"
    hidden = root / "restricted"
    hidden.mkdir(parents=True)
    (root / "visible.txt").write_text("visible", encoding="utf-8")
    restricted_file = hidden / "restricted.txt"
    restricted_file.write_text("restricted", encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={"index_enabled": False, "index_roots": [str(root)]},
    )
    index._scan_all()
    assert index._total() == 2
    (root / "visible.txt").unlink()

    original_scandir = os.scandir

    def _scandir(path):
        if os.fspath(path) == str(hidden):
            raise PermissionError("simulated inaccessible directory")
        return original_scandir(path)

    monkeypatch.setattr(fileindex.os, "scandir", _scandir)
    try:
        index._scan_all(prune=True)
        # Both the inaccessible entry and the otherwise-stale visible row are
        # retained: a partial traversal cannot safely identify stale records.
        assert index._total() == 2
        assert index._conn.execute(
            "SELECT 1 FROM files WHERE path = ?", (str(restricted_file),),
        ).fetchone()
    finally:
        index.close()


def test_rebuild_preserves_rows_for_a_temporarily_missing_root(tmp_path, monkeypatch):
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    live_root = tmp_path / "live"
    offline_root = tmp_path / "removable"
    live_root.mkdir()
    offline_root.mkdir()
    (live_root / "live.txt").write_text("live", encoding="utf-8")
    offline_file = offline_root / "offline.txt"
    offline_file.write_text("offline", encoding="utf-8")

    index = fileindex.FileIndex(
        tmp_path / "fileindex.db",
        cfg={
            "index_enabled": False,
            "index_roots": [str(live_root), str(offline_root)],
        },
    )
    index._scan_all()
    assert index._total() == 2
    offline_file.unlink()
    offline_root.rmdir()

    try:
        index._scan_all(prune=True)
        # Keep the row while its root is unavailable; a later successful scan
        # will remove it if the file is still absent.
        assert index._total() == 2
        assert index._conn.execute(
            "SELECT 1 FROM files WHERE path = ?", (str(offline_file),),
        ).fetchone()
    finally:
        index.close()


def test_root_change_hides_previous_hits_without_rebuild(tmp_path, monkeypatch):
    """Scope cached search results immediately without a destructive rebuild."""
    from noah import fileindex

    monkeypatch.setattr(fileindex, "SCAN_PAUSE_S", 0.0)
    old_root, new_root = tmp_path / "original", tmp_path / "replacement"
    old_root.mkdir()
    new_root.mkdir()
    (old_root / "amberledger.txt").write_text("first", encoding="utf-8")
    (new_root / "violetreport.txt").write_text("second", encoding="utf-8")
    cfg = {"index_enabled": False, "index_roots": [str(old_root)]}
    index = fileindex.FileIndex(tmp_path / "scope.db", cfg=cfg)
    try:
        index._scan_all()
        assert index.search("amberledger.txt")
        # Drive the scans synchronously: no background scheduling or real user files.
        index.reconfigure({**cfg, "index_roots": [str(new_root)]})
        assert not index.search("amberledger.txt")
        index._scan_all()
        assert index.search("violetreport.txt")
        assert not index.search("amberledger.txt")
        index.rescan(rebuild=True)
        assert not index.search("amberledger.txt")
        assert index.search("violetreport.txt")
    finally:
        index.close()


def test_reconfigured_roots_filter_persisted_rows_before_search_limits(tmp_path, monkeypatch):
    from noah.fileindex import FileIndex

    allowed = tmp_path / 'docs'
    removed = tmp_path / 'docs-old'
    allowed.mkdir()
    removed.mkdir()
    target = allowed / 'quarterly.txt'
    target.write_text('unifiedneedle', encoding='utf-8')
    for n in range(8):
        (removed / f'quarterly{n}.txt').write_text('unifiedneedle ' * 20, encoding='utf-8')
    db = tmp_path / 'index.db'
    idx = FileIndex(db, cfg={'index_roots': [str(removed), str(allowed)]})
    try:
        assert idx.scan_folder(removed) == 8
        assert idx.scan_folder(allowed) == 1
        monkeypatch.setattr(idx, 'start', lambda: None)
        idx.reconfigure({'index_roots': [str(allowed)]})
        assert idx.scan_folder(removed) == 0
        for query in ('quarterly', 'quartely', 'docs'):
            assert [r['path'] for r in idx.search(query, limit=1)] == [str(target)]
        if idx._has_fts5:
            assert [r['path'] for r in idx.search_content('unifiedneedle', limit=1)] == [str(target)]
    finally:
        idx.close()
    idx = FileIndex(db, cfg={'index_roots': [str(allowed)]})
    try:
        assert [r['path'] for r in idx.search('quarterly', limit=20)] == [str(target)]
    finally:
        idx.close()


def test_reset_to_default_hides_removed_roots_and_allows_current_folder(tmp_path, monkeypatch):
    from noah import fileindex

    default = tmp_path / 'default'
    custom = tmp_path / 'custom'
    elsewhere = tmp_path / 'elsewhere'
    for folder in (default, custom, elsewhere):
        folder.mkdir()
        (folder / f'{folder.name}needle.txt').write_text('contentneedle', encoding='utf-8')
    monkeypatch.setattr(fileindex, 'default_roots', lambda: [default])
    db = tmp_path / 'index.db'
    cfg = {'index_enabled': False}
    index = fileindex.FileIndex(db, cfg={**cfg, 'index_roots': [str(default), str(custom)]})
    try:
        assert index.scan_folder(default) == 1
        assert index.scan_folder(custom) == 1
        assert len(index.search('needle')) == 2
        index.reconfigure(cfg)
        assert [r['name'] for r in index.search('needle')] == ['defaultneedle.txt']
        assert index.scan_folder(custom) == 1
        assert len(index.search('needle')) == 2
        assert index.scan_folder(elsewhere) == 1
        assert {r['name'] for r in index.search('needle')} == {'defaultneedle.txt', 'elsewhereneedle.txt'}
    finally:
        index.close()
    index = fileindex.FileIndex(db, cfg=cfg)
    try:
        assert [r['name'] for r in index.search('needle')] == ['defaultneedle.txt']
    finally:
        index.close()


def test_status_distinguishes_background_scan_from_manual_refresh(tmp_path):
    from noah.fileindex import FileIndex

    folder = tmp_path / 'docs'
    folder.mkdir()
    (folder / 'notes.txt').write_text('notes', encoding='utf-8')
    index = FileIndex(tmp_path / 'fileindex.db', cfg={'index_enabled': False, 'index_roots': [str(folder)]})
    try:
        assert index.status()['background_enabled'] is False
        index.start()
        assert not index.status()['scanning']
        index.rescan(rebuild=True)
        assert index.status()['files'] == 1
        assert index.status()['background_enabled'] is False
        assert any(item['name'] == 'notes.txt' for item in index.search('notes'))
    finally:
        index.close()
