from types import SimpleNamespace

from noah.brains.local_context import context_presets, detect_context


def reply(payload):
    return SimpleNamespace(status_code=200, json=lambda: payload)


def test_ollama_uses_selected_model_architecture(monkeypatch):
    def post(url, **kwargs):
        assert url == 'http://localhost:11434/api/show'
        assert kwargs['json'] == {'model': 'qwen:latest'}
        assert kwargs['allow_redirects'] is False
        return reply({'model_info': {'general.architecture': 'qwen2', 'qwen2.context_length': 32768,
                                    'vision.context_length': 4096}})

    monkeypatch.setattr('requests.post', post)
    assert detect_context('ollama', 'http://localhost:11434', 'qwen:latest') == (32768, None)


def test_llamacpp_distinguishes_model_limit_from_running_slot(monkeypatch):
    replies = {'http://localhost:8080/v1/models': reply({'data': [{'id': 'local', 'meta': {'n_ctx_train': 32768}}]}),
               'http://localhost:8080/props': reply({'default_generation_settings': {'n_ctx': 4096}})}
    monkeypatch.setattr('requests.get', lambda url, **kw: replies[url])
    assert detect_context('llamacpp', 'http://localhost:8080/v1', 'local') == (32768, 4096)
    replies['http://localhost:8080/v1/models'] = reply({'data': [{'id': 'local'}]})
    assert detect_context('llamacpp', 'http://localhost:8080/v1', 'auto') == (None, 4096)


def test_presets_include_exact_non_power_of_two_model_limit():
    assert context_presets(6000)[-3:] == [2048, 4096, 6000]
    assert max(context_presets(8192)) == 8192
    assert max(context_presets(None)) == 32768
