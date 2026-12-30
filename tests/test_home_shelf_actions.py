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


def test_lan_upload_can_claim_last_slot_while_desktop_is_copying(shelf, tmp_path, monkeypatch):
    import shutil

    monkeypatch.setattr(remote, 'MAX_SHARE_FILES', 1)
    source = tmp_path / 'desktop.txt'
    source.write_bytes(b'desktop')
    mobile = shelf / 'phone.txt'
    copy = shutil.copy2

    def upload_during_copy(src, dst):
        copy(src, dst)
        assert remote.save_share_bytes(mobile, b'phone', exclusive=True, limit=1)[0] == 200

    monkeypatch.setattr(shutil, 'copy2', upload_during_copy)
    assert not remote.stage_file_to_share(source)['ok']
    assert list(shelf.iterdir()) == [mobile]
    assert remote.save_share_bytes(mobile, b'other', exclusive=True, limit=1)[0] == 409
    assert mobile.read_bytes() == b'phone'
    assert remote.save_share_bytes(mobile, b'other', exclusive=False, limit=1)[0] == 200
    assert mobile.read_bytes() == b'other'


@pytest.mark.parametrize('failure_stage', ['write', 'close'])
def test_failed_qr_upload_does_not_leave_partial_file(shelf, monkeypatch, failure_stage):
    target = shelf / 'phone.txt'
    original_open = Path.open

    class InterruptedUpload:
        def __enter__(self):
            return self

        def write(self, data):
            self.stream.write(data[:1])
            if failure_stage == 'write':
                raise OSError('interrupted write')

        def __exit__(self, *_):
            self.stream.close()
            if failure_stage == 'close':
                raise OSError('interrupted close')

    def interrupted_open(path, mode='r', *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        if path == target and mode == 'xb':
            interrupted = InterruptedUpload()
            interrupted.stream = stream
            return interrupted
        return stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'open', interrupted_open)
        assert remote.save_share_bytes(target, b'data', exclusive=True, limit=1)[0] == 500
    assert not target.exists()
    assert remote.save_share_bytes(target, b'data', exclusive=True, limit=1)[0] == 200
    assert target.read_bytes() == b'data'
