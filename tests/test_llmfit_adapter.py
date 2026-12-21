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


@pytest.mark.parametrize('inventory,status', [(None, 'inventory_unavailable'),
                                               ([], 'not_installed'),
                                               (['example:8b'], 'matched')])
def test_recommendation_report_distinguishes_inventory_states(inventory, status):
    estimates = llmfit._parse(payload(ollama_name='example:8b'))
    report = llmfit.recommendation_report('ollama', estimates, inventory)
    assert report.status == 'ready'
    row, = report.rows
    assert row.status == status
    assert row.installed_model_id == ('example:8b' if status == 'matched' else None)
    assert row.estimate == estimates[0]


def test_recommendation_report_does_not_present_guess_or_ambiguous_id():
    first, = llmfit._parse(payload(ollama_name='example:8b'))
    second, = llmfit._parse(payload(name='Another/Model', ollama_name='example:8b'))
    unmapped, = llmfit._parse(payload())
    report = llmfit.recommendation_report('ollama', [first, first, second, unmapped], ['example:8b'])
    assert [row.status for row in report.rows] == ['ambiguous', 'ambiguous', 'no_engine_id']
    assert all(row.installed_model_id is None for row in report.rows)
    assert llmfit.recommendation_report('ollama', None, []).status == 'llmfit_unavailable'
    assert llmfit.recommendation_report('ollama', [], []).status == 'no_recommendations'
    assert llmfit.recommendation_report('cloud', [first], []).status == 'unsupported_engine'


def test_read_only_screen_report_keeps_estimates_when_inventory_fails(monkeypatch):
    from noah.brains import local_catalog

    monkeypatch.setattr(llmfit, 'recommend', lambda _: llmfit._parse(payload(ollama_name='example:8b')))

    def offline(*selection):
        assert selection == ('ollama', 'http://127.0.0.1:11434', 'manual-model')
        raise OSError('offline')

    monkeypatch.setattr(local_catalog, 'discover_local_endpoint', offline)
    text = llmfit.report_text(llmfit.inspect_local_models('/trusted/llmfit', 'ollama',
                                                        'http://127.0.0.1:11434', 'manual-model'))
    assert 'Каталог сервера недоступен' in text
    assert '8 192 токенов' in text and '≈ 6.5 ГБ' in text
    assert 'Текущая модель не изменена' in text


def test_read_only_screen_report_does_not_probe_server_without_estimates(monkeypatch):
    from noah.brains import local_catalog

    monkeypatch.setattr(llmfit, 'recommend', lambda _: None)
    monkeypatch.setattr(local_catalog, 'discover_local_endpoint', lambda *_: pytest.fail('unexpected probe'))
    assert 'llmfit недоступен' in llmfit.report_text(llmfit.inspect_local_models('', 'ollama', '', 'auto'))


def test_real_child_does_not_inherit_credentials_proxies_or_remote_hosts(monkeypatch):
    isolated = ['OPENAI_API_KEY', 'LMSTUDIO_API_KEY', 'OLLAMA_HOST', 'VLLM_HOST',
                'HTTPS_PROXY', 'http_proxy', 'LD_PRELOAD']
    for name in isolated:
        monkeypatch.setenv(name, 'must-not-reach-child')
    output = llmfit._run(Path(sys.executable), '-c',
                         'import os, json; print(json.dumps(sorted(os.environ)))')
    env_names = json.loads(output)
    assert not set(isolated).intersection(env_names)
    assert 'PATH' in env_names


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX executable fixture')
def test_screen_report_runs_executable_protocol_end_to_end(tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    binary = tmp_path / 'llmfit fixture'
    binary.write_text(f'#!{sys.executable}\nimport sys\n'
                      'if sys.argv[1:] == ["--version"]:\n'
                      '    print("llmfit 1.1.26")\n'
                      'else:\n'
                      '    assert "recommend" in sys.argv and "--codes" in sys.argv\n'
                      f'    sys.stdout.buffer.write({payload(ollama_name="example:8b")!r})\n')
    binary.chmod(0o700)

    class Inventory(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == '/api/tags'
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"models":[{"name":"example:8b"}]}')

        def do_POST(self):
            assert self.path == '/api/show'
            assert json.loads(self.rfile.read(int(self.headers['Content-Length']))) == {'model': 'example:8b'}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"model_info":{"general.architecture":"example","example.context_length":4096}}')

    with ThreadingHTTPServer(('127.0.0.1', 0), Inventory) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            report = llmfit.inspect_local_models(str(binary), 'ollama',
                                                f'http://127.0.0.1:{server.server_port}', 'manual')
            text = llmfit.report_text(report)
            assert 'Совпала с установленной (example:8b)' in text
            assert 'Предел установленной модели: 4096' in text
        finally:
            server.shutdown()
            thread.join()


