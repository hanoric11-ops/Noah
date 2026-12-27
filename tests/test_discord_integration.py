import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from threading import Thread

import pytest

from noah.actions.registry import execute

discord = import_module('noah.actions.discord')


@pytest.fixture
def api(monkeypatch):
    requests = []
    responses = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self):
            size = int(self.headers.get('Content-Length', '0'))
            payload = json.loads(self.rfile.read(size)) if size else None
            requests.append((self.command, self.path, self.headers.get('Authorization'), payload))
            status, body = responses.pop(0) if responses else (500, {})
            self.send_response(status)
            if status == 302:
                self.send_header('Location', '/unexpected')
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        do_GET = do_POST = reply

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        cfg = {'discord': {'bot_token': 'fixture-token', 'channel_id': '123',
                           'base_url': f'http://127.0.0.1:{server.server_port}/api/v10'}}
        monkeypatch.setattr('noah.config.load', lambda **_: cfg)
        try:
            yield requests, responses
        finally:
            server.shutdown()
            worker.join(timeout=5)


def test_discord_real_http_status_history_and_confirmed_send(api):
    calls, replies = api
    replies.extend([(200, {'username': 'fixture', 'id': '11'}),
                    (200, [{'id': '22', 'content': 'Привет', 'author': {'username': 'reader'}}]),
                    (200, {'id': '33', 'channel_id': '123'})])
    assert 'подключение OK' in discord.discord_status()
    assert 'reader: Привет' in discord.discord_get_messages(limit=999)
    text = '  строка 🙂\n@everyone\n'
    params = {'action': 'send', 'text': text}
    assert 'подтверждение' in discord.discord(**params)
    assert 'отправлено' in execute('discord', params, confirmed=True)
    assert calls == [
        ('GET', '/api/v10/users/@me', 'Bot fixture-token', None),
        ('GET', '/api/v10/channels/123/messages?limit=100', 'Bot fixture-token', None),
        ('POST', '/api/v10/channels/123/messages', 'Bot fixture-token',
         {'content': text, 'allowed_mentions': {'parse': []}}),
    ]


def test_discord_rejects_invalid_input_and_does_not_claim_malformed_success(api):
    calls, replies = api
    assert 'channel_id' in discord.discord_get_messages('not-a-channel')
    assert 'limit' in discord.discord_get_messages(limit='bad')
    assert 'лимит' in discord.discord_send_message('🙂' * 1001)
    assert not calls
    replies.extend([(200, []), (200, [None]), (200, {'id': '33', 'channel_id': '456'}),
                    (302, {'message': 'private response detail'})])
    assert 'некорректный профиль' in discord.discord_status()
    assert 'некорректный список' in discord.discord_get_messages()
    assert 'не подтвердил' in discord.discord_send_message('normal text')
    error = discord.discord_status()
    assert 'Перенаправление' in error and 'private response detail' not in error
    assert len(calls) == 4


def test_discord_config_reads_once_and_cleared_credentials_override_legacy(monkeypatch):
    count = []

    def load():
        count.append(1)
        return {'discord_bot_token': 'old-token', 'discord_channel_id': '123',
                'discord': {'bot_token': '', 'channel_id': '', 'timeout': 'bad'}}

    monkeypatch.setattr('noah.config.load', load)
    cfg = discord._cfg()
    assert count == [1]
    assert (cfg['token'], cfg['channel'], cfg['timeout']) == ('', '', 15)


def test_discord_legacy_config_migrates_before_defaults(tmp_path, monkeypatch):
    from noah import config

    path = tmp_path / 'config.json'
    monkeypatch.setattr(config, 'CONFIG_PATH', path)
    legacy = {'discord_bot_token': 'fixture-token', 'discord_channel_id': '123'}
    path.write_text(json.dumps(legacy), encoding='utf-8')
    assert discord._cfg()['token'] == 'fixture-token'
    assert discord._cfg()['channel'] == '123'
    path.write_text(json.dumps({**legacy, 'discord': {'bot_token': '', 'channel_id': ''}}), encoding='utf-8')
    assert discord._cfg()['token'] == ''
    assert discord._cfg()['channel'] == ''
