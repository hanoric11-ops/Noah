import pytest

import http.client

from noah import api_keys
from noah.remote import RemoteServer, _RemoteState


def request(server, path, header, token):
    conn = http.client.HTTPConnection('127.0.0.1', server.port, timeout=3)
    try:
        conn.request('GET', path, headers={header: token})
        response = conn.getresponse()
        response.read()
        return response.status
    finally:
        conn.close()


def test_listener_state_isolated_and_revocation_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, '_store_path', lambda: tmp_path / 'keys.json')
    monkeypatch.setattr(_RemoteState, 'start', lambda self: None)
    monkeypatch.setattr(_RemoteState, 'stop', lambda self: None)
    first = RemoteServer(port=0, token='admin-first', relay_cfg={'enabled': False})
    second = RemoteServer(port=0, token='admin-second', relay_cfg={'enabled': False})
    issued = api_keys.create_key('test', scopes=['models:read'])
    token = 'Bearer ' + issued['key']
    try:
        first.start()
        second.start()
        assert request(first, '/api/keys', 'X-Noah-Token', 'admin-first') == 200
        assert request(first, '/api/keys', 'X-Noah-Token', 'admin-second') == 401
        assert request(first, '/v1/models', 'Authorization', token) == 200
        assert api_keys.revoke_key(issued['id'])
        assert request(first, '/v1/models', 'Authorization', token) == 401
        first.stop()
        first.start()
        assert request(first, '/v1/models', 'Authorization', token) == 401
        assert request(second, '/api/keys', 'X-Noah-Token', 'admin-second') == 200
    finally:
        first.stop()
        second.stop()


@pytest.mark.parametrize('host, expected', [
    ('2001:db8::10', '[2001:db8::10]:9876'),
    ('[2001:db8::10]', '[2001:db8::10]:9876'),
    ('[2001:db8::10]:9999', '[2001:db8::10]:9999'),
    ('192.0.2.5', '192.0.2.5:9876'),
    ('desktop.local:9999', 'desktop.local:9999'),
])
def test_pairing_link_preserves_lan_port(host, expected):
    from urllib.parse import parse_qs, urlsplit
    from noah.remote import build_mobile_connect_uri

    uri = build_mobile_connect_uri(lan_host=host, port=9876, token='test-token')
    assert parse_qs(urlsplit(uri).query)['lan'] == [expected]


def test_pending_remote_port_does_not_redirect_pairing_from_live_listener(monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    from noah import config
    from noah.remote import build_mobile_connect_uri, effective_remote_port

    cfg = {'remote': {'port': 12345}}
    monkeypatch.setattr(config, 'load', lambda: cfg)
    monkeypatch.setattr(_RemoteState, 'start', lambda self: None)
    monkeypatch.setattr(_RemoteState, 'stop', lambda self: None)
    server = RemoteServer(port=0, token='test-token', relay_cfg={'enabled': False})
    try:
        server.start()
        cfg['remote']['port'] = 12345 if server.port != 12345 else 12346
        uri = build_mobile_connect_uri(lan_host='127.0.0.1', token='test-token')
        assert parse_qs(urlsplit(uri).query)['lan'] == [f'127.0.0.1:{server.port}']
        assert effective_remote_port(cfg) == server.port
        assert request(server, '/api/status', 'X-Noah-Token', 'test-token') == 200
    finally:
        server.stop()
    assert effective_remote_port(cfg) == cfg['remote']['port']
