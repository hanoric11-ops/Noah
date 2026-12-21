import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from noah.brains.local_model_probe import probe_llamacpp


@pytest.mark.parametrize('code,model,content,expected', [
    (200, 'exact', 'OK', True), (200, 'other', 'OK', False),
    (200, 'exact', ' ', False), (200, 'exact', 'x' * 65536, False),
    (404, 'exact', 'OK', False), (307, 'exact', 'OK', False),
])
def test_loopback_completion_keeps_exact_id_and_rejects_bad_responses(code, model, content, expected, monkeypatch):
    seen = []
    monkeypatch.setenv('HTTP_PROXY', 'http://127.0.0.1:1')
    monkeypatch.setenv('NO_PROXY', '')

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            self.send_response(code)
            self.send_header('Location', '/should-not-follow')
            self.end_headers()
            self.wfile.write(json.dumps({'model': model, 'choices': [{'message': {'content': content}}]}).encode())

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            assert probe_llamacpp(f'http://127.0.0.1:{server.server_port}/v1', 'exact') is expected
        finally:
            server.shutdown()
            worker.join()
    assert len(seen) == 1
    path, payload = seen[0]
    assert path == '/v1/chat/completions'
    assert payload['model'] == 'exact'
    assert payload['stream'] is False and payload['max_tokens'] == 16


@pytest.mark.parametrize('url,model', [('http://example.org', 'exact'), ('http://10.0.0.1', 'exact'),
                                        ('http://127.0.0.1', 'auto'), ('http://127.0.0.1', ' exact')])
def test_no_requests_for_invalid_target(monkeypatch, url, model):
    monkeypatch.setattr('requests.Session', lambda: pytest.fail('must not open a session'))
    assert not probe_llamacpp(url, model)


@pytest.mark.parametrize('metadata,expected', [
    ({'details': {'format': 'gguf'}, 'model_info': {'general.architecture': 'qwen'}}, True),
    ({'details': {'format': 'gguf'}, 'model_info': {'general.architecture': 'qwen'},
      'remote_host': 'cloud.example'}, False),
    ({'details': {'format': 'gguf'}}, False),
])
def test_ollama_probe_requires_local_metadata_before_generation(metadata, expected):
    from noah.brains.local_model_probe import probe_ollama

    requests_seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests_seen.append((self.path, request))
            self.send_response(200)
            self.end_headers()
            body = (metadata if self.path == '/api/show' else
                    {'model': 'example:8b', 'done': True, 'message': {'content': 'OK'}})
            self.wfile.write(json.dumps(body).encode())

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            assert probe_ollama(base, 'example-cloud') is False
            assert probe_ollama(base, 'example:8b') is expected
        finally:
            server.shutdown()
            worker.join()
    assert [path for path, _ in requests_seen] == (['/api/show', '/api/chat'] if expected else ['/api/show'])
    assert all(body['model'] == 'example:8b' for _, body in requests_seen)
