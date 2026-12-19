from types import SimpleNamespace

import pytest

from noah import api_keys
from noah.brains.local_catalog import api_model_providers, discover_local_models


@pytest.mark.parametrize(('engine', 'base', 'path', 'data', 'expected'), [
    ('ollama', 'http://localhost:11434', '/api/tags',
     {'models': [{'name': 'qwen:latest'}, {'name': 'auto'}], 'data': [{'id': 'bonsai'}]}, ['qwen:latest']),
    ('llamacpp', 'http://localhost:8080/v1/', '/v1/models',
     {'data': [{'id': 'bonsai'}, {'id': 'bonsai'}], 'models': [{'name': 'qwen:latest'}]}, ['bonsai']),
    ('llamacpp', 'http://localhost:8080', '/v1/models', {'data': []}, []),
])
def test_engine_queries_only_its_own_endpoint(monkeypatch, engine, base, path, data, expected):
    def get(url, **kwargs):
        assert url == base.rstrip('/').removesuffix('/v1') + path
        assert kwargs['allow_redirects'] is False
        return SimpleNamespace(status_code=200, json=lambda: data)

    monkeypatch.setattr('requests.get', get)
    assert discover_local_models(engine, base) == expected


def test_local_key_is_pinned_to_exact_model_and_engine(tmp_path, monkeypatch):
    import noah.brains.local_catalog as catalog

    monkeypatch.setattr(api_keys, '_store_path', lambda: tmp_path / 'keys.json')
    key = api_keys.create_key('app', models=['qwen:latest'], model_engine='ollama')
    context = api_keys.authenticate(key['key'])
    assert context['model_engine'] == 'ollama'
    with pytest.raises(ValueError):
        api_keys.create_key('invalid', models=['auto'], model_engine='ollama')
    local = SimpleNamespace(base_url='http://localhost:11434', requested_model='auto', _resolved_model='other')
    router = SimpleNamespace(local=local, cloud=SimpleNamespace(model='qwen:latest'))
    monkeypatch.setattr(catalog, 'discover_local_models', lambda *_: ['qwen:latest'])
    bound = api_model_providers(router, {'provider': 'ollama'}, model_engine='ollama')['qwen:latest']
    assert bound is not local and bound.requested_model == 'qwen:latest' and bound._resolved_model is None
    assert local.requested_model == 'auto'
    assert api_model_providers(router, {'provider': 'llamacpp'}, model_engine='ollama') == {}
    monkeypatch.setattr(catalog, 'discover_local_models', lambda *_: [])
    assert api_model_providers(router, {'provider': 'ollama'}, model_engine='ollama') == {}


def test_legacy_alias_resolves_only_configured_local_inference(monkeypatch):
    from noah import config
    from noah.brains import local_catalog
    from noah.remote import _Handler

    local = {'provider': 'ollama', 'preferred_model': 'second'}
    monkeypatch.setattr(config, 'load', lambda: {'brains': {'local': local, 'cloud': {'enabled': True, 'model': 'second'}}})
    monkeypatch.setattr(local_catalog, 'discover_local_models', lambda *_: ['first', 'second'])
    provider = _Handler._openai_local_alias(None)
    assert provider.requested_model == 'second'
    local['preferred_model'] = 'not-installed'
    assert _Handler._openai_local_alias(None) is None
    local['preferred_model'] = 'auto'
    assert _Handler._openai_local_alias(None).requested_model == 'first'


def test_llama_discovery_respects_manual_url_and_uses_advertised_model(monkeypatch):
    from noah.brains import local_catalog as catalog

    url = 'http://127.0.0.1:9821/v1'
    monkeypatch.setattr(catalog, '_llama_listener_urls', lambda: [url])
    monkeypatch.setattr(catalog, 'discover_local_models', lambda engine, base, **kw: [base])
    assert catalog.discover_local_endpoint('llamacpp', '') == (url, [url])
    manual = 'http://localhost:9822/v1'
    assert catalog.discover_local_endpoint('llamacpp', manual) == (manual, [manual])
    monkeypatch.setattr(catalog, '_llama_listener_urls', lambda: [url, manual])
    with pytest.raises(ValueError, match='несколько'):
        catalog.discover_local_endpoint('llamacpp', '')
    assert catalog.discover_local_endpoint('llamacpp', '', manual) == (manual, [manual])


def test_ensure_reuses_detected_llama_without_local_gguf(monkeypatch):
    from noah import config, llama_server, modelstore
    from noah.brains import local_catalog

    url = 'http://127.0.0.1:9821/v1'
    monkeypatch.setattr(config, 'load', lambda: {'brains': {'local': {
        'enabled': True, 'provider': 'llamacpp', 'model': 'auto'}}})
    monkeypatch.setattr(local_catalog, '_llama_listener_urls', lambda: [url])
    monkeypatch.setattr(local_catalog, 'discover_local_models', lambda *args, **kwargs: ['real-model'])
    monkeypatch.setattr(modelstore, 'model_path_for_selected', lambda: pytest.fail('must reuse server'))
    result = llama_server.ensure_for_config()
    assert result['started'] and result['base_url'] == url
    assert result['discovered_models'] == ['real-model']


def test_llama_discovery_only_uses_matching_process_loopback_listeners(monkeypatch):
    import psutil
    from noah.brains import local_catalog

    def listener(pid, ip, port):
        return SimpleNamespace(pid=pid, status=psutil.CONN_LISTEN, laddr=(ip, port))

    monkeypatch.setattr(psutil, 'net_connections', lambda **_: [
        listener(1, '::', 9000), listener(1, '0.0.0.0', 9000),
        listener(2, '127.0.0.1', 9001), listener(1, '192.168.1.8', 9002),
    ])
    monkeypatch.setattr(psutil, 'Process', lambda pid: SimpleNamespace(
        name=lambda: 'llama-server.exe' if pid == 1 else 'other.exe'))
    assert local_catalog._llama_listener_urls() == ['http://127.0.0.1:9000/v1']
