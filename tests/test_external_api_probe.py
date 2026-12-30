import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError

import pytest

from scripts.check_external_api import check


@pytest.fixture
def api():
    events = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self, payload, content_type='application/json'):
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            events.append((self.path, self.headers.get('Authorization')))
            if self.headers.get('Authorization') == 'Bearer revoked-test-key':
                self.send_error(401)
                return
            if self.path == '/redirect/v1/models':
                self.send_response(302)
                self.send_header('Location', '/v1/models')
                self.end_headers()
                return
            self.reply(b'{"data":[{"id":"test-model"}]}')

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            events.append((self.path, self.headers.get('Authorization'), body['model']))
            if body['model'] == 'restricted-model':
                self.send_error(403)
                return
            if body.get('stream'):
                done = b'' if self.path.startswith('/truncated/') else b'data: [DONE]\n\n'
                self.reply(b'data: {"choices":[{"delta":{"content":"READY"}}]}\n\n' + done,
                           'text/event-stream')
            else:
                self.reply(b'{"choices":[{"message":{"content":"READY"}}]}')

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', events
        finally:
            server.shutdown()
            thread.join()


def test_probe_checks_catalog_chat_and_sse(api):
    base, events = api
    assert check(base + '/v1', 'test-model', 'test-key', timeout=3, allow_loopback=True) >= 0
    assert events == [('/v1/models', 'Bearer test-key'),
                      ('/v1/chat/completions', 'Bearer test-key', 'test-model'),
                      ('/v1/chat/completions', 'Bearer test-key', 'test-model')]


def test_probe_detects_truncated_stream(api):
    base, _ = api
    with pytest.raises(ValueError, match='missing text or the final'):
        check(base + '/truncated/v1', 'test-model', 'test-key', timeout=3, allow_loopback=True)


def test_probe_refuses_cleartext_and_does_not_follow_redirect(api):
    base, events = api
    with pytest.raises(ValueError, match='HTTPS is required'):
        check(base + '/v1', 'test-model', 'test-key', timeout=3)
    with pytest.raises(HTTPError) as caught:
        check(base + '/redirect/v1', 'test-model', 'test-key', timeout=3, allow_loopback=True)
    assert caught.value.code == 302
    assert events == [('/redirect/v1/models', 'Bearer test-key')]


def test_negative_probes_only_pass_for_expected_status(api):
    base, _ = api
    options = {'timeout': 3, 'allow_loopback': True}
    assert check(base + '/v1', 'test-model', 'revoked-test-key', expect='key-denied', **options) == 401
    assert check(base + '/v1', 'restricted-model', 'test-key', expect='model-denied', **options) == 403
    with pytest.raises(ValueError, match='unexpectedly succeeded'):
        check(base + '/v1', 'test-model', 'test-key', expect='key-denied', **options)
    with pytest.raises(HTTPError) as caught:
        check(base + '/redirect/v1', 'test-model', 'test-key', expect='key-denied', **options)
    assert caught.value.code == 302
