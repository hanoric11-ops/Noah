import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from scripts.benchmark_hindsight import LocalHindsight, run


def test_hindsight_fixture_over_loopback_with_cleanup():
    banks = {}
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            _, _, _, _, bank, *path = self.path.split('/')
            assert bank.startswith('noah-synthetic-')
            requests.append((self.command, path))
            assert self.headers.get('Authorization') is None
            raw = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            data = json.loads(raw) if raw else {}
            if self.command == 'PUT':
                banks[bank] = {}
                reply = {'name': bank}
            elif self.command == 'POST' and path == ['memories']:
                assert data['async'] is False
                banks[bank].update({item['document_id']: item['content'] for item in data['items']})
                reply = {'success': True, 'async': False, 'bank_id': bank, 'items_count': len(data['items'])}
            elif self.command == 'POST' and path == ['memories', 'recall']:
                reply = {'results': [{'document_id': key} for key in banks[bank]]}
            elif self.command == 'DELETE' and path:
                count = banks[bank].pop(path[1], None) is not None
                reply = {'success': True, 'document_id': path[1], 'memory_units_deleted': int(count)}
            else:
                assert self.command == 'DELETE'
                del banks[bank]
                reply = {'success': True}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        do_PUT = do_POST = do_DELETE = handle_request

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            report = run(LocalHindsight(f'http://127.0.0.1:{server.server_port}'))
        finally:
            server.shutdown()
            thread.join(timeout=2)
    assert report['profile_isolation'] and report['deletion_verified'] and report['other_profile_preserved']
    assert report['groups']['negative']['negative_false_hits'] == 3
    assert requests.count(('DELETE', [])) == 2
    assert not banks


@pytest.mark.parametrize('url', ['https://127.0.0.1:8888', 'http://localhost:8888',
                                'http://example.org:8888', 'http://user@127.0.0.1:8888'])
def test_hindsight_blocks_nonliteral_or_credentialed_origins(url):
    with pytest.raises(ValueError):
        LocalHindsight(url)
