from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread

from noah.actions import studio


def test_recover_comfy_job_without_reposting(tmp_path, monkeypatch):
    calls = []
    media = b'fixture-image'

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(('POST', self.path))
            self.rfile.read(int(self.headers['Content-Length']))
            self.reply(json.dumps({'prompt_id': 'known-job'}).encode())

        def do_GET(self):
            calls.append(('GET', self.path.split('?')[0]))
            if self.path.startswith('/view?'):
                self.reply(media)
            else:
                self.reply(json.dumps({'known-job': {'outputs': {'7': {'images': [
                    {'filename': '../bad.png'}, {'filename': 'known.png'}]}}}}).encode())

        def reply(self, payload):
            self.send_response(200)
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    monkeypatch.setattr(studio, '_history_dir', lambda: str(tmp_path))
    with HTTPServer(('127.0.0.1', 0), Handler) as server:
        cfg = {'comfy': f'http://127.0.0.1:{server.server_port}', 'timeout': 2}
        monkeypatch.setattr(studio, '_cfg', lambda: cfg)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            assert 'ожидание' in studio._run_workflow(cfg, {}, 'фото', wait_rounds=0)
            assert 'не нашёл' in studio.studio_collect_result('stranger-job')
            assert 'готово' in studio.studio_collect_result('known-job')
            assert 'готово' in studio.studio_collect_result('known-job')
            assert calls == [('POST', '/prompt'), ('GET', '/history/known-job'),
                             ('GET', '/view'), ('GET', '/history/known-job')]
            assert (tmp_path / 'comfy_outputs/known-job/known.png').read_bytes() == media
            assert len((tmp_path / 'history.jsonl').read_text().splitlines()) == 1
            assert 'не нашёл' in studio.studio_collect_result('other-server')
        finally:
            server.shutdown()
            worker.join(timeout=2)


def test_comfy_rejects_invalid_file_descriptors():
    for fn, sub in [('other.exe', ''), ('CON.png', ''), ('test.png', '../escape'),
                    ('sneaky.png:stream', ''), ('other.png', r'..\escape')]:
        assert not studio._valid_comfy_output(fn, sub, 'output')
    assert not studio._valid_comfy_output('example.png', '', 'input')


def test_pending_job_reports_queue_state_without_success(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from noah.core_handlers.studio import handle_studio

    cfg = {'comfy': 'http://127.0.0.1:8188', 'timeout': 2}
    monkeypatch.setattr(studio, '_history_dir', lambda: str(tmp_path))
    monkeypatch.setattr(studio, '_cfg', lambda: cfg)
    assert studio._save_comfy_job('local-id', {'base': cfg['comfy'], 'label': 'фото', 'prompt': ''})
    def api(cfg, method, path, **kwargs):
        assert method == 'GET'
        return True, {'queue_pending': [[0, 'another-id'], [1, 'local-id']]} if path == '/queue' else {}
    monkeypatch.setattr(studio, '_api', api)
    sent = []
    handle_studio(None, SimpleNamespace(send=sent.append),
                  {'type': 'studio.action', 'action': 'collect', 'prompt_id': 'local-id'})
    assert sent[-1]['ok'] is False
    assert 'ожидает в очереди' in sent[-1]['message']
