"""Scoped filename search narrows candidates before ranking and never widens roots."""
from pathlib import Path
from types import SimpleNamespace

from noah.core_file_runtime import files_action
from noah.fileindex import FileIndex


def _put(path: Path, payload: str = 'sample') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(payload, encoding='utf-8')
    return path


def test_folder_filter_precedes_candidate_limits_and_excludes_similar_paths(tmp_path):
    root = tmp_path / 'docs'
    selected = root / 'Подборка'
    wanted = _put(selected / 'chapter' / 'meeting.txt')
    for n in range(12):
        _put(root / 'Подборка-архив' / f'group-{n}' / 'meeting.txt', 'longer document' * 20)
    index = FileIndex(tmp_path / 'index.db', cfg={'index_enabled': False, 'index_roots': [str(root)]})
    try:
        assert index.scan_folder(root, max_depth=4) == 13
        global_best = index.search('meeting', limit=1)
        assert global_best and global_best[0]['path'] != str(wanted)
        scoped = index.search('meeting', limit=1, folder=selected)
        assert [item['path'] for item in scoped] == [str(wanted)]
        parent_matches = index.search('chapter', folder=selected)
        assert [item['path'] for item in parent_matches] == [str(wanted)]
        assert index.search('meeting', folder='') == []
        assert index.search('meeting', folder='relative') == []
    finally:
        index.close()


def test_folder_filter_applies_to_fuzzy_candidates_and_configured_roots(tmp_path):
    root = tmp_path / 'docs'
    selected = root / 'work'
    wanted = _put(selected / 'quarterlyreport.txt')
    _put(root / 'workshop' / wanted.name)
    outside = _put(tmp_path / 'outside' / wanted.name)
    index = FileIndex(tmp_path / 'index.db', cfg={'index_enabled': False, 'index_roots': [str(root)]})
    try:
        index.scan_folder(root)
        # Even a stale row from a previously permitted directory remains out of scope.
        index._upsert(str(outside), outside.name, outside.stat())
        fuzzy = index.search('quartrlyreport', limit=8, folder=selected)
        assert [item['path'] for item in fuzzy] == [str(wanted)]
        assert index.search('quarterlyreport', folder=outside.parent) == []
        assert not index.folder_overlaps_search_roots(outside.parent)
        assert index.folder_overlaps_search_roots(tmp_path)
        assert index.folder_overlaps_search_roots(selected)
        response = files_action(SimpleNamespace(_get_fileindex=lambda: index), 'files.search',
                                {'scope': 'folder', 'current_dir': str(outside.parent), 'query': 'quarterlyreport'},
                                journal_log=lambda *_args, **_kw: None)
        assert response['folder_outside_index'] is True and not response['items']
        assert {item['path'] for item in index.search('quarterlyreport', folder=tmp_path)} == {
            str(wanted), str(root / 'workshop' / wanted.name),
        }
    finally:
        index.close()


def test_folder_request_missing_path_fails_closed_and_cannot_trigger_global_smart_search(tmp_path):
    calls = []
    index = SimpleNamespace(
        status=lambda: {'files': 0},
        scan_folder=lambda path, **kwargs: calls.append(('scan', path)),
        search=lambda query, **kwargs: calls.append(('search', query, kwargs)) or [],
        smart_search=lambda query, **kwargs: calls.append(('smart', query, kwargs)) or [],
    )
    core = SimpleNamespace(_get_fileindex=lambda: index)
    def request(action, **message):
        return files_action(core, action, message, journal_log=lambda *_args, **_kw: None)

    assert not request('files.search', scope='folder', query='notes')['items']
    assert not request('files.search', scope='folder', query='notes', current_dir='rel')['items']
    assert calls == []
    reply = request('files.smart_search', scope='folder', query='notes', current_dir=str(tmp_path))
    assert not reply['smart']
    assert calls == [('scan', str(tmp_path)), ('search', 'notes', {'folder': str(tmp_path), 'limit': 50})]


def test_reconfigure_replaces_cached_search_scope(tmp_path):
    old, new = tmp_path / 'old', tmp_path / 'new'
    index = FileIndex(tmp_path / 'index.db', cfg={'index_enabled': False, 'index_roots': [str(old)]})
    try:
        assert index._in_search_roots(str(old))
        assert index._in_search_roots(str(old / 'report.txt'))
        assert not index._in_search_roots(str(tmp_path / 'older' / 'report.txt'))
        index.reconfigure({'index_enabled': False, 'index_roots': [str(new)]})
        assert not index._in_search_roots(str(old / 'report.txt'))
        assert index._in_search_roots(str(new / 'report.txt'))
        assert index.folder_overlaps_search_roots(tmp_path)
        assert not index.folder_overlaps_search_roots(old)
    finally:
        index.close()


def test_opening_another_folder_drops_previous_temporary_search_scope(tmp_path):
    default, first, second = (tmp_path / name for name in ('default', 'first', 'second'))
    for folder in (default, first, second):
        folder.mkdir()
        (folder / 'report.txt').write_text('example', encoding='utf-8')

    from unittest.mock import patch

    with patch.object(FileIndex, 'roots', return_value=[default]):
        index = FileIndex(tmp_path / 'index.db', cfg={'index_enabled': False})
    try:
        assert index.scan_folder(first) == 1
        assert index._in_search_roots(str(first / 'report.txt'))
        assert index.scan_folder(second) == 1
        assert not index._in_search_roots(str(first / 'report.txt'))
        assert index._in_search_roots(str(second / 'report.txt'))
        assert index._in_search_roots(str(default / 'report.txt'))
    finally:
        index.close()


def test_cached_prefixes_keep_windows_drive_and_share_boundaries(monkeypatch):
    import ntpath
    from types import SimpleNamespace

    import noah.fileindex as fileindex

    monkeypatch.setattr(fileindex, 'os', SimpleNamespace(path=ntpath))
    index = object.__new__(FileIndex)
    roots = ('C:\\', r'D:\Work', r'\\server\share')
    index._search_scope = fileindex._SearchScope.build(
        True, tuple(index._normalize_search_path(root) for root in roots),
    )
    for path in ('C:/', 'c:/report.txt', 'd:/WORK/report.txt', r'\\SERVER\share\report.txt'):
        assert index._in_search_roots(path), path
    for path in ('d:/workbench/report.txt', r'\\server\shared\report.txt', 'e:/report.txt'):
        assert not index._in_search_roots(path), path
