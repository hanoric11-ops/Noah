import json
import sys
from pathlib import Path

import pytest

from noah.brains import llmfit


def payload(**model_updates):
    model = dict(name='Example/Model', best_quant='Q4_K_M', effective_context_length=8192,
                 fit_level='good', runtime='llamacpp', memory_required_gb=6.5, score=82)
    model.update(model_updates)
    return json.dumps({'system': {'ram_gb': 16}, 'models': [model]}).encode()


def test_recommendation_protocol(monkeypatch):
    calls = []

    def run(path, *args):
        calls.append((path, args))
        return b'llmfit 1.1.26\n' if args == ('--version',) else payload()

    monkeypatch.setattr(llmfit, '_run', run)
    assert llmfit.recommend(sys.executable) == (
        llmfit.Recommendation('Example/Model', 'Q4_K_M', 8192, 6.5, 'good', 82),
    )
    assert calls[1] == (Path(sys.executable), ('--no-dashboard', '--json', '--codes', 'recommend',
                        '-n', '10', '--runtime', 'llamacpp', '--min-fit', 'good'))


@pytest.mark.parametrize('data', [b'not-json', b'{"error":{}}', payload(score=float('nan')),
                                  payload(fit_level='marginal'), payload(runtime='mlx'),
                                  payload(effective_context_length=True), b'{"system":{},"models":[]}'])
def test_invalid_response_falls_back(monkeypatch, data):
    monkeypatch.setattr(llmfit, '_run', lambda path, *args:
                        b'llmfit 1.1.26' if args == ('--version',) else data)
    assert llmfit.recommend(sys.executable) is None


def test_no_execution_for_missing_path_and_no_recommendation_for_unknown_version(monkeypatch):
    calls = []

    def run(path, *args):
        calls.append(args)
        return b'llmfit 2.0.0'

    monkeypatch.setattr(llmfit, '_run', run)
    assert llmfit.recommend('llmfit') is None
    assert not calls
    assert llmfit.recommend(sys.executable) is None
    assert calls == [('--version',)]


def test_child_output_bound(monkeypatch):
    monkeypatch.setattr(llmfit, '_MAX_OUTPUT', 64)
    assert llmfit._run(Path(sys.executable), '-c', 'print("ok")').strip() == b'ok'
    with pytest.raises(ValueError, match='limit'):
        llmfit._run(Path(sys.executable), '-c', 'print("a" * 1000000)')


def test_child_timeout(monkeypatch):
    monkeypatch.setattr(llmfit, '_TIMEOUT', 0.1)
    with pytest.raises(ValueError, match='timeout'):
        llmfit._run(Path(sys.executable), '-c', 'import time; time.sleep(30)')


@pytest.mark.parametrize('engine,tag', [('ollama', 'example:8b'), ('llamacpp', 'Example/Model')])
def test_match_only_exact_ids_from_engine(engine, tag):
    estimate, = llmfit._parse(payload(ollama_name='example:8b'))
    candidates = [tag.lower() + '-backup', tag + ':latest', tag]
    assert llmfit.match_installed(engine, [estimate], candidates) == (
        llmfit.InstalledRecommendation(tag, estimate),
    )
    assert not llmfit.match_installed(engine, [estimate], candidates[:-1])
    assert not llmfit.match_installed(engine, [estimate], [])


def test_ambiguous_estimates_are_not_matched():
    first, = llmfit._parse(payload(ollama_name='example:8b'))
    second, = llmfit._parse(payload(name='Other/Model', ollama_name='example:8b'))
    assert not llmfit.match_installed('ollama', [first, second], ['example:8b'])
    assert len(llmfit.match_installed('ollama', [first, first], ['example:8b'])) == 1
    assert not llmfit.match_installed('cloud', [first], ['example:8b'])


@pytest.mark.parametrize('engine,route,inventory,tag', [
    ('ollama', '/api/tags', {'models': [{'name': 'example:8b'}, {'name': 'example:latest'}]}, 'example:8b'),
    ('llamacpp', '/v1/models', {'data': [{'id': 'Example/Model'}, {'id': 'Example/Model-v2'}]}, 'Example/Model'),
])
def test_match_against_real_local_http_inventory(engine, route, inventory, tag):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from noah.brains.local_catalog import discover_local_models

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != route:
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(inventory).encode())

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            models = discover_local_models(engine, f'http://127.0.0.1:{server.server_port}')
            estimates = llmfit._parse(payload(ollama_name='example:8b'))
            assert [item.model_id for item in llmfit.match_installed(engine, estimates, models)] == [tag]
        finally:
            server.shutdown()
            thread.join()
