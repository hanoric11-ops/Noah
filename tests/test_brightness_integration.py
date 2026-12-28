from types import SimpleNamespace

from noah import media_control as media
from noah.actions.music import set_brightness_action
from noah.core_home_media import handle_home_media


def step(delta):
    return handle_home_media({'delta': delta}, 'brightness_step',
                             get_media_status=None, send_media_command=None)


def test_windows_wmi_command_must_confirm_write(monkeypatch):
    monkeypatch.setattr(media.sys, 'platform', 'win32')
    monkeypatch.setattr(media.shutil, 'which', lambda _: 'powershell.exe')
    replies = iter(['', 'NOAH_BRIGHTNESS_OK\n'])

    def run(args, **kwargs):
        assert 'Invoke-CimMethod' in args[-1]
        assert 'Where-Object Active' in args[-1]
        assert 'Brightness=[byte]65' in args[-1]
        return SimpleNamespace(returncode=0, stdout=next(replies), stderr='')

    monkeypatch.setattr(media.subprocess, 'run', run)
    assert 'WMI error' in set_brightness_action(level=65)
    assert '65%' in set_brightness_action(level=65)


def test_linux_island_step_reports_quantized_backlight_and_does_not_target_leds(monkeypatch):
    monkeypatch.setattr(media.sys, 'platform', 'linux')
    monkeypatch.setattr(media.shutil, 'which', lambda _: 'brightnessctl')
    commands = []

    def run(args, **kwargs):
        assert '--class=backlight' in args
        commands.append(args)
        if args[-1] == 'get':
            stdout = '3\n'
        elif args[-1] == 'max':
            stdout = '7\n'
        else:
            assert args[-2:] == ['set', '48%']
            stdout = 'panel,backlight,3,43%,7\n'
        return SimpleNamespace(returncode=0, stdout=stdout, stderr='')

    monkeypatch.setattr(media.subprocess, 'run', run)
    result = step(5)
    assert result['ok'] and result['level'] == 43 and result['delta'] == 5
    assert len(commands) == 3


def test_island_step_does_not_write_if_brightness_cannot_be_read(monkeypatch):
    monkeypatch.setattr(media.sys, 'platform', 'win32')
    calls = []

    def run(args, **kwargs):
        calls.append(args[-1])
        assert 'CurrentBrightness' in args[-1]
        return SimpleNamespace(returncode=1, stdout='', stderr='unsupported')

    monkeypatch.setattr(media.subprocess, 'run', run)
    result = step(-5)
    assert not result['ok'] and 'не изменён' in result['error']
    assert not step(float('inf'))['ok']
    assert not step(True)['ok']
    assert len(calls) == 1


def test_island_shows_failed_brightness_without_a_level():
    from noah.ui.panel_home_widgets_mixin import _PanelHomeWidgetsMixin

    calls = []
    island = SimpleNamespace(model=SimpleNamespace(push_hud=lambda *args, **kwargs: calls.append(args)),
                             refresh_display=lambda: None)
    panel = SimpleNamespace(island=island)
    _PanelHomeWidgetsMixin._apply_home_widgets(panel, {'action': 'brightness_step', 'ok': False,
                                                      'error': 'Бэкенд недоступен'})
    assert calls == [('⚠', 'Яркость', 'Бэкенд недоступен')]
