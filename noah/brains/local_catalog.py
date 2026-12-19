"""Live model inventory for the selected local inference engine."""
from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def local_catalog_url(engine: str, base_url: str) -> str:
    base = base_url.strip()
    if not base:
        base = 'http://127.0.0.1:8080/v1' if engine == 'llamacpp' else 'http://localhost:11434'
    parsed = urlsplit(base)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None:
        raise ValueError('Invalid local engine URL')
    if parsed.query or parsed.fragment:
        raise ValueError('Invalid local engine URL')
    path = parsed.path.rstrip('/')
    if path.endswith('/v1'):
        path = path[:-3]
    endpoint = '/v1/models' if engine == 'llamacpp' else '/api/tags'
    return urlunsplit((parsed.scheme, parsed.netloc, path + endpoint, '', ''))


def discover_local_models(engine: str, base_url: str, *, timeout: float = 2) -> list[str]:
    """Return IDs advertised by this server only; no catalog or auto fallback."""
    import requests

    if engine not in ('ollama', 'llamacpp'):
        raise ValueError('Unknown local engine')
    response = requests.get(local_catalog_url(engine, base_url), timeout=timeout, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f'Model inventory returned HTTP {response.status_code}')
    payload = response.json()
    key, field = ('data', 'id') if engine == 'llamacpp' else ('models', 'name')
    if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
        raise ValueError('Invalid model inventory')
    names = {}
    for item in payload[key]:
        model = item.get(field) if isinstance(item, dict) else None
        if isinstance(model, str) and model.strip() and model.strip().lower() not in ('auto', 'noah-local'):
            names[model.strip()] = None
    return list(names)


def api_model_providers(router, local_cfg: dict, *, model_engine: str = "") -> dict:
    """Bind each advertised ID to a provider with that exact model selected."""
    from copy import copy

    mapping = {}
    cloud = router.cloud
    cloud_model = str(cloud.model or '').strip() if cloud is not None else ''
    if not model_engine and cloud_model and cloud_model.lower() not in ('auto', 'noah-local'):
        mapping[cloud_model] = cloud
    if router.local is None:
        return mapping
    engine = str(local_cfg.get('provider') or 'ollama').lower()
    if model_engine and engine != model_engine:
        return mapping
    try:
        models = discover_local_models(engine, router.local.base_url)
    except (OSError, ValueError):
        return mapping
    for model in models:
        provider = copy(router.local)
        if engine == 'llamacpp':
            provider.model = model
        else:
            provider.requested_model = model
        provider._resolved_model = None
        mapping[model] = provider
    return mapping
