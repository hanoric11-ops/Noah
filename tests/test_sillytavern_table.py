from base64 import b64decode
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

from PIL import Image
from noah import companions
from noah.actions.registry import execute


def test_local_model_probe_does_not_follow_redirect_or_guess(monkeypatch):
    base = {'provider': 'llamacpp', 'model': 'auto'}
    state = {'code': 200, 'models': ['local-one']}
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers.get('Authorization')))
            self.send_response(state['code'])
            self.send_header('Location', '/redirect-target')
            self.end_headers()
            self.wfile.write(json.dumps({'data': [{'id': name} for name in state['models']]}).encode())

    with HTTPServer(('127.0.0.1', 0), Handler) as srv:
        base['base_url'] = f'http://localhost:{srv.server_port}/v1'
        monkeypatch.setattr('noah.config.load', lambda **kw: {'brains': {'local': base}})
        thread = Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            assert companions.probe_sillytavern_model()['model'] == 'local-one'
            state['models'].append('another')
            assert not companions.probe_sillytavern_model()['ok']
            base['model'] = 'another'
            assert companions.probe_sillytavern_model()['model'] == 'another'
            state['code'] = 302
            assert not companions.probe_sillytavern_model()['ok']
            base['base_url'] = 'https://example.org/v1'
            assert not companions.probe_sillytavern_model()['ok']
            assert calls == [('/v1/models', None)] * 4
        finally:
            srv.shutdown()
            thread.join(timeout=2)


def test_table_exports_one_card_and_starts_only_after_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr('noah.config.load', lambda **kw: {})
    monkeypatch.setattr('noah.personas.get', lambda slug: {'name': 'Алиса', 'description': 'Описание',
                                                           'private_journal': 'not copied'})
    monkeypatch.setattr(companions, '_companions_dir', lambda: tmp_path)
    monkeypatch.setattr(companions, '_PROCS', {})
    monkeypatch.setattr(companions, 'probe_sillytavern_model', lambda: {'ok': True, 'model': 'local'})
    monkeypatch.setattr(companions, 'detect_sillytavern', lambda **kw: {
        'installed': True, 'running': False, 'install_dir': str(tmp_path), 'url': 'http://127.0.0.1:8000'})
    monkeypatch.setattr(companions.shutil, 'which', lambda x: '/usr/bin/node')
    calls = []
    def popen(argv, **kw):
        calls.append((argv, kw))
        return SimpleNamespace(pid=123, poll=lambda: None)
    monkeypatch.setattr(companions.subprocess, 'Popen', popen)
    action = 'sillytavern_table'
    assert 'подтверждение' in execute(action, {'persona_slug': 'alice'})
    assert not calls and not list(tmp_path.iterdir())
    result = json.loads(execute(action, {'persona_slug': 'alice'}, confirmed=True))
    assert result['ok'] and result['state'] == 'starting'
    argv, kwargs = calls[0]
    assert '--listen=false' in argv and kwargs['shell'] is False
    root = Path(result['data_root'])
    with Image.open(root / 'default-user/characters/noah-character.png') as image:
        card = json.loads(b64decode(image.info['chara']))
    assert card['data']['name'] == 'Алиса' and 'private_journal' not in card['data']
    assert not json.loads(execute(action, {'persona_slug': 'alice'}, confirmed=True))['ok']
    assert len(calls) == 1


def test_table_status_probes_only_tracked_loopback_and_never_follows_redirect(monkeypatch):
    state = {'http': 302, 'process': None}
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(state['http'])
            self.send_header('Location', '/not-reached')
            self.end_headers()
    monkeypatch.setattr(companions, '_PROCS', {})
    assert companions.sillytavern_table_status()['state'] == 'not_tracked'
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            companions._PROCS['sillytavern'] = {'isolated_table': True, 'port': server.server_port,
                                                'proc': SimpleNamespace(pid=17, poll=lambda: state['process'])}
            assert companions.sillytavern_table_status()['state'] == 'http_not_ready'
            state['http'] = 200
            assert companions.sillytavern_table_status()['state'] == 'http_ready'
            state['process'] = 2
            assert companions.sillytavern_table_status() == {'ok': False, 'state': 'exited', 'exit_code': 2}
            assert calls == ['/', '/']
        finally:
            server.shutdown()
            thread.join(timeout=2)
