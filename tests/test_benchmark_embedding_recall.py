from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread

import pytest

from scripts.benchmark_dialogue_memory import fixture
from scripts.benchmark_embedding_recall import LocalEmbeddings, benchmark


def test_embedding_protocol_and_scope_on_loopback():
    data = fixture()
    labels = {d['text']: d['id'] for d in data['documents']}
    labels.update({q['text']: q['expected'][0] if q['expected'] else 'unknown' for q in data['queries']})
    labels['Резервная копия фотографий другого профиля лежит в сейфе.'] = 'archive'
    ids = sorted(set(labels.values()))
    state = {'bad': False}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == '/v1/embeddings'
            assert self.headers.get('Authorization') is None
            req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            rows = [{'index': i, 'embedding': [int(label == labels[text]) for label in ids]}
                    for i, text in enumerate(req['input'])]
            if state['bad']:
                rows[-1]['index'] = 0
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({'model': req['model'], 'data': rows[::-1]}).encode())

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = LocalEmbeddings(f'http://127.0.0.1:{server.server_port}/v1', 'test-embed')
            report = benchmark(client, 0.7)
            assert report['groups']['paraphrase']['hits_at_3'] == 3
            assert report['groups']['negative']['negative_false_hits'] == 0
            assert report['profile_isolation'] and report['ephemeral_removal_verified']
            assert not report['deletion_verified']  # storage persistence isn't part of this benchmark
            state['bad'] = True
            with pytest.raises(ValueError, match='duplicate'):
                benchmark(client, 0.7)
        finally:
            server.shutdown()
            thread.join(timeout=2)


@pytest.mark.parametrize('url,model', [('http://example.org:8080', 'x'), ('http://127.0.0.1:8080', 'auto'),
                                     ('http://127.0.0.1:8080', 'x:cloud'), ('http://localhost:8080', 'x')])
def test_embedding_benchmark_rejects_nonliteral_or_nonexplicit_configuration(url, model):
    with pytest.raises(ValueError):
        LocalEmbeddings(url, model)
