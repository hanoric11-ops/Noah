from types import SimpleNamespace
import subprocess

from noah.actions import clip
from noah.cliplog import ClipStore
from noah.core_handlers.clipboard import handle_clipboard


def test_clipboard_event_history_and_restore_do_not_trim_or_recopy(tmp_path, monkeypatch):
    path = tmp_path / 'clips.sqlite'
    core = SimpleNamespace(_cliplog_path=path)
    old = '  команда\n\n'
    current = '🙂' * 4500 + '\n'
    for text in (old, current, current):
        handle_clipboard(core, None, {'type': 'clip.copied', 'text': text})
    store = ClipStore(path)
    try:
        monkeypatch.setattr(clip, 'get_store', lambda: store)
        monkeypatch.setattr(clip, '_read_clipboard_raw', lambda: current)
        written = []
        monkeypatch.setattr(clip, '_write_clipboard_raw', written.append)
        assert store.count() == 2
        assert clip.clipboard('read') == current[:4000]
        assert 'Вернул' in clip.clipboard('restore')
        assert written == [old]
        monkeypatch.setattr(clip, '_read_clipboard_raw', lambda: old)
        assert 'Вернул' in clip.clipboard('restore')
        assert written[-1] == current
    finally:
        store.close()


def test_windows_restore_uses_stdin_and_reports_failed_write(tmp_path, monkeypatch):
    store = ClipStore(tmp_path / 'clips.sqlite')
    old = '  пример\n🙂\n'
    store.add(old)
    monkeypatch.setattr(clip, 'get_store', lambda: store)
    monkeypatch.setattr(clip, '_qt_clipboard', lambda: None)
    monkeypatch.setattr(clip.sys, 'platform', 'win32')
    monkeypatch.setattr(clip.shutil, 'which', lambda name: name)
    writes = []

    def run(cmd, *, input, check, **kwargs):
        assert check
        assert old not in ' '.join(cmd)
        if input is None:
            return SimpleNamespace(stdout='текущее\n'.encode())
        writes.append(input)
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(clip.subprocess, 'run', run)
    try:
        assert clip.clipboard('read') == 'текущее\n'
        assert clip.clipboard('restore').startswith('Ошибка возврата')
        assert writes == [old.encode()]
    finally:
        store.close()


def test_linux_write_falls_back_after_wayland_connection_failure(monkeypatch):
    monkeypatch.setattr(clip.sys, 'platform', 'linux')
    monkeypatch.setattr(clip, '_qt_clipboard', lambda: None)
    monkeypatch.setattr(clip.shutil, 'which', lambda name: name)
    seen = []

    def run(cmd, *, input, **kwargs):
        seen.append(cmd[0])
        assert input == b'  code\n'
        if cmd[0] == 'wl-copy':
            raise subprocess.CalledProcessError(1, cmd)
        return SimpleNamespace(stdout=None)

    monkeypatch.setattr(clip.subprocess, 'run', run)
    assert clip.clipboard('write', '  code\n').startswith('Текст')
    assert seen == ['wl-copy', 'xclip']


def test_restore_with_only_current_fragment_does_not_write(tmp_path, monkeypatch):
    store = ClipStore(tmp_path / 'clips.sqlite')
    store.add(' same\n')
    monkeypatch.setattr(clip, 'get_store', lambda: store)
    monkeypatch.setattr(clip, '_read_clipboard_raw', lambda: ' same\n')
    written = []
    monkeypatch.setattr(clip, '_write_clipboard_raw', written.append)
    try:
        assert 'нет' in clip.clipboard('restore')
        assert not written
    finally:
        store.close()


def test_write_aliases_require_the_same_confirmation():
    from noah.actions.registry import REGISTRY

    action = REGISTRY['clipboard']
    for alias in ('write', ' COPY ', 'write_clipboard', 'copy_to_clipboard'):
        assert action.risk_for({'action': alias}) == 'confirm'


def test_real_windows_clipboard_round_trip(tmp_path, monkeypatch):
    import os
    import sys

    import pytest

    if sys.platform != 'win32' or os.environ.get('NOAH_TEST_WINDOWS_CLIPBOARD') != '1':
        pytest.skip('requires an opted-in disposable Windows desktop')
    path = tmp_path / 'native-clips.sqlite'
    core = SimpleNamespace(_cliplog_path=path)
    store = ClipStore(path)
    monkeypatch.setattr(clip, 'get_store', lambda: store)
    # Exercise PowerShell from a core without a GUI, even if another test
    # has already initialized QApplication in the pytest process.
    monkeypatch.setattr(clip, '_qt_clipboard', lambda: None)
    old = '  Пример 🙂\r\n\tстрока\r\n\r\n'
    current = '  ' + ('я🙂' * 2500) + '\r\n'
    try:
        for text in (old, current):
            clip._write_clipboard_raw(text)
            actual = clip._read_clipboard_raw()
            assert actual == text
            handle_clipboard(core, None, {'type': 'clip.copied', 'text': actual})
        assert clip.clipboard('restore').startswith('Вернул')
        assert clip._read_clipboard_raw() == old
        clip._write_clipboard_raw('')
        assert clip._read_clipboard_raw() == ''
    finally:
        try:
            clip._write_clipboard_raw('')
        finally:
            store.close()
