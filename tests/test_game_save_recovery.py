import zipfile

from noah.actions import game_saves as saves


def test_game_restore_rolls_back_earlier_writes_and_keeps_prebackup(tmp_path, monkeypatch):
    monkeypatch.setattr(saves, 'resolve_backup_root', lambda: tmp_path)
    folder = tmp_path / 'game'
    folder.mkdir()
    for name in ('a.sav', 'b.sav'):
        (folder / name).write_text('older', encoding='utf-8')
    snapshot = saves.create_game_backup('Game', path=str(folder))
    assert snapshot['ok']
    for name in ('a.sav', 'b.sav'):
        (folder / name).write_text('live', encoding='utf-8')

    replace = saves.os.replace

    def fail_second(src, dst):
        if src.name == 'new-1':
            raise PermissionError('slot locked by game')
        return replace(src, dst)

    monkeypatch.setattr(saves.os, 'replace', fail_second)
    result = saves.restore_game_backup('Game', snapshot['archive'], path=str(folder))
    assert not result['ok']
    assert all(p.read_text(encoding='utf-8') == 'live' for p in folder.glob('*.sav'))
    assert len(list(folder.glob('*.sav'))) == 2
    with zipfile.ZipFile(saves.game_saves_backups_dir('game') / result['pre_backup']) as archive:
        assert archive.read('a.sav') == archive.read('b.sav') == b'live'
    assert not list(tmp_path.glob('.noah-game-restore-*'))


def test_game_restore_refuses_to_overwrite_if_prebackup_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(saves, 'resolve_backup_root', lambda: tmp_path)
    folder = tmp_path / 'game'
    folder.mkdir()
    slot = folder / 'slot.sav'
    slot.write_bytes(b'older')
    snapshot = saves.create_game_backup('Game', path=str(folder))
    slot.write_bytes(b'live')

    def fail_archive(*args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr(saves, 'safe_zip_write', fail_archive)
    result = saves.restore_game_backup('Game', snapshot['archive'], path=str(folder))
    assert not result['ok'] and 'пре-бэкап' in result['error']
    assert slot.read_bytes() == b'live'
    assert list(saves.game_saves_backups_dir('game').glob('*.zip')) == [saves.Path(snapshot['path'])]
