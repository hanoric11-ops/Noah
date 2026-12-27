import base64
import json
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from threading import Thread
from types import SimpleNamespace

import pytest
import requests

from noah.actions.registry import execute

gmail = import_module('noah.actions.gmail')


@pytest.fixture
def gmail_api(monkeypatch):
    calls, responses, refreshes = [], [], []

    class Handler(BaseHTTPRequestHandler):
        def reply(self):
            size = int(self.headers.get('Content-Length', '0'))
            data = json.loads(self.rfile.read(size)) if size else None
            calls.append((self.command, self.path, self.headers.get('Authorization'), data))
            status, body = responses.pop(0) if responses else (500, {})
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        do_GET = do_POST = reply

        def log_message(self, *args):
            pass

    def refresh(url, **kwargs):
        refreshes.append((url, kwargs))
        return SimpleNamespace(status_code=200, json=lambda: {'access_token': 'updated'})

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        cfg = {'gmail': {'base_url': f'http://127.0.0.1:{server.server_port}/gmail/v1',
                         'access_token': 'expired', 'refresh_token': 'synthetic-refresh',
                         'client_id': 'fixture-id', 'client_secret': 'fixture-secret'}}
        monkeypatch.setattr('noah.config.load', lambda **_: cfg)
        monkeypatch.setattr(gmail, 'requests', SimpleNamespace(request=requests.request, post=refresh))
        try:
            yield calls, responses, refreshes, cfg['gmail']
        finally:
            server.shutdown()
            worker.join(timeout=5)


def test_gmail_confirmed_send_refreshes_once_after_401(gmail_api):
    calls, replies, refreshes, _ = gmail_api
    replies.extend([(401, {}), (200, {'id': 'message-id'})])
    params = {'action': 'send', 'to': 'reader@example.invalid', 'subject': 'Тема', 'text': '  Привет 🙂\n'}
    assert 'подтверждение' in gmail.gmail(**params)
    assert not calls
    assert 'отправлено' in execute('gmail', params, confirmed=True)
    assert len(refreshes) == 1 and refreshes[0][1]['allow_redirects'] is False
    assert [c[:3] for c in calls] == [
        ('POST', '/gmail/v1/users/me/messages/send', 'Bearer expired'),
        ('POST', '/gmail/v1/users/me/messages/send', 'Bearer updated'),
    ]
    assert calls[0][3] == calls[1][3]
    msg = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(calls[1][3]['raw']))
    assert msg['Subject'] == 'Тема'
    assert msg.get_content().startswith('  Привет 🙂')


def test_gmail_is_honest_about_malformed_responses_and_does_not_retry_500(gmail_api):
    calls, replies, refreshes, cfg = gmail_api
    cfg['user_email'] = 'owner@example.invalid'
    replies.extend([(200, {'emailAddress': 'owner@example.invalid', 'historyId': '42'}),
                    (200, {'messages': [None]}), (200, {}), (500, {})])
    assert 'owner@example.invalid' in gmail.gmail_status()
    assert calls[0][1] == '/gmail/v1/users/owner%40example.invalid/profile'
    assert 'некорректный список' in gmail.gmail_list_messages()
    assert 'не подтвердил' in gmail.gmail_send_message('reader@example.invalid', 'topic', 'body')
    assert 'HTTP 500' in gmail.gmail_send_message('reader@example.invalid', 'topic', 'body')
    assert len(calls) == 4 and not refreshes
    cfg['user_email'] = '..'
    assert 'некорректный Gmail user_email' in gmail.gmail_status()
    assert len(calls) == 4


def test_gmail_stops_after_second_401_and_never_refreshes_twice(gmail_api):
    calls, replies, refreshes, _ = gmail_api
    replies.extend([(401, {}), (401, {})])
    assert 'HTTP 401' in gmail.gmail_status()
    assert len(calls) == 2 and len(refreshes) == 1
