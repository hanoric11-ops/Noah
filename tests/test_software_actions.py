from pathlib import Path

from noah.actions import software
from noah.actions.registry import REGISTRY, execute


def test_search_does_not_execute(monkeypatch):
    def forbidden(*args):
        raise AssertionError('catalog search must not call WinGet')
    monkeypatch.setattr(software, '_invoke', forbidden)
    assert 'GIMP.GIMP.3' in software.find_software('Photoshop')
    assert 'KDE.Krita' in software.find_software('Photoshop')
    assert 'Ничего не установлено' in software.install_software('photoshop')
    assert REGISTRY['install_software'].risk_for({'package_id': '7zip.7zip'}) == 'confirm'


def test_install_checks_result(monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {})
    monkeypatch.setattr(software, '_winget', lambda: Path('winget.exe'))
    calls = []
    statuses = iter([0x8a150014, 0, 1])
    def invoke(exe, verb, package, timeout):
        calls.append((verb, package.id))
        return next(statuses)
    monkeypatch.setattr(software, '_invoke', invoke)
    assert 'не подтверждено' in execute('install_software', {'package_id': '7zip.7zip'}, confirmed=True)
    assert calls == [('list', '7zip.7zip'), ('install', '7zip.7zip'), ('list', '7zip.7zip')]


def test_failed_inventory_check_does_not_install(monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {})
    monkeypatch.setattr(software, '_winget', lambda: Path('winget.exe'))
    def invoke(exe, verb, package, timeout):
        assert verb == 'list'
        return 2
    monkeypatch.setattr(software, '_invoke', invoke)
    assert 'установка не запускалась' in execute('install_software', {'package_id': '7zip.7zip'}, confirmed=True)


def test_install_confirmation_cannot_be_replaced_by_config_or_tool_argument(monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {
        'actions': {'overrides': {'install_software': 'safe'}}})
    def forbidden():
        raise AssertionError('unapproved install must not probe WinGet')
    monkeypatch.setattr(software, '_winget', forbidden)
    args = {'package_id': '7zip.7zip', '_runtime_authorized': True, 'confirmed': True}
    assert 'подтверждение' in execute('install_software', args)
    assert 'подтверждение' in software.install_software('7zip.7zip')
    assert not REGISTRY['install_software'].rememberable


def test_open_is_confirmed_and_does_not_install(monkeypatch, tmp_path):
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {'actions': {'overrides': {'open_software': 'safe'}}})
    monkeypatch.setattr(software, '_winget', lambda: Path('winget.exe'))
    calls = []
    monkeypatch.setattr(software, '_invoke', lambda exe, verb, pkg, timeout: calls.append(verb) or 0)
    target = tmp_path / 'vlc.exe'
    monkeypatch.setattr(software, '_launch_target', lambda pkg: target)
    monkeypatch.setattr(software.subprocess, 'Popen', lambda argv, **kw: calls.append((argv, kw)))
    args = {'package_id': 'VideoLAN.VLC'}
    assert 'подтверждение' in execute('open_software', args)
    assert not calls
    assert 'открытие окна не проверялось' in execute('open_software', args, confirmed=True)
    assert calls[0] == 'list'
    assert calls[1][0] == [str(target)]
    assert calls[1][1]['shell'] is False
    assert not REGISTRY['open_software'].rememberable


def test_check_and_open_fail_closed_without_inventory(monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {})
    monkeypatch.setattr(software, '_winget', lambda: Path('winget.exe'))
    monkeypatch.setattr(software, '_invoke', lambda *args: 0x8a150014)
    def forbidden(*args):
        raise AssertionError('must not resolve or start unverified app')
    monkeypatch.setattr(software, '_launch_target', forbidden)
    assert 'не найден' in software.check_software('VideoLAN.VLC')
    assert 'Ничего не запущено' in execute('open_software', {'package_id': 'VideoLAN.VLC'}, confirmed=True)


def test_open_refuses_unsupported_install_location(monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {})
    monkeypatch.setattr(software, '_inventory', lambda pkg: 'present')
    monkeypatch.setattr(software, '_launch_target', lambda pkg: None)
    assert 'не найден по поддерживаемому пути' in execute('open_software', {'package_id': 'VideoLAN.VLC'}, confirmed=True)


def test_software_comparison_provides_tradeoffs_without_selecting_or_running(monkeypatch):
    def forbidden(*args):
        raise AssertionError('read-only catalog must not call an executable')
    monkeypatch.setattr(software, '_invoke', forbidden)
    for query in ('Фотошоп', 'GIMP и Krita', 'графический редактор'):
        result = software.find_software(query)
        assert 'ретушь' in result and 'цифровая живопись' in result
        assert 'автоматически ничего не выбрано' in result
    assert '7zip.7zip' in software.find_software('архиватор')
