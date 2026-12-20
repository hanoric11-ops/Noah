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


def test_restart_on_new_port_keeps_existing_listener_on_bind_failure(monkeypatch):
    from unittest.mock import Mock
    from noah import remote

    relay = Mock(return_value={})
    monkeypatch.setattr(remote, 'configure_relay', relay)
    monkeypatch.setattr(_RemoteState, 'start', lambda self: None)
    monkeypatch.setattr(_RemoteState, 'stop', lambda self: None)
    original = RemoteServer(port=0, token='original', relay_cfg={'enabled': False})
    replacement = RemoteServer(port=0, token='original', relay_cfg={
        'enabled': True, 'url': 'https://relay.example', 'secret': 'test',
    })
    try:
        original.start()
        collision = RemoteServer(port=original.port, token='different', relay_cfg={'enabled': False})
        assert 'не удалось запустить' in collision.start()
        assert not collision.listening and original.listening
        assert remote.effective_remote_port({}) == original.port
        assert request(original, '/api/status', 'X-Noah-Token', 'original') == 200
        relay.assert_not_called()

        # Start on another port, then shut down the original listener. Even an
        # overlap must not unset the new server or its relay target.
        replacement.start()
        assert replacement.listening and replacement.port != original.port
        original.stop()
        assert remote.effective_remote_port({}) == replacement.port
        assert relay.call_args.kwargs['local_port'] == replacement.port
        assert request(replacement, '/api/status', 'X-Noah-Token', 'original') == 200
    finally:
        original.stop()
        replacement.stop()


def test_fresh_process_uses_saved_remote_port_for_listener_and_pairing(tmp_path, monkeypatch):
    import os
    import socket
    import subprocess
    import sys
    from pathlib import Path
    from noah import config

    config_path = tmp_path / 'settings.json'
    monkeypatch.setenv('NOAH_CONFIG_PATH', str(config_path))
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
        cfg = config.load()
        cfg.setdefault('remote', {})['port'] = port
        config.save(cfg)

    subprocess.run([sys.executable, '-c', '''
import http.client
import sys
from urllib.parse import parse_qs, urlsplit
from noah import config, remote

expected = int(sys.argv[1])
cfg = config.load()
assert cfg['remote']['port'] == expected
remote._RemoteState.start = lambda self: None
remote._RemoteState.stop = lambda self: None
server = remote.RemoteServer(port=cfg['remote']['port'], token='test-token',
                             relay_cfg={'enabled': False})
try:
    server.start()
    assert server.listening and server.port == expected
    uri = remote.build_mobile_connect_uri(lan_host='127.0.0.1', token='test-token')
    host = parse_qs(urlsplit(uri).query)['lan'][0]
    assert host == f'127.0.0.1:{expected}'
    conn = http.client.HTTPConnection(host, timeout=3)
    try:
        conn.request('GET', '/api/status', headers={'X-Noah-Token': 'test-token'})
        assert conn.getresponse().status == 200
    finally:
        conn.close()
finally:
    server.stop()
''', str(port)], cwd=Path(__file__).resolve().parents[1], env=os.environ.copy(), check=True, timeout=20)
