"""Managed API-only relay, with no external client binary."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import threading
from pathlib import Path
from urllib.parse import urlsplit

from .funnel_gateway import FunnelGateway
from .relay_client import RelayTunnelClient, external_api_relay_base

PROFILE_NAME = 'managed_api.json'


def read_profile(path: Path) -> tuple[str, str, str]:
    with path.open(encoding='utf-8') as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError('Invalid device profile')
    url = external_api_relay_base(data.get('url'))
    node, secret = data.get('node'), data.get('secret')
    if (not url or urlsplit(url).path.rstrip('/') or not isinstance(node, str)
            or not re.fullmatch(r'[a-f0-9]{32}', node) or not isinstance(secret, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{43}', secret)):
        raise ValueError('Invalid device profile')
    return url.rstrip('/'), node, secret


def relay_origin(raw: str) -> str:
    if not isinstance(raw, str) or urlsplit(raw).scheme != 'https':
        raise ValueError('Expected HTTPS relay origin')
    parsed = urlsplit(raw)
    if parsed.path not in ('', '/') or parsed.query or parsed.fragment or parsed.username is not None:
        raise ValueError('Expected HTTPS relay origin')
    origin = external_api_relay_base(raw)
    if not origin:
        raise ValueError('Invalid relay origin')
    return origin.rstrip('/')


def _private_json(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + secrets.token_hex(8) + '.tmp')
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(data, handle)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def enroll_device(path: Path, origin: str) -> None:
    """Persist the identity before the request so retrying never changes its URL."""
    origin = relay_origin(origin)
    if path.exists():
        return
    pending = path.with_name(path.name + '.pending')
    if pending.exists():
        data = json.loads(pending.read_text(encoding='utf-8'))
        if data.get('url') != origin:
            raise ValueError('Enrollment is pending for a different relay')
        secret = data['secret']
    else:
        secret = secrets.token_urlsafe(32)
        _private_json(pending, {'url': origin, 'secret': secret})
    node = hashlib.sha256(b'noah-managed-api-v1\0' + secret.encode('ascii')).hexdigest()[:32]
    target = urlsplit(origin)
    conn = http.client.HTTPSConnection(target.hostname, target.port, timeout=8)
    try:
        conn.request('POST', '/api/device/enroll', body=json.dumps({'secret': secret}),
                     headers={'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status not in (200, 201) or json.loads(response.read(1024)) != {'node': node}:
            raise ValueError('Relay enrollment rejected')
    finally:
        conn.close()
    _private_json(path, {'url': origin, 'node': node, 'secret': secret})
    pending.unlink(missing_ok=True)


def check_models_denial(connection, path: str, *, via_relay: bool) -> bool:
    """Check availability without sending an API key or permitting anonymous access."""
    try:
        connection.request('GET', path, headers={'Cache-Control': 'no-cache'})
        response = connection.getresponse()
        if response.status != 401:
            return False
        if via_relay:
            return response.getheader('X-Noah-Relay-Auth') == 'denied'
        body = json.loads(response.read(2048))
        return body.get('error', {}).get('code') == 'invalid_api_key'
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        connection.close()


class ManagedApi:
    def __init__(self, profile: Path, upstream: int):
        url, node, secret = read_profile(profile)
        self.url = url
        self.upstream = upstream
        self._stop = threading.Event()
        self._verified_connection = None
        self._verification_error = ""
        self._address = f'{url}/n/{node}/v1'
        self.gateway = FunnelGateway(upstream, port=0)
        self.client = RelayTunnelClient(url=url, node_id=node, secret=secret,
                                        local_port=self.gateway.server_port,
                                        local_token=secrets.token_urlsafe(32))

    @property
    def base_url(self):
        return self._address if (
            not self._stop.is_set() and self.client.connected
            and self._verified_connection == self.client.last_connected_ts
        ) else ''

    @property
    def status(self):
        if self.base_url:
            return 'API доступен по HTTPS.'
        if not self.client.connected:
            return 'Подключение к общему релею…'
        return self._verification_error or 'Проверка HTTPS и локального API…'

    def _check_availability(self):
        target = urlsplit(self._address)
        while not self._stop.is_set():
            if not self.client.connected:
                self._verified_connection = None
                if self._stop.wait(0.5):
                    return
                continue
            session = self.client.last_connected_ts
            local = check_models_denial(http.client.HTTPConnection('127.0.0.1', self.upstream, timeout=3),
                                        '/v1/models', via_relay=False)
            if not local:
                self._verification_error = 'Локальный API не отвечает. Проверьте, что локальный пульт Ноя запущен.'
            else:
                public = check_models_denial(http.client.HTTPSConnection(target.hostname, target.port, timeout=5),
                                             target.path + '/models', via_relay=True)
                self._verification_error = '' if public else 'Публичный HTTPS-адрес не прошёл проверку. Ной попробует снова.'
            self._verified_connection = session if not self._verification_error else None
            # Retry promptly on a new WebSocket connection, or recheck periodically.
            for _ in range(20 if not self._verification_error else 6):
                if self._stop.wait(0.5):
                    return
                if not self.client.connected or self.client.last_connected_ts != session:
                    break

    def start(self):
        if not self.client.start():
            self.gateway.server_close()
            raise ValueError(self.client.last_error)
        threading.Thread(target=self.gateway.serve_forever, daemon=True).start()
        threading.Thread(target=self._check_availability, daemon=True).start()

    def stop(self):
        self._stop.set()
        self.client.stop()
        self.gateway.shutdown()
        self.gateway.server_close()
