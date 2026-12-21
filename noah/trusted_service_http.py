"""Validation for configured credentialed HTTPS services (not public browsing)."""
from __future__ import annotations

from urllib.parse import urlsplit


def check_service_base(base: str, service: str) -> tuple[bool, str]:
    """Validate the URL before creating a request carrying tokens or user data."""
    try:
        if not isinstance(base, str) or any(ord(c) <= 32 or ord(c) == 127 or c == '\\' for c in base):
            raise ValueError
        p = urlsplit(base)
        port = p.port
        if (not p.hostname or p.username is not None or p.password is not None or p.query or p.fragment
                or port == 0 or not (p.scheme == 'https' or (
                    p.scheme == 'http' and p.hostname in ('127.0.0.1', '::1', 'localhost')))):
            raise ValueError
    except ValueError:
        return False, f'{service}: недопустимый адрес сервиса.'
    from noah.supervisor import guard_outbound_url
    return guard_outbound_url(base, service=service, exact_only=True)


def json_payload(response) -> tuple[bool, object]:
    """Expose neither response text nor a redirect destination on API errors."""
    status = response.status_code
    if 300 <= status < 400:
        return False, {'error': 'Перенаправление API отклонено.'}
    if not 200 <= status < 300:
        return False, {'error': f'API вернул HTTP {status}.'}
    try:
        return True, response.json()
    except (TypeError, ValueError):
        return False, {'error': f'Нечитаемый ответ API (HTTP {status}).'}


def outbound_text_block_reason(text: str) -> str | None:
    """A failed DLP check is not authorisation to send."""
    try:
        from noah.supervisor import inspect_outgoing_text
        allowed, reason = inspect_outgoing_text(str(text or ''))
        if allowed is True:
            return None
        return str(reason or 'политика не разрешила отправку')
    except Exception:
        return 'локальная проверка исходящего текста недоступна'
