"""Discover model context limits and offer conventional token presets."""
from __future__ import annotations

from .local_catalog import local_catalog_url


def _tokens(value) -> int | None:
    return value if type(value) is int and value > 0 else None


def context_presets(limit: int | None) -> list[int]:
    ceiling = min(limit, 2**20) if limit is not None else 32768
    values = [2**power for power in range(8, 21) if 2**power <= ceiling]
    if limit is not None and ceiling == limit and limit not in values:
        values.append(limit)
    return values


def detect_context(engine: str, base_url: str, model: str) -> tuple[int | None, int | None]:
    """Return (model maximum, running server allocation), separately."""
    import requests

    if engine not in ('ollama', 'llamacpp'):
        raise ValueError('Unknown local engine')
    catalog_url = local_catalog_url(engine, base_url)
    if engine == 'ollama':
        if not model or model.lower() == 'auto':
            raise ValueError('Select an explicit Ollama model')
        response = requests.post(catalog_url.removesuffix('/tags') + '/show', json={'model': model},
                                 timeout=3, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f'Ollama HTTP {response.status_code}')
        info = response.json().get('model_info') or {}
        arch = info.get('general.architecture')
        if isinstance(arch, str):
            return _tokens(info.get(f'{arch}.context_length')), None
        limits = {_tokens(value) for key, value in info.items() if key.endswith('.context_length')}
        limits.discard(None)
        return (next(iter(limits)) if len(limits) == 1 else None), None

    response = requests.get(catalog_url, timeout=3, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f'llama.cpp HTTP {response.status_code}')
    rows = [row for row in response.json().get('data', []) if isinstance(row, dict) and row.get('id')]
    row = (rows[0] if len(rows) == 1 else {}) if model.lower() in ('', 'auto') else next(
        (row for row in rows if row['id'] == model), {})
    if not row:
        raise ValueError('Select a model advertised by llama.cpp')
    meta = row.get('meta') or {}
    maximum = _tokens(meta.get('n_ctx_train'))
    # /props reports the current slot allocation, not the training limit.
    running = None
    if len(rows) == 1:
        try:
            props = requests.get(catalog_url.removesuffix('/v1/models') + '/props', timeout=2, allow_redirects=False)
            if props.status_code == 200:
                running = _tokens((props.json().get('default_generation_settings') or {}).get('n_ctx'))
        except (OSError, ValueError, AttributeError):
            pass
    return maximum, running