def test_context_check_uses_detected_endpoint_and_only_first_exact_match(monkeypatch):
    from noah.brains import local_catalog, local_context

    first, = llmfit._parse(payload())
    second, = llmfit._parse(payload(name='Example/Second'))
    monkeypatch.setattr(llmfit, 'recommend', lambda _: (first, second))
    endpoint = 'http://127.0.0.1:9875/v1'
    monkeypatch.setattr(local_catalog, 'discover_local_endpoint',
                        lambda *_: (endpoint, ['Example/Model', 'Example/Second']))
    calls = []

    def context(*args):
        calls.append(args)
        return 4096, 2048

    monkeypatch.setattr(local_context, 'detect_context', context)
    text = llmfit.report_text(llmfit.inspect_local_models('/llmfit', 'llamacpp', '', 'manual'))
    assert calls == [('llamacpp', endpoint, 'Example/Model')]
    assert 'Предел установленной модели: 4096' in text
    assert 'Текущий контекст сервера: 2048' in text
    assert 'выше подтверждённого предела' in text


def test_manual_probe_target_requires_local_llamacpp_exact_match():
    from dataclasses import replace

    estimates = llmfit._parse(payload())
    report = llmfit.recommendation_report('llamacpp', estimates, ['Example/Model'])
    local = replace(report, endpoint='http://127.0.0.1:9875/v1')
    assert llmfit.manual_probe_target('llamacpp', local) == (local.endpoint, 'Example/Model')
    assert llmfit.manual_probe_target('cloud', local) is None
    assert llmfit.manual_probe_target('ollama', local) == (local.endpoint, 'Example/Model')
    assert llmfit.manual_probe_target('llamacpp', replace(local, endpoint='http://10.0.0.1')) is None
    assert llmfit.manual_probe_target('llamacpp', replace(local, rows=())) is None


