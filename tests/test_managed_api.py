import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from noah import api_keys
from noah.remote.funnel_gateway import FunnelGateway
from noah.remote.managed_api import read_profile
from noah.remote.relay_client import RelayTunnelClient
from relay.noah_relay import NoahRelayServer


def test_device_profile(tmp_path):
    path = tmp_path / 'device.json'
    profile = {'url': 'https://api.example.com', 'node': 'a' * 32, 'secret': 'x' * 43}
    path.write_text(json.dumps(profile))
    assert read_profile(path) == tuple(profile.values())
    for url in ('https://localhost', 'https://api.example.com/panel', 'http://api.example.com'):
        path.write_text(json.dumps({**profile, 'url': url}))
        with pytest.raises(ValueError):
            read_profile(path)


def test_managed_relay_roundtrip(tmp_path, monkeypatch):
    pytest.importorskip('websockets.sync.client')
    monkeypatch.setattr(api_keys, '_store_path', lambda: tmp_path / 'keys.json')
    issued = api_keys.create_key('client', scopes=['models:read'])

    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == '/v1/models'
            assert self.headers['Authorization'] == f'Bearer {issued["key"]}'
            assert self.headers.get('X-Noah-Token') is None
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"data":[]}')

    async def scenario():
        secret = 's' * 43
        client = None
        upstream = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        gateway = FunnelGateway(upstream.server_port, port=0)
        for server in (upstream, gateway):
            threading.Thread(target=server.serve_forever, daemon=True).start()
        registry = tmp_path / 'registry.json'
        relay = NoahRelayServer(host='127.0.0.1', port=0, api_nodes={}, enrollment_file=registry)
        await relay.start()
        url = f'http://127.0.0.1:{relay.actual_port}'

        async def request(path, key='wrong', *, method='GET', body=b''):
            reader, writer = await asyncio.open_connection('127.0.0.1', relay.actual_port)
            writer.write((f'{method} {path} HTTP/1.1\r\nHost: localhost\r\n'
                          f'Authorization: Bearer {key}\r\nContent-Length: {len(body)}\r\n\r\n').encode() + body)
            await writer.drain()
            try:
                return await asyncio.wait_for(reader.read(), 3)
            finally:
                writer.close()
                await writer.wait_closed()

        try:
            enrolled = await request('/api/device/enroll', method='POST',
                                     body=json.dumps({'secret': secret}).encode())
            assert b'201' in enrolled.splitlines()[0]
            node = json.loads(enrolled.split(b'\r\n\r\n', 1)[1])['node']
            assert json.loads(registry.read_text()) == {node: secret}
            client = RelayTunnelClient(url=url, node_id=node, secret=secret,
                                       local_token='not-panel-token', local_port=gateway.server_port)
            assert client.start()
            for _ in range(100):
                if client.connected:
                    break
                await asyncio.sleep(0.03)
            assert client.connected, client.last_error
            path = f'/n/{node}/v1/models'
            assert b'404' in (await request(f'/n/{node}/api/keys')).splitlines()[0]
            assert b'404' in (await request(path + '?token=x')).splitlines()[0]
            denied = await request(path)
            assert b'401' in denied.splitlines()[0]
            assert b'X-Noah-Relay-Auth: denied' in denied
            assert (await request(path, issued['key'])).endswith(b'{"data":[]}')
            assert api_keys.revoke_key(issued['id'])
            assert b'401' in (await request(path, issued['key'])).splitlines()[0]
        finally:
            if client is not None:
                await asyncio.to_thread(client.stop)
            await relay.stop()
            for server in (gateway, upstream):
                await asyncio.to_thread(server.shutdown)
                server.server_close()

    asyncio.run(scenario())


def test_automatic_enrollment_is_opt_in_bounded_and_repeatable(tmp_path):
    path = tmp_path / 'registry.json'
    nodes = {}
    body = json.dumps({'secret': 'a' * 43}).encode()
    assert NoahRelayServer(api_nodes=nodes)._enroll_api_node(body)[0] == 404
    relay = NoahRelayServer(api_nodes=nodes, enrollment_file=path, enrollment_limit=1)
    status, result = relay._enroll_api_node(body)
    assert status == 201
    assert json.loads(path.read_text()) == {result['node']: 'a' * 43}
    restarted = NoahRelayServer(api_nodes=json.loads(path.read_text()), enrollment_file=path, enrollment_limit=1)
    assert restarted._enroll_api_node(body) == (200, result)
    assert restarted._enroll_api_node(json.dumps({'secret': 'b' * 43}).encode())[0] == 429
    assert restarted._enroll_api_node(b'[]')[0] == 400


def test_enrollment_client_retries_with_same_identity(tmp_path, monkeypatch):
    import hashlib
    from noah.remote import managed_api

    attempts = []

    class Connection:
        def __init__(self, host, port, timeout):
            assert host == 'api.example.com'

        def request(self, method, path, body, headers):
            assert (method, path) == ('POST', '/api/device/enroll')
            attempts.append(json.loads(body)['secret'])

        def getresponse(self):
            if len(attempts) == 1:
                raise TimeoutError
            node = hashlib.sha256(b'noah-managed-api-v1\0' + attempts[-1].encode()).hexdigest()[:32]
            from types import SimpleNamespace
            return SimpleNamespace(status=201, read=lambda _: json.dumps({'node': node}).encode())

        def close(self):
            pass

    monkeypatch.setattr(managed_api.http.client, 'HTTPSConnection', Connection)
    path = tmp_path / 'managed_api.json'
    with pytest.raises(TimeoutError):
        managed_api.enroll_device(path, 'https://api.example.com')
    assert not path.exists()
    managed_api.enroll_device(path, 'https://api.example.com')
    assert attempts[0] == attempts[1] == read_profile(path)[2]
    assert not path.with_name(path.name + '.pending').exists()


