from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from noah.actions import n8n
from noah.actions.registry import execute


def test_configured_webhook_via_real_loopback_http(monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append((self.path, self.headers.get('X-N8N-API-KEY'),
                          self.headers.get('Content-Length')))
            if self.path.endswith('/redirect'):
                self.send_response(307)
                self.send_header('Location', '/webhook/second')
            else:
                self.send_response(202)
            self.end_headers()

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            monkeypatch.setattr('noah.config.load', lambda **kw: {})
            monkeypatch.setattr(n8n, '_load_cfg', lambda: {'n8n': {
                'base_url': f'http://127.0.0.1:{server.server_port}', 'api_key': 'not-for-hooks',
                'webhooks': {'demo': 'first', 'redirect': 'redirect', 'bad': '../no'}}})
            action = 'n8n_run_configured'
            assert 'подтверждение' in execute(action, {'name_or_id': 'demo'})
            assert 'Нет разрешённого' in execute(action, {'name_or_id': 'bad'}, confirmed=True)
            assert 'принял запрос' in execute(action, {'name_or_id': 'demo'}, confirmed=True)
            assert '307' in execute(action, {'name_or_id': 'redirect'}, confirmed=True)
            assert calls == [('/webhook/first', None, '0'), ('/webhook/redirect', None, '0')]
        finally:
            server.shutdown()
            worker.join(timeout=2)


def test_unavailable_n8n_does_not_reuse_whitelist_error_from_previous_request(monkeypatch):
    from noah.actions import n8n
    from noah import supervisor
    supervisor._record_whitelist_block(host='previous.example.test', service='unrelated request',
                                       url='https://previous.example.test', decision='blocked')
    monkeypatch.setattr(n8n.requests, 'request', lambda *a, **kw: (_ for _ in ()).throw(n8n.requests.ConnectionError('refused')))
    status, message = n8n._api({'base': 'http://127.0.0.1:5678', 'key': '', 'timeout': 1}, '/api/v1/workflows')
    assert status == 0 and 'previous.example.test' not in message
    assert 'не подключён' in message or 'не запущен' in message


def test_n8n_execution_history_never_requests_workflow_payloads(monkeypatch):
    from noah.actions import n8n
    calls = []
    def api(cfg, path, **kw):
        calls.append((path, kw['params']))
        return 200, '[{"id":"1", "status":"success", "data":"private"}]'
    monkeypatch.setattr(n8n, '_api', api)
    result = n8n.executions('flow-1')
    assert 'success' in result and 'private' not in result
    assert calls[0][1]['includeData'] == 'false'


def test_n8n_status_does_not_echo_error_response_body(monkeypatch):
    from noah.actions import n8n
    monkeypatch.setattr(n8n, '_api', lambda *a, **kw: (403, '<html>internal details</html>'))
    assert 'HTTP 403' in n8n.list_workflows() and 'internal details' not in n8n.list_workflows()
    monkeypatch.setattr(n8n, '_api', lambda *a, **kw: (200, '{"data": [null]}'))
    assert 'формат' in n8n.executions('flow-1')


def test_n8n_rest_key_only_reaches_configured_loopback_api(monkeypatch):
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers.get('X-N8N-API-KEY')))
            if self.path.startswith('/api/'):
                self.send_response(307)
                self.send_header('Location', '/not-allowed')
            else:
                self.send_response(200)
            self.end_headers()
            if self.path == "/healthz/readiness":
                self.wfile.write(b'{"status":"ok"}')
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            cfg = {'base': f'http://127.0.0.1:{server.server_port}', 'key': 'fixture-key', 'timeout': 2}
            assert n8n._ping(cfg)
            assert n8n._api(cfg, '/api/v1/workflows') == (307, '')
            assert n8n._api(cfg, '/other')[0] == 0
            assert calls == [('/healthz/readiness', None), ('/api/v1/workflows', 'fixture-key')]
        finally:
            server.shutdown()
            worker.join(timeout=2)


def test_n8n_rest_blocks_key_for_remote_plain_http_and_policy_errors(monkeypatch):
    def unexpected(*a, **kw):
        raise AssertionError('no HTTP request expected')
    monkeypatch.setattr(n8n.requests, 'request', unexpected)
    cfg = {'base': 'http://example.invalid:5678', 'key': 'fixture-key', 'timeout': 1}
    assert n8n._api(cfg, '/api/v1/executions')[0] == 0
    monkeypatch.setattr('noah.trusted_service_http.check_service_base',
                        lambda *a: (_ for _ in ()).throw(OSError('fixture-key')))
    code, message = n8n._api(cfg, '/api/v1/executions')
    assert code == 0 and 'fixture-key' not in message