def test_recommendation_to_confirmed_probe_against_one_http_server(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from noah.brains.local_model_probe import probe_llamacpp

    model_id = 'Example/Model'
    seen = []
    monkeypatch.setattr(llmfit, 'recommend', lambda _: llmfit._parse(payload()))

    class Server(BaseHTTPRequestHandler):
        def _reply(self, data):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            seen.append(self.path)
            if self.path == '/v1/models':
                self._reply({'data': [{'id': model_id, 'meta': {'n_ctx_train': 4096}}]})
            elif self.path == '/props':
                self._reply({'default_generation_settings': {'n_ctx': 2048}})
            else:
                self.send_error(404)

        def do_POST(self):
            seen.append(self.path)
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert request['model'] == model_id
            self._reply({'model': model_id, 'choices': [{'message': {'content': 'OK'}}]})

    with ThreadingHTTPServer(('127.0.0.1', 0), Server) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            endpoint = f'http://127.0.0.1:{server.server_port}/v1'
            report = llmfit.inspect_local_models('/trusted/llmfit', 'llamacpp', endpoint, 'manual')
            assert 'выше подтверждённого предела' in llmfit.report_text(report)
            target = llmfit.manual_probe_target('llamacpp', report)
            assert target == (endpoint, model_id)
            assert '/v1/chat/completions' not in seen
            assert probe_llamacpp(*target)
            assert seen.count('/v1/chat/completions') == 1
        finally:
            server.shutdown()
            thread.join()


def test_estimated_generation_speed_and_explicit_local_choices():
    import json
    from dataclasses import replace
    raw = {'name': 'Example/A', 'best_quant': 'Q4', 'effective_context_length': 4096,
           'fit_level': 'good', 'runtime': 'llamacpp', 'memory_required_gb': 4,
           'score': 80, 'estimated_tps': 17.25}
    parsed = llmfit._parse(json.dumps({'system': {'ram_gb': 16}, 'models': [raw]}).encode())
    assert parsed[0].estimated_tps == 17.25
    report = llmfit.recommendation_report('llamacpp', [*parsed, replace(parsed[0], catalog_name='Example/B')],
                                          ['Example/A', 'Example/B'])
    report = replace(report, endpoint='http://127.0.0.1:8080/v1')
    assert llmfit.selectable_model_ids('llamacpp', report) == ('Example/A', 'Example/B')
    report = replace(report, server_model_ids=('local-alias.gguf', 'auto', 'x:cloud'))
    assert llmfit.installed_choice_ids('llamacpp', report) == ('Example/A', 'Example/B', 'local-alias.gguf')
    assert '17.2 ток/с (не замер)' in llmfit.report_text(report)
    raw['estimated_tps'] = 'not a speed'
    assert llmfit._parse(json.dumps({'system': {'ram_gb': 16}, 'models': [raw]}).encode())[0].estimated_tps is None


def test_discovery_uses_absolute_path_not_current_directory(tmp_path, monkeypatch):
    import os
    name = 'llmfit.exe' if os.name == 'nt' else 'llmfit'
    monkeypatch.chdir(tmp_path)
    (tmp_path / name).touch(mode=0o755)
    monkeypatch.setenv('PATH', '.')
    assert llmfit.discover_executable() is None
    monkeypatch.setenv('PATH', str(tmp_path))
    assert llmfit.discover_executable() == (tmp_path / name).resolve()


def test_missing_executable_still_lists_server_models(monkeypatch):
    from noah.brains import local_catalog
    endpoint = 'http://127.0.0.1:11434'
    monkeypatch.setattr(local_catalog, 'discover_local_endpoint', lambda *_: (endpoint, ['qwen3:4b']))
    report = llmfit.inspect_local_models(None, 'ollama', endpoint, 'auto')
    assert report.status == 'llmfit_unavailable'
    assert llmfit.installed_choice_ids('ollama', report) == ('qwen3:4b',)


def test_report_ranks_hardware_candidates_and_labels_unverified_install_options():
    slow = llmfit.Recommendation('Catalog/Slow', 'Q4', 4096, 5, 'perfect', 90, 'slow:4b', 10)
    fast = llmfit.Recommendation('Catalog/Fast', 'Q4', 4096, 4, 'good', 80, 'fast:3b', 20)
    unknown = llmfit.Recommendation('Catalog/Unknown', 'Q4', 4096, 4, 'good', 85, 'unknown:cloud')
    report = llmfit.recommendation_report('ollama', [slow, unknown, fast], ['slow:4b'])
    text = llmfit.report_text(report, 'ollama')
    assert 'Самая быстрая из показанных: Catalog/Fast' in text
    assert text.index('Catalog/Fast\n') < text.index('Catalog/Slow\n') < text.index('Catalog/Unknown\n')
    assert 'Вариант установки в Ollama: fast:3b' in text
    assert 'Вариант установки в Ollama: slow:4b' not in text
    assert 'unknown:cloud' not in text
    assert 'Совместимость с железом: отлично.' in text
    assert 'Расчётная скорость: нет данных.' in text
