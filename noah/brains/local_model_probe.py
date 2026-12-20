"""Explicit llama.cpp smoke probe; not an automatic selector."""
from __future__ import annotations

import ipaddress
import json
from urllib.parse import urlsplit

from .local_catalog import local_catalog_url

_MAX_RESPONSE = 64 * 1024


def loopback_completion_url(base_url: str) -> str | None:
    try:
        catalog = local_catalog_url('llamacpp', base_url)
        parsed = urlsplit(catalog)
        host = parsed.hostname
        if host == 'localhost':
            port = f':{parsed.port}' if parsed.port is not None else ''
            catalog = parsed._replace(netloc=f'127.0.0.1{port}').geturl()
        elif not ipaddress.ip_address(host or '').is_loopback:
            return None
        return catalog.removesuffix('/models') + '/chat/completions'
    except ValueError:
        return None


def probe_llamacpp(base_url: str, model_id: str) -> bool:
    """Test one explicitly selected loopback model with a fixed prompt.

    Call only after consent: a server may load the model and consume resources.
    This does not change saved configuration or validate a specific context size.
    """
    import requests

    if not isinstance(model_id, str) or not model_id.strip() or model_id.strip().lower() in ('auto', 'noah-local'):
        return False
    if model_id != model_id.strip():
        return False
    try:
        url = loopback_completion_url(base_url)
        if url is None:
            return False
        with requests.Session() as session:
            session.trust_env = False
            with session.post(url, json={
                'model': model_id, 'messages': [{'role': 'user', 'content': 'Reply with OK.'}],
                'max_tokens': 16, 'temperature': 0, 'stream': False,
            }, timeout=(2, 15), stream=True, allow_redirects=False) as response:
                if response.status_code != 200:
                    return False
                raw = bytearray()
                for chunk in response.iter_content(chunk_size=4096):
                    if len(raw) + len(chunk) > _MAX_RESPONSE:
                        return False
                    raw.extend(chunk)
        body = json.loads(raw)
        if not isinstance(body, dict) or body.get('model') != model_id or 'error' in body:
            return False
        choices = body.get('choices')
        choice = choices[0] if isinstance(choices, list) and choices else None
        message = choice.get('message') if isinstance(choice, dict) else None
        content = message.get('content') if isinstance(message, dict) else None
        return isinstance(content, str) and bool(content.strip())
    except (OSError, ValueError, RecursionError, requests.exceptions.RequestException):
        return False
