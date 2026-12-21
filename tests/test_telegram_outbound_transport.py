from types import SimpleNamespace

from noah.remote.telegram_bridge import send_telegram_file
from noah.supervisor import guard_outbound_url


def test_exact_outbound_does_not_inherit_parent_or_auto(monkeypatch):
    cfg = {'security': {'allowed_hosts_extra': ['owner.example.test'],
                        'allowed_hosts_auto': ['auto.example.test']},
           'telegram': {'base_url': 'https://configured.example.test'}}
    monkeypatch.setattr('noah.config.load', lambda **kw: cfg)
    monkeypatch.setattr('noah.supervisor.is_whitelist_locked', lambda: False)
    assert guard_outbound_url('https://api.telegram.org', exact_only=True)[0]
    assert guard_outbound_url('https://owner.example.test', exact_only=True)[0]
    assert guard_outbound_url('https://configured.example.test', exact_only=True)[0]
    assert not guard_outbound_url('https://sub.api.telegram.org', exact_only=True)[0]
    assert not guard_outbound_url('https://auto.example.test', exact_only=True)[0]


def test_upload_rejects_redirect_without_relaying_file(monkeypatch, tmp_path):
    p = tmp_path / 'fixture.txt'
    p.write_text('synthetic')
    monkeypatch.setattr('noah.tg_config.tg_cfg', lambda: {
        'token': 'synthetic-token', 'base': 'https://api.telegram.org', 'timeout': 30, 'chat_id': '123'})
    calls = []
    def post(url, **kw):
        assert kw['allow_redirects'] is False
        assert kw['files']['document'][1].read() == b'synthetic'
        calls.append(url)
        return SimpleNamespace(status_code=307)
    monkeypatch.setattr('requests.post', post)
    ok, message = send_telegram_file(p)
    assert not ok and 'перенаправление' in message and len(calls) == 1


def test_upload_transport_error_does_not_echo_bot_secret(monkeypatch, tmp_path):
    p = tmp_path / 'fixture.txt'
    p.write_text('synthetic')
    monkeypatch.setattr('noah.tg_config.tg_cfg', lambda: {
        'token': 'buried-secret', 'base': 'https://api.telegram.org', 'timeout': 30, 'chat_id': '123'})
    def post(url, **kw):
        raise OSError(url)
    monkeypatch.setattr('requests.post', post)
    ok, message = send_telegram_file(p)
    assert not ok and 'buried-secret' not in message
