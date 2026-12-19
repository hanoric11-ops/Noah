from types import SimpleNamespace

import pytest

from noah.brains.ollama_local import FallbackNeeded, OllamaProvider


def test_non_streaming_ollama_api_uses_plain_request(monkeypatch):
    model = 'qwen2.5:7b'
    provider = OllamaProvider('http://localhost:11434', model, num_ctx=99999, num_gpu=77)
    messages = [{'role': 'user', 'content': 'Reply with OK.'}]
    calls = []

    def post(payload, *, timeout):
        calls.append(payload)
        assert timeout == (5, 80)
        return SimpleNamespace(status_code=200, json=lambda: {'message': {'content': 'OK'}})

    monkeypatch.setattr(provider, '_post', post)
    assert provider.chat_for_api(messages) == 'OK'
    assert calls == [{'model': model, 'messages': messages, 'stream': False}]
    assert provider.chat_for_api(messages, temperature=0.2, max_tokens=40) == 'OK'
    assert calls[1]['options'] == {'temperature': 0.2, 'num_predict': 40}


def test_non_streaming_ollama_api_does_not_expose_upstream_body(monkeypatch):
    provider = OllamaProvider('http://localhost:11434', 'qwen2.5:7b')
    monkeypatch.setattr(provider, '_post', lambda *a, **kw: SimpleNamespace(status_code=500, text='private'))
    with pytest.raises(FallbackNeeded, match=r'^Ollama HTTP 500$'):
        provider.chat_for_api([])
