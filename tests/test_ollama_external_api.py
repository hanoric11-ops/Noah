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


@pytest.mark.parametrize('retry_content', ['OK', ''])
def test_ollama_thinking_only_retries_once_without_leaking_reasoning(monkeypatch, retry_content):
    provider = OllamaProvider('http://localhost:11434', 'qwen3.5:4b')
    requests = []

    def post(payload, *, timeout):
        requests.append(payload)
        message = {'thinking': 'private reasoning', 'content': retry_content if len(requests) == 2 else ''}
        return SimpleNamespace(status_code=200, json=lambda: {'message': message})

    monkeypatch.setattr(provider, '_post', post)
    if retry_content:
        assert provider.chat_for_api([], max_tokens=8) == 'OK'
    else:
        with pytest.raises(FallbackNeeded, match=r'^Ollama returned no text$'):
            provider.chat_for_api([], max_tokens=8)
    assert len(requests) == 2
    assert requests[1] == {**requests[0], 'think': False}
    assert requests[1]['options']['num_predict'] == 8


def test_ollama_strict_template_gets_one_leading_system_message():
    provider = OllamaProvider('http://localhost:11434', 'qwen3.5:4b')
    provider._resolved_model = 'qwen3.5:4b'
    messages = [
        {'role': 'system', 'content': 'Base instructions'},
        {'role': 'user', 'content': 'Question'},
        {'role': 'assistant', 'content': '', 'tool_calls': [{'name': 'lookup', 'args': {}}]},
        {'role': 'tool', 'content': 'Result'},
        {'role': 'system', 'content': 'Additional context'},
    ]
    for stream in (False, True):
        actual = provider._build_payload(messages, tools=None, stream=stream)['messages']
        assert [m['role'] for m in actual] == ['system', 'user', 'assistant', 'tool']
        assert actual[0]['content'].startswith('Base instructions\n\nAdditional context')
        assert actual[2]['tool_calls'][0]['function']['name'] == 'lookup'
    assert messages[-1]['role'] == 'system'