def test_readiness_checks_websocket_origin_and_local_api():
    from types import SimpleNamespace
    from noah.remote.managed_api import check_models_denial

    class Connection:
        def __init__(self, status, marker=None, body=b'{}'):
            self.response = SimpleNamespace(status=status, getheader=lambda _: marker, read=lambda _: body)
            self.closed = False

        def request(self, method, path, headers):
            assert method == 'GET' and path.endswith('/models')
            assert 'Authorization' not in headers

        def getresponse(self):
            return self.response

        def close(self):
            self.closed = True

    path = '/n/device/v1/models'
    genuine = Connection(401, 'denied')
    assert check_models_denial(genuine, path, via_relay=True) and genuine.closed
    assert not check_models_denial(Connection(401), path, via_relay=True)
    assert not check_models_denial(Connection(200, 'denied'), path, via_relay=True)
    assert check_models_denial(Connection(401, body=b'{"error":{"code":"invalid_api_key"}}'),
                               '/v1/models', via_relay=False)
    assert not check_models_denial(Connection(401, body=b'<html>Login</html>'), '/v1/models', via_relay=False)


def test_address_hidden_after_disconnect_until_reverified(tmp_path):
    from noah.remote.managed_api import ManagedApi

    path = tmp_path / 'managed_api.json'
    path.write_text(json.dumps({'url': 'https://api.example.com', 'node': 'a' * 32, 'secret': 's' * 43}))
    service = ManagedApi(path, 8800)
    try:
        assert not service.base_url
        service.client.connected = True
        service.client.last_connected_ts = 1
        assert not service.base_url
        service._verified_connection = 1
        address = service.base_url
        assert address == f'https://api.example.com/n/{"a" * 32}/v1'
        service.client.connected = False
        assert not service.base_url
        service.client.last_connected_ts = 2
        service.client.connected = True
        assert not service.base_url
        service._verified_connection = 2
        assert service.base_url == address
    finally:
        service.gateway.server_close()


def test_https_enrollment_and_chat_with_local_backend(tmp_path, monkeypatch):
    """Exercise real sockets, TLS validation, WSS, and both public API routes."""
    import http.client
    import shutil
    import ssl
    import subprocess

    from noah.remote import managed_api

    pytest.importorskip('websockets.sync.client')
    openssl = shutil.which('openssl')
    if not openssl:
        pytest.skip('openssl is needed to generate the test TLS certificate')
    cert, key = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True, timeout=15)
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(cert, key)
    client_tls = ssl.create_default_context(cafile=str(cert))
    monkeypatch.setenv('SSL_CERT_FILE', str(cert))
    monkeypatch.setattr(api_keys, '_store_path', lambda: tmp_path / 'keys.json')
    issued = api_keys.create_key('client', scopes=['models:read', 'chat:complete'], models=['local-test'])
    seen = []

    class LocalApi(BaseHTTPRequestHandler):
        def reply(self, status, body):
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            if not self.headers.get('Authorization'):
                self.reply(401, {'error': {'code': 'invalid_api_key'}})
            else:
                self.reply(200, {'data': [{'id': 'local-test'}]})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append((self.path, data['model'], self.headers.get('X-Noah-Token')))
            self.reply(200, {'choices': [{'message': {'content': 'answer from local stub'}}]})

    async def scenario():
        upstream = ThreadingHTTPServer(('127.0.0.1', 0), LocalApi)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        relay = NoahRelayServer(host='127.0.0.1', port=0, api_nodes={}, enrollment_file=tmp_path / 'registry.json')
        relay._server = await asyncio.start_server(relay._handle_conn, '127.0.0.1', 0, ssl=server_tls)
        origin = f'https://localhost:{relay.actual_port}'
        profile = tmp_path / 'managed_api.json'
        service = None
        # Production rejects private relay origins. Only substitute that guard for this test server.
        monkeypatch.setattr(managed_api, 'external_api_relay_base', lambda raw: raw if raw == origin else '')

        def request(method, path, body=None):
            conn = http.client.HTTPSConnection('localhost', relay.actual_port, context=client_tls, timeout=5)
            try:
                conn.request(method, path, body=body, headers={
                    'Authorization': f'Bearer {issued["key"]}', 'Content-Type': 'application/json',
                })
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        try:
            await asyncio.to_thread(managed_api.enroll_device, profile, origin)
            service = managed_api.ManagedApi(profile, upstream.server_port)
            service.start()
            for _ in range(100):
                if service.base_url:
                    break
                await asyncio.sleep(0.1)
            assert service.base_url, (service.status, service.client.last_error)
            base = service.base_url.removeprefix(origin)
            assert await asyncio.to_thread(request, 'GET', base + '/models') == (200, {'data': [{'id': 'local-test'}]})
            body = json.dumps({'model': 'local-test', 'messages': [{'role': 'user', 'content': 'hello'}], 'stream': False})
            status, chat = await asyncio.to_thread(request, 'POST', base + '/chat/completions', body)
            assert status == 200 and chat['choices'][0]['message']['content'] == 'answer from local stub'
            assert seen == [('/v1/chat/completions', 'local-test', None)]
        finally:
            if service:
                await asyncio.to_thread(service.stop)
            await relay.stop()
            await asyncio.to_thread(upstream.shutdown)
            upstream.server_close()

    asyncio.run(scenario())
