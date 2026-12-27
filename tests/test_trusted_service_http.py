from importlib import import_module
from types import SimpleNamespace

import pytest

from noah.trusted_service_http import check_service_base


@pytest.mark.parametrize('base', ['http://api.telegram.org', 'https://user:pass@api.telegram.org',
                                 'https://api.telegram.org/path?secret=synthetic', 'https://api.telegram.org:0'])
def test_credentialed_base_rejects_insecure_or_ambiguous_url(base):
    assert not check_service_base(base, 'fixture')[0]


@pytest.mark.parametrize('module,base', [('gmail', 'https://gmail.googleapis.com/gmail/v1'),
                                       ('discord', 'https://discord.com/api/v10'),
                                       ('telegram', 'https://api.telegram.org')])
def test_credentialed_api_refuses_redirect_and_scrubs_transport_error(monkeypatch, module, base):
    api = import_module(f'noah.actions.{module}')
    calls = []
    cfg = {'base': base, 'token': 'fake-secret', 'access_token': 'fake-secret', 'timeout': 1}
    def redirect(method, url, **kwargs):
        assert method == 'POST' and kwargs['allow_redirects'] is False
        calls.append(url)
        return SimpleNamespace(status_code=307)
    client = SimpleNamespace(request=redirect)
    if module == 'discord':
        import sys
        monkeypatch.setitem(sys.modules, 'requests', client)
    else:
        monkeypatch.setattr(api, 'requests', client)
    ok, data = api._api(cfg, 'POST', '/fake-secret')
    assert not ok and 'Перенаправление' in data['error'] and len(calls) == 1

    def broken(method, url, **kwargs):
        raise OSError(url)
    client.request = broken
    ok, data = api._api(cfg, 'POST', '/fake-secret')
    assert not ok and 'fake-secret' not in data['error']


def test_google_oauth_refresh_never_follows_redirect(monkeypatch):
    gmail = import_module('noah.actions.gmail')
    calls = []
    def post(url, **kwargs):
        assert kwargs['allow_redirects'] is False
        calls.append(url)
        return SimpleNamespace(status_code=307)
    monkeypatch.setattr(gmail, 'requests', SimpleNamespace(post=post))
    assert gmail._refresh_access({'refresh_token': 'fake', 'client_id': 'fake',
                                  'client_secret': 'fake', 'timeout': 1}) is None
    assert calls == ['https://oauth2.googleapis.com/token']


def test_failed_dlp_check_does_not_reach_telegram_api(monkeypatch):
    telegram = import_module('noah.actions.telegram')
    monkeypatch.setattr(telegram, '_cfg', lambda: {'token': 'fake', 'chat_id': '123'})
    monkeypatch.setattr('noah.supervisor.inspect_outgoing_text', lambda _: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(telegram, '_api', lambda *_a, **_kw: pytest.fail('DLP failure must stop sends'))
    assert 'проверка' in telegram.telegram_send_message('synthetic')
