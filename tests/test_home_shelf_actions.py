from pathlib import Path

import pytest

from noah import remote
from noah.core_home_shelf import handle_home_shelf


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    directory = tmp_path / 'share'
    directory.mkdir()
    monkeypatch.setattr(remote, '_share_dir', lambda: directory)
    return directory


def test_add_rejects_invalid_path_collection(shelf):
    for paths in (42, {'report.txt': True}, [None, 7]):
        result = handle_home_shelf({'paths': paths}, 'shelf_add', path_class=Path)
        assert not result['ok'] and result['errors']
        assert result['added'] == result['shelf'] == []


def test_clear_reports_partial_failure_and_lists_remaining_file(shelf, monkeypatch):
    for name in ('keep.txt', 'remove.txt'):
        (shelf / name).write_text(name, encoding='utf-8')
    remove = remote.remove_shared_file

    def remove_with_failure(name):
        if name == 'keep.txt':
            return {'ok': False, 'error': 'file is busy'}
        return remove(name)

    monkeypatch.setattr(remote, 'remove_shared_file', remove_with_failure)
    result = handle_home_shelf({}, 'shelf_clear', path_class=Path)
    assert not result['ok']
    assert result['removed'] == 1
    assert result['errors'] == ['file is busy']
    assert [item['name'] for item in result['shelf']] == ['keep.txt']


def test_stage_leaves_old_file_visible_until_copy_succeeds(shelf, tmp_path, monkeypatch):
    import shutil

    source = tmp_path / 'report.txt'
    source.write_bytes(b'complete replacement')
    old = shelf / source.name
    old.write_bytes(b'previous version')
    copy = shutil.copy2

    def interrupted_copy(src, destination):
        Path(destination).write_bytes(b'partial')
        assert old.read_bytes() == b'previous version'
        assert [item['name'] for item in remote.list_shared_files()] == [source.name]
        raise OSError('interrupted copy')

    monkeypatch.setattr(shutil, 'copy2', interrupted_copy)
    assert not remote.stage_file_to_share(source)['ok']
    assert list(shelf.iterdir()) == [old]
    assert old.read_bytes() == b'previous version'

    monkeypatch.setattr(shutil, 'copy2', copy)
    assert remote.stage_file_to_share(source)['ok']
    assert old.read_bytes() == source.read_bytes()
    assert list(shelf.iterdir()) == [old]


def test_concurrent_staging_respects_capacity_and_allows_replacement(shelf, tmp_path, monkeypatch):
    import shutil
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    monkeypatch.setattr(remote, 'MAX_SHARE_FILES', 1)
    copy = shutil.copy2
    copies_ready = Barrier(2)

    def simultaneous_copy(src, dest):
        copy(src, dest)
        copies_ready.wait(timeout=5)

    sources = [tmp_path / name for name in ('first.txt', 'second.txt')]
    for source in sources:
        source.write_bytes(b'original')
    monkeypatch.setattr(shutil, 'copy2', simultaneous_copy)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(remote.stage_file_to_share, sources))
    assert sum(result['ok'] for result in results) == 1
    winner = next(source for source, result in zip(sources, results) if result['ok'])
    assert list(shelf.iterdir()) == [shelf / winner.name]

    monkeypatch.setattr(shutil, 'copy2', copy)
    winner.write_bytes(b'replacement')
    assert remote.stage_file_to_share(winner)['ok']
    assert (shelf / winner.name).read_bytes() == b'replacement'
