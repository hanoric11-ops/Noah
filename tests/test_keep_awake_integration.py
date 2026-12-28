from threading import Thread, get_ident
from types import SimpleNamespace

from noah import island_tools as tools


def test_windows_request_can_be_released_by_another_thread_or_expiry(monkeypatch):
    monkeypatch.setattr(tools.sys, 'platform', 'win32')
    calls = []

    def request(display):
        calls.append(('set', display, get_ident()))
        return lambda: calls.append(('clear', display, get_ident()))

    monkeypatch.setattr(tools, '_windows_power_request', request)
    controller = tools.KeepAwakeController()
    worker = Thread(target=lambda: controller.enable(duration_min=1, now=100))
    worker.start()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert controller.status(now=159)['enabled']
    assert not controller.status(now=160)['enabled']
    assert not controller.disable(now=161)['enabled']
    assert [call[:2] for call in calls] == [('set', True), ('clear', True)]
    assert calls[0][2] != calls[1][2]


def test_linux_exited_inhibitor_is_not_reported_as_active(monkeypatch):
    monkeypatch.setattr(tools.sys, 'platform', 'linux')
    monkeypatch.setattr(tools.shutil, 'which', lambda _: 'systemd-inhibit')
    monkeypatch.setattr(tools.atexit, 'register', lambda fn: None)
    state = {'code': None}

    def spawn(args, **kwargs):
        assert args[-1:] == ['cat']
        assert kwargs['stdin'] == tools.subprocess.PIPE
        return SimpleNamespace(poll=lambda: state['code'])

    monkeypatch.setattr(tools.subprocess, 'Popen', spawn)
    controller = tools.KeepAwakeController()
    assert controller.enable(now=100)['enabled']
    state['code'] = 1
    result = controller.status(now=101)
    assert not result['ok'] and not result['enabled']
    assert 'завершился' in result['summary']


def test_windows_backend_failure_visible_to_offline_chat(monkeypatch):
    from noah.offline_commands import match_and_execute_offline

    monkeypatch.setattr(tools.sys, 'platform', 'win32')

    def reject(display):
        raise OSError('rejected')

    monkeypatch.setattr(tools, '_windows_power_request', reject)
    controller = tools.KeepAwakeController()
    monkeypatch.setattr(tools, 'get_keep_awake_controller', lambda: controller)
    result = match_and_execute_offline('включи кофе')
    assert result.matched and not result.ok
    assert result.hud['badge'] == '⚠'
    assert 'не принял' in result.reply
    assert not controller.status()['enabled']


def test_native_windows_power_request_round_trip():
    import os
    import sys

    import pytest

    if sys.platform != 'win32' or os.environ.get('NOAH_TEST_WINDOWS_POWER_REQUEST') != '1':
        pytest.skip('requires an opted-in disposable Windows runner')
    controller = tools.KeepAwakeController()
    result = []
    worker = Thread(target=lambda: result.append(controller.enable(keep_display=False)))
    try:
        worker.start()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert result and result[0]['ok'], result
        assert controller.status()['enabled']
    finally:
        released = controller.disable()
    assert released['ok'] and not released['enabled']
