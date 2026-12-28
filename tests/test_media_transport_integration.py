import json
from types import SimpleNamespace

import pytest

from noah import media_control as media
from noah.actions import music
from noah.remote.pwa import execute_remote_deck_action


@pytest.mark.parametrize(('command', 'method', 'accepted'), [
    ('pause', 'TryPauseAsync', True),
    ('play', 'TryPlayAsync', True),
    ('play_pause', 'TryTogglePlayPauseAsync', True),
    ('next', 'TrySkipNextAsync', False),
])
def test_windows_pwa_media_uses_confirmed_session_command(tmp_path, monkeypatch, command, method, accepted):
    monkeypatch.setattr(media.sys, 'platform', 'win32')
    monkeypatch.setattr(media.shutil, 'which', lambda name: 'powershell.exe')
    media.invalidate_media_cache()
    calls = []

    def run(argv, **kwargs):
        script = argv[-1]
        assert kwargs['check']
        if '$accepted =' in script:
            assert f'$sess.{method}()' in script
            calls.append(script)
            payload = {'ok': accepted}
        else:
            payload = {'ok': True, 'playing': command == 'play', 'title': 'fixture', 'status': 'paused'}
        return SimpleNamespace(stdout=json.dumps(payload))

    monkeypatch.setattr(media.subprocess, 'run', run)
    try:
        status, result = execute_remote_deck_action('/api/media', {'command': command, 'profile': 'default'}, data_dir=tmp_path)
        assert status == (200 if accepted else 400)
        assert result['ok'] is accepted
        assert len(calls) == 1
        if not accepted:
            assert 'отклонил' in result['message']
    finally:
        media.invalidate_media_cache()


def test_windows_no_session_and_probe_failure_are_not_success(monkeypatch):
    import subprocess

    monkeypatch.setattr(media.sys, 'platform', 'win32')
    monkeypatch.setattr(media, '_windows_gsmtc_json', lambda *_: {'ok': False, 'reason': 'no_session'})
    assert 'Нет активного' in music.music_control('play')

    def broken(*args, **kwargs):
        raise subprocess.CalledProcessError(1, 'powershell.exe')

    monkeypatch.setattr(media, '_windows_gsmtc_json', broken)
    try:
        assert media.get_media_status(force=True)['ok'] is False
        assert not media.send_media_command('pause')['ok']
    finally:
        media.invalidate_media_cache()


def test_music_validation_does_not_change_volume_and_spotify_uses_path_encoding(monkeypatch):
    from noah.actions import system

    monkeypatch.setattr(system, 'set_volume', lambda *_: pytest.fail('unexpected volume change'))
    assert 'неизвестная' in music.music_control('invalid', volume=42)
    monkeypatch.setattr(system, 'open_url', lambda url: url)
    assert music.music_search_play('A+B / C', 'spotify').endswith('/A%2BB%20%2F%20C')
