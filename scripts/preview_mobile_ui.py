"""Serve the real mobile UI against isolated demonstration data, not a Noah instance."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, urlsplit

from noah.remote import _html_page


class Preview(BaseHTTPRequestHandler):
    def reply(self, body, content_type='application/json', status=200):
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', f'{content_type}; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/':
            self.reply("""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ной — мобильный интерфейс</title>
<style>
html,body{margin:0;background:#060914;min-height:100%;color:#e6eaff;font:15px system-ui}
main{min-height:100dvh;display:grid;place-content:center;justify-items:center;gap:12px}
p{margin:0;color:#a8b6db} iframe{display:block;width:min(405px,100vw);height:min(850px,calc(100dvh - 65px));
box-sizing:border-box;border:1px solid #46547a;border-radius:24px;background:#090d19}
@media(max-width:600px){main{display:block}p{display:none}iframe{width:100%;height:100dvh;border:0;border-radius:0}}
</style><main><p>Ной · интерактивное мобильное демо</p>
<iframe title="Мобильный интерфейс Ноя" src="/demo"></iframe></main></html>""", 'text/html')
            return
        if path in {'/demo', '/demo-qr'}:
            page = _html_page('preview-only', paired=path == '/demo-qr')
            page = page.replace('</body>', '''<script>
addLog('Что у меня на сегодня?', 'me');
addLog('На сегодня — 3 задачи\\n\\n✓ Встреча с командой в 11:00\\n✓ Отчёт по проекту до 17:00\\n✓ Купить продукты после работы', 'noah');
const sample = document.querySelector('#log .noah > span');
sample.innerHTML = '<strong style="font-size:16px">На сегодня — 3 задачи</strong>' +
  '<ul style="list-style:none;margin:11px 0 3px;padding:0;line-height:1.65">' +
  ['Встреча с командой в 11:00', 'Отчёт по проекту до 17:00', 'Купить продукты после работы'].map(line =>
    '<li><span style="color:#b8baff;background:#4544a1;display:inline-grid;place-items:center;width:15px;height:15px;border-radius:50%;font-size:11px;margin-right:6px">✓</span>' + line + '</li>').join('') + '</ul>';
const updateDemoConnection = setMobileConnection;
setMobileConnection = function(connected) {
  updateDemoConnection(connected);
  document.getElementById('mobileStatus').textContent = 'Демо · На связи';
};
setMobileConnection(true);
</script></body>''', 1)
            self.reply(page, 'text/html')
            return
        if path == '/api/share/' + quote('План на неделю.txt'):
            self.reply('Пример файла с полки Ноя.', 'text/plain')
            return
        samples = {
            '/api/sync': {'active_session': 'demo', 'sessions': [
                {'session': 'demo', 'title': 'Сегодня', 'messages': 2}]},
            '/api/events': {'events': []},
            '/api/confirms': {'items': []},
            '/api/hardware': {'profile': {'device': 'Демо', 'concise': True}},
            '/api/quick': {'quick': []},
            '/api/deck': {
                'media': {'title': 'Northern Lights', 'artist': 'Демо-трек', 'status': 'paused'},
                'home': {'tasks': [{'id': 'demo', 'title': 'Проверить планы на сегодня'}]},
            },
            '/api/share': {'files': [{'name': 'План на неделю.txt', 'size': 31}]},
        }
        if path in samples:
            self.reply(json.dumps({'ok': True, **samples[path]}))
        else:
            self.reply('{}', status=404)

    def do_POST(self):
        if urlsplit(self.path).path == '/api/chat':
            self.reply(json.dumps({'ok': True, 'session': 'demo',
                                   'answer': 'Это демонстрационный ответ. Запрос не отправлялся на ПК.'}))
        else:
            self.reply(json.dumps({'ok': False, 'error': 'Недоступно в демо'}), status=403)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    with ThreadingHTTPServer(('0.0.0.0', args.port), Preview) as server:
        server.serve_forever()