def test_connection_probe_requires_workflows_api_not_just_http(monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            key = self.headers.get('X-N8N-API-KEY')
            calls.append((self.path, key))
            code, content = {
                'fixture-valid': (200, b'{"data": []}'),
                'fixture-html': (200, b'<html>service landing page</html>'),
            }.get(key, (401, b'fixture private diagnostics'))
            self.send_response(code)
            self.end_headers()
            self.wfile.write(content)

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            assert n8n.probe_connection(base, 'fixture-valid') == (True, '')
            ok, message = n8n.probe_connection(base, 'fixture-html')
            assert not ok and 'JSON' in message
            ok, message = n8n.probe_connection(base, 'fixture-invalid')
            assert not ok and '401' in message and 'private diagnostics' not in message
        finally:
            server.shutdown()
            worker.join(timeout=2)
    assert [path for path, _ in calls] == ['/api/v1/workflows?limit=1'] * 3


def test_workflow_list_follows_cursor_on_same_endpoint_and_deduplicates(monkeypatch):
    import json
    from urllib.parse import parse_qs, urlsplit

    calls = []
    cursor = 'opaque+/=& value'

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            calls.append((url.path, params, self.headers.get('X-N8N-API-KEY')))
            if 'cursor' in params:
                data = {'data': [{'id': '1', 'name': 'First'}, {'id': '2', 'name': 'Second'}], 'nextCursor': None}
            else:
                data = {'data': [{'id': '1', 'name': 'First'}], 'nextCursor': cursor}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        monkeypatch.setattr(n8n, '_cfg', lambda: {
            'base': f'http://127.0.0.1:{server.server_port}', 'key': 'fixture', 'timeout': 2,
        })
        try:
            result = n8n.list_workflows()
        finally:
            server.shutdown()
            worker.join(timeout=2)
    assert result.count('First') == 1 and 'Second' in result and 'неполный' not in result
    assert calls == [
        ('/api/v1/workflows', {'active': ['true'], 'limit': ['100']}, 'fixture'),
        ('/api/v1/workflows', {'active': ['true'], 'limit': ['100'], 'cursor': [cursor]}, 'fixture'),
    ]


def test_workflow_list_retains_partial_results_when_cursor_repeats_or_request_fails(monkeypatch):
    first = (200, '{"data": [{"id":"1", "name":"First"}], "nextCursor":"fixture-cursor"}')
    for second, diagnostic in ((first, 'повторяющийся'), ((503, ''), '503')):
        replies = iter([first, second])
        monkeypatch.setattr(n8n, '_api', lambda *_a, **_kw: next(replies))
        result = n8n.list_workflows()
        assert result.count('First') == 1 and 'Список неполный' in result and diagnostic in result
        assert 'fixture-cursor' not in result


def test_workflow_list_stops_at_five_pages(monkeypatch):
    calls = []

    def api(_cfg, _path, *, params):
        calls.append(params.get('cursor'))
        page = len(calls)
        return 200, f'{{"data":[{{"id":"{page}"}}],"nextCursor":"{page}"}}'

    monkeypatch.setattr(n8n, '_api', api)
    assert 'лимит в 5 страниц' in n8n.list_workflows()
    assert calls == [None, '1', '2', '3', '4']


def test_n8n_api_caps_decompressed_responses(monkeypatch):
    import gzip

    monkeypatch.setattr(n8n, '_MAX_API_BODY_BYTES', 256)
    compressed = gzip.compress(b'{"data": [], "description":"' + b'x' * 4096 + b'"}')
    assert len(compressed) < 256

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Encoding', 'gzip')
            self.end_headers()
            self.wfile.write(compressed)

    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            cfg = {'base': f'http://127.0.0.1:{server.server_port}', 'key': '', 'timeout': 2}
            status, reason = n8n._api(cfg, '/api/v1/workflows')
            assert status == 0 and 'слишком большой' in reason
        finally:
            server.shutdown()
            worker.join(timeout=2)


def test_status_requires_readiness_json_not_an_arbitrary_http_response(monkeypatch):
    seen = []

    def check(cfg, path):
        seen.append((cfg['timeout'], path))
        return reply

    monkeypatch.setattr(n8n, '_api', check)
    for reply, expected in [((404, ''), False), ((200, '<html>login</html>'), False),
                            ((503, ''), False), ((200, '{"status":"ok"}'), True)]:
        assert n8n._ping({'timeout': 30}) is expected
    assert seen == [(5, '/healthz/readiness')] * 4


def test_setup_starts_one_local_process_on_configured_port(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    calls = []
    info = dict(alive=False, base_url='http://127.0.0.1:7001', has_n8n_cli=True, has_npx=False)
    monkeypatch.setattr(n8n, 'detect_n8n', lambda: info)
    monkeypatch.setattr(n8n, '_N8N_PROC', None)
    monkeypatch.setattr(n8n.shutil, 'which', lambda name: f'/fixture/{name}')

    def popen(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(pid=123, poll=lambda: None)

    monkeypatch.setattr(subprocess, 'Popen', popen)
    assert 'готовность ещё не проверена' in n8n.setup_n8n()
    assert 'уже запущен Ноем' in n8n.setup_n8n()
    info['base_url'] = 'https://remote.example.test'
    assert 'Внешний сервер' in n8n.setup_n8n()
    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert cmd == ['/fixture/n8n', 'start'] and not kwargs['shell']
    assert kwargs['env']['N8N_PORT'] == '7001'
    assert kwargs['env']['N8N_LISTEN_ADDRESS'] == '127.0.0.1'


def test_start_without_cli_does_not_download_and_install_reports_engine_error(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    calls = []
    monkeypatch.setattr(n8n, 'detect_n8n', lambda: {'alive': False, 'base_url': n8n.DEFAULT_BASE})
    monkeypatch.setattr(n8n.shutil, 'which', lambda name: None if name == 'n8n' else f'/fixture/{name}')
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **kw: calls.append((a, kw)))
    assert 'не скачивает' in n8n.setup_n8n('start')
    assert not calls

    def npm(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=1, stderr='EBADENGINE fixture private path', stdout='')

    monkeypatch.setattr(subprocess, 'run', npm)
    result = n8n.setup_n8n('install')
    assert 'несовместима' in result and 'private path' not in result
    assert calls == [['/fixture/npm', 'install', '--engine-strict', '-g', 'n8n']]


def test_n8n_status_reports_managed_process_exit(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(n8n, '_ping', lambda _: False)
    monkeypatch.setattr(n8n, '_load_rules', lambda: [])
    monkeypatch.setattr(n8n, '_N8N_PROC', SimpleNamespace(poll=lambda: 7))
    status = n8n.detect_n8n()
    assert not status['managed_running'] and status['managed_exit_code'] == 7
    assert 'завершился (код 7)' in n8n.format_n8n_status(status)


def test_automation_panel_lists_all_workflows_and_reads_execution_status(monkeypatch):
    import json
    from types import SimpleNamespace

    from noah.core_handlers.automation import handle_automation

    requests, events = [], []

    def api(_cfg, path, *, params):
        requests.append((path, params))
        if path.endswith('/workflows'):
            return 200, json.dumps({'data': [{'id': 'wf1', 'name': 'Draft', 'active': False},
                                             {'id': 'wf2', 'name': 'Running', 'active': True}]})
        return 200, json.dumps({'data': [{'id': 'ex1', 'status': 'success', 'data': 'fixture-private'}]})

    monkeypatch.setattr(n8n, '_api', api)
    bus = SimpleNamespace(send=events.append)
    handle_automation(None, bus, {'action': 'workflows'}, 'automation.action')
    assert 'Draft' in events[-1]['message'] and 'Running' in events[-1]['message']
    handle_automation(None, bus, {'action': 'executions', 'workflow_id': 'wf2'}, 'automation.action')
    assert 'success' in events[-1]['message'] and 'fixture-private' not in events[-1]['message']
    handle_automation(None, bus, {'action': 'executions'}, 'automation.action')
    assert 'Укажите ID' in events[-1]['message']
    assert requests == [('/api/v1/workflows', {'limit': 100}),
                        ('/api/v1/executions', {'workflowId': 'wf2', 'includeData': 'false', 'limit': 5})]


def test_n8n_webhook_uses_one_config_snapshot_and_does_not_revive_cleared_key(monkeypatch):
    config = {'n8n': {'base_url': 'http://127.0.0.1:5643', 'webhooks': {'job': 'fixture'},
                      'api_key': '', 'timeout': 'invalid'}, 'n8n_api_key': 'old-fixture-key'}
    reads = iter([config])
    monkeypatch.setattr(n8n, '_load_cfg', lambda: next(reads))
    assert n8n._webhook_target('job') == 'http://127.0.0.1:5643/webhook/fixture'
    assert n8n._cfg(config)['key'] == '' and n8n._cfg(config)['timeout'] == 30
    assert n8n._cfg({'n8n': 'malformed', 'n8n_api_key': 'legacy'})['key'] == 'legacy'
