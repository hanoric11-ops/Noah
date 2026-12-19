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


_LLAMA_DEFAULT = 'http://127.0.0.1:8080/v1'
_LLAMA_DEFAULTS = {'', _LLAMA_DEFAULT, 'http://localhost:8080/v1',
                   'http://127.0.0.1:8080', 'http://localhost:8080'}


def _llama_listener_urls() -> list[str]:
    """Find listeners owned by llama-server, without scanning the network."""
    import psutil

    urls: dict[tuple[int, int], str] = {}
    try:
        listeners = psutil.net_connections(kind='tcp')
    except (OSError, psutil.Error):
        return []
    names: dict[int, str] = {}
    for conn in listeners:
        if conn.status != psutil.CONN_LISTEN or not conn.pid or not conn.laddr:
            continue
        if conn.pid not in names:
            try:
                names[conn.pid] = psutil.Process(conn.pid).name().lower()
            except (OSError, psutil.Error):
                names[conn.pid] = ''
        if names[conn.pid] not in ('llama-server', 'llama-server.exe'):
            continue
        ip, port = conn.laddr
        if ip in ('0.0.0.0', '127.0.0.1'):
            urls[conn.pid, port] = f'http://127.0.0.1:{port}/v1'
        elif ip in ('::', '::1'):
            urls.setdefault((conn.pid, port), f'http://[::1]:{port}/v1')
    return sorted(set(urls.values()))


def discover_local_endpoint(engine: str, base_url: str, model: str = '') -> tuple[str, list[str]]:
    """Resolve the default llama.cpp slot to a live local server and its IDs."""
    base = base_url.strip().rstrip('/')
    if engine != 'llamacpp' or base not in _LLAMA_DEFAULTS:
        return base, discover_local_models(engine, base)

    return find_running_llama_endpoint(base, model) or (
        base or _LLAMA_DEFAULT, discover_local_models(engine, base))


def find_running_llama_endpoint(base: str, model: str = '') -> tuple[str, list[str]] | None:
    if base.strip().rstrip('/') not in _LLAMA_DEFAULTS:
        return None
    detected = _llama_listener_urls()
    live: list[tuple[str, list[str]]] = []
    for url in detected[:16]:
        try:
            models = discover_local_models('llamacpp', url, timeout=0.6)
        except (OSError, ValueError):
            continue
        if models:
            live.append((url, models))
    matching = [entry for entry in live if model in entry[1]]
    if len(matching) == 1:
        return matching[0]
    if len(live) == 1:
        return live[0]
    if len(live) > 1:
        raise ValueError('Найдено несколько llama-server: укажите адрес нужного сервера')
    return None
