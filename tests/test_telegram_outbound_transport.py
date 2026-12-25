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


def test_telegram_http_round_trip_batches_replies_and_persists_cursor(tmp_path, monkeypatch):
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from urllib.parse import parse_qs, urlsplit

    from noah.actions import telegram as actions
    from noah.gateway import GatewayRouter

    calls, replies, uploads, dispatches = [], [], [], []
    result = {'unexpected': 'shape'}

    class BotAPI(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def answer(self, data):
            payload = json.dumps({'ok': True, 'result': data}).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path.endswith('/getMe'):
                self.answer({'username': 'fixture_bot', 'id': 7})
                return
            calls.append(parse_qs(url.query))
            self.answer(result)

        def do_POST(self):
            data = self.rfile.read(int(self.headers['Content-Length']))
            if self.path.endswith('/sendDocument'):
                uploads.append(data)
            else:
                replies.append(json.loads(data))
            self.answer({'message_id': 1})

    with ThreadingHTTPServer(('127.0.0.1', 0), BotAPI) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        cfg = {'telegram': {'bot_token': 'fixture-token', 'chat_id': '42',
                            'base_url': f'http://127.0.0.1:{server.server_port}', 'timeout': 'bad'}}
        monkeypatch.setattr('noah.config.load', lambda **_: cfg)
        long_reply = '```python\n' + ('😀 строка  \n' * 900) + '```'
        gateway = GatewayRouter(data_dir=tmp_path)

        def dispatch(channel, sender, text, **_):
            dispatches.append((channel, sender, text))
            return {'ok': True, 'reply': long_reply}

        monkeypatch.setattr(gateway, 'dispatch_incoming', dispatch)
        try:
            assert '@fixture_bot' in actions.telegram_status()
            assert not gateway.poll_telegram_once(core=object())['ok']
            assert not gateway._load_cursors().get('telegram_offset')
            message = {'from': {'id': 42}, 'chat': {'id': 42}, 'text': 'Контроль'}
            result = [{'update_id': 12, 'message': message}, {}, None,
                      {'update_id': 11, 'message': {'from': 'bad'}}, {'update_id': 12, 'message': message}]
            assert gateway.poll_telegram_once(core=object())['processed'] == 1
            assert dispatches == [('telegram', '42', 'Контроль')]
            assert ''.join(reply['text'] for reply in replies) == long_reply
            assert all(reply['chat_id'] == '42' and len(reply['text'].encode('utf-16-le')) // 2 <= 4000 for reply in replies)
            fresh_gateway = GatewayRouter(data_dir=tmp_path)
            assert fresh_gateway.poll_telegram_once(core=object())['processed'] == 0
            assert calls[-1]['offset'] == ['13']
            path = tmp_path / 'fixture.txt'
            path.write_bytes(b'loopback-file-fixture')
            assert send_telegram_file(path)[0]
            assert len(uploads) == 1 and b'loopback-file-fixture' in uploads[0]
        finally:
            server.shutdown()
            worker.join(timeout=5)
