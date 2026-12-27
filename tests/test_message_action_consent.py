from importlib import import_module

import pytest

from noah.actions.registry import REGISTRY, effective_risk, execute


@pytest.mark.parametrize('module,action,operation,helper,args', [
    ('gmail', 'gmail', 'send', 'gmail_send_message', {'to': 'test@example.invalid', 'text': 'synthetic'}),
    ('email_imap', 'mail', 'send', 'mail_send', {'to': 'test@example.invalid', 'text': 'synthetic'}),
    ('discord', 'discord', 'send', 'discord_send_message', {'channel_id': '123', 'text': 'synthetic'}),
    ('telegram', 'telegram', 'send', 'telegram_send_message', {'chat_id': '123', 'text': 'synthetic'}),
    ('telegram', 'telegram', 'send_file', 'send_telegram_file', {'chat_id': '123', 'file_path': 'example.txt'}),
])
def test_external_write_facades_require_fresh_confirmation(monkeypatch, module, action, operation, helper, args):
    facade = import_module(f'noah.actions.{module}')
    target = import_module('noah.remote.telegram_bridge') if operation == 'send_file' else facade
    calls = []

    def fake(*pos, **kw):
        calls.append((pos, kw))
        return (True, 'stubbed') if operation == 'send_file' else 'stubbed'

    monkeypatch.setattr(target, helper, fake)
    cfg = {'actions': {'overrides': {action: 'safe'}}}
    monkeypatch.setattr('noah.config.load', lambda **kwargs: cfg)
    params = {'action': f' {operation.upper()} ', **args}
    assert effective_risk(action, params, cfg) == 'confirm'
    assert not REGISTRY[action].rememberable
    assert 'подтверждение' in getattr(facade, action)(**params)
    assert 'подтверждение' in execute(action, {**params, '_runtime_authorized': True})
    assert not calls
    assert execute(action, params, confirmed=True) == 'stubbed'
    assert len(calls) == 1
    assert 'подтверждение' in execute(action, params)
    assert len(calls) == 1


@pytest.mark.parametrize('module,action', [('gmail', 'gmail'), ('email_imap', 'mail'),
                                         ('discord', 'discord'), ('telegram', 'telegram')])
def test_read_status_does_not_require_send_confirmation(monkeypatch, module, action):
    facade = import_module(f'noah.actions.{module}')
    monkeypatch.setattr(facade, f'{action}_status', lambda **kwargs: 'read only')
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {})
    assert execute(action, {'action': 'status'}) == 'read only'


def test_gmail_serializes_unicode_without_accepting_multiline_headers(monkeypatch):
    import base64
    from email import policy
    from email.parser import BytesParser
    gmail = import_module('noah.actions.gmail')
    calls = []
    monkeypatch.setattr(gmail, '_cfg', lambda: {'user': 'me'})
    monkeypatch.setattr(gmail, '_api', lambda *a, **kw: (calls.append(kw['json']['raw']) or True, {'id': 'fixture-message'}))
    monkeypatch.setattr('noah.config.load', lambda **kwargs: {})
    args = {'action': 'send', 'to': 'reader@example.invalid', 'text': 'Привет!', 'subject': 'Тема'}
    assert 'недопустимый' in execute('gmail', {**args, 'subject': 'Тема\r\nBcc: copy@example.invalid'}, confirmed=True)
    assert 'недопустимый' in execute('gmail', {**args, 'to': 'reader@example.invalid\nBcc: copy@example.invalid'}, confirmed=True)
    assert not calls
    assert 'отправлено' in execute('gmail', args, confirmed=True)
    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(calls[0]))
    assert str(message['Subject']) == 'Тема'
    assert message.get_content().strip() == 'Привет!' and message['Bcc'] is None
