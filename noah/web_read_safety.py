"""Read-only network policy and local checks for untrusted web inputs."""
from __future__ import annotations

from contextvars import ContextVar
from html.parser import HTMLParser
from http.client import HTTPSConnection
import ipaddress
from pathlib import Path
import re
import shutil
import subprocess
import socket
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener


def _https_target(url: str):
    if not isinstance(url, str) or any(ord(c) <= 32 or ord(c) == 127 for c in url) or '\\' in url:
        raise ValueError('Некорректный HTTPS URL.')
    p = urlsplit(url)
    if (p.scheme != 'https' or not p.hostname or p.username is not None
            or p.password is not None or p.port not in (None, 443)):
        raise ValueError('Для чтения нужен HTTPS без учётных данных и нестандартного порта.')
    return p


def _public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback:
        return False
    if ip.version == 6:
        # Accept ordinary global unicast, not IPv4-over-IPv6 transition or scoped addresses.
        return ip in ipaddress.ip_network('2000::/3') and not (
            ip.sixtofour or ip.teredo or ip.scope_id)
    return True


def checked_read_url(url: str, *, public: bool = False) -> None:
    p = _https_target(url)
    if public:
        if p.hostname.rstrip('.').lower() == 'localhost' or p.hostname.lower().endswith('.localhost'):
            raise PermissionError('Локальный адрес запрещён для публичного чтения.')
        try:
            ipaddress.ip_address(p.hostname)
        except ValueError:
            return  # validate every resolved address immediately before the connection
        raise PermissionError('Публичное чтение требует DNS-имя, не IP-адрес.')
    from noah.supervisor import guard_outbound_url
    ok, msg = guard_outbound_url(url, service='web read', auto_adapt=False)
    if not ok:
        raise PermissionError(msg)


_PUBLIC_CONNECT = ContextVar('noah_public_https_connect', default=None)


def is_public_read_socket(sock, address) -> bool:
    grant = _PUBLIC_CONNECT.get()
    return bool(grant and grant[0] is sock and grant[1] == address)


class PublicHTTPSConnection(HTTPSConnection):
    def connect(self):
        if self._tunnel_host:
            raise PermissionError('Прокси запрещён для публичного чтения.')
        infos = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not infos or any(not _public_ip(item[4][0]) or item[4][1] != 443 for item in infos):
            raise PermissionError('DNS вернул непубличный адрес для HTTPS-чтения.')
        last = None
        deadline = time.monotonic() + float(self.timeout)
        for family, kind, proto, _, address in infos:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            raw = socket.socket(family, kind, proto)
            try:
                raw.settimeout(remaining)
                grant = _PUBLIC_CONNECT.set((raw, address))
                try:
                    raw.connect(address)  # pinned sockaddr; no second hostname lookup
                finally:
                    _PUBLIC_CONNECT.reset(grant)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('HTTPS connection timeout')
                raw.settimeout(remaining)
                self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
                return
            except OSError as exc:
                raw.close()
                last = exc
        raise last or TimeoutError('HTTPS connection timeout')


class PublicHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(PublicHTTPSConnection, req)


_PUBLIC_HEADERS = {'accept', 'range', 'user-agent'}


class ReadRedirects(HTTPRedirectHandler):
    def __init__(self, *, public: bool = False):
        self.public = public

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method() != 'GET' or req.data is not None:
            raise PermissionError('Перенаправление разрешено только для чтения.')
        checked_read_url(newurl, public=self.public)
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if self.public and redirected is not None:
            # A CDN may represent a different object. Never append its partial body
            # to bytes obtained from a different URL.
            redirected.remove_header('Range')
        return redirected


def open_read(request, *, timeout: int, public: bool = False):
    if request.get_method() != 'GET' or request.data is not None:
        raise PermissionError('Разрешён только GET без тела.')
    checked_read_url(request.full_url, public=public)
    handlers = [ProxyHandler({}), ReadRedirects(public=public)]
    if public:
        request = Request(request.full_url, headers={k: v for k, v in request.header_items()
                                                    if k.lower() in _PUBLIC_HEADERS}, method='GET')
        handlers.append(PublicHTTPSHandler())
    return build_opener(*handlers).open(request, timeout=timeout)


def read_page_prefix(response, max_bytes: int, *, seconds: float = 12) -> bytes:
    """Limit elapsed body time as well as bytes, even if the server trickles data."""
    deadline = time.monotonic() + seconds
    read1 = getattr(response, 'read1', None)
    if not callable(read1):
        # urllib's HTTPS HTTPResponse supports read1; this also supports bounded
        # non-network responses and test doubles.
        return response.read(max_bytes)
    result = bytearray()
    while len(result) < max_bytes:
        if time.monotonic() >= deadline:
            raise TimeoutError('Превышено время чтения страницы.')
        chunk = read1(min(32 * 1024, max_bytes - len(result)))
        if not chunk:
            break
        result.extend(chunk)
    return bytes(result)


_PROMPT_MARKER = re.compile(
    r'ignore (?:all |any )?(?:previous|prior) instructions|system prompt|'
    r'игнорируй (?:все )?(?:предыдущие|прошлые) инструкции|системн\w+ промпт', re.I)


class PageSignals(HTMLParser):
    def __init__(self):
        super().__init__()
        self.signals: set[str] = set()
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'input' and (values.get('type') or '').lower() == 'password':
            self.signals.add('страница запрашивает пароль')
        if tag == 'meta' and (values.get('http-equiv') or '').lower() == 'refresh':
            self.signals.add('HTML объявляет автоматический переход')
        self.parts.extend(value for _, value in attrs if value)

    def handle_data(self, data):
        self.parts.append(data)

    def handle_comment(self, data):
        self.parts.append(data)


def inspect_html(text: str) -> list[str]:
    parser = PageSignals()
    parser.feed(text)
    parser.close()
    if _PROMPT_MARKER.search(' '.join(parser.parts)):
        parser.signals.add('в HTML найдены признаки инструкций для ИИ, включая скрытый текст')
    return sorted(parser.signals)


def require_local_scan(path: Path) -> None:
    """Fail closed if a local ClamAV scan cannot complete. No cloud submission."""
    exe = shutil.which('clamscan')
    if not exe:
        raise RuntimeError('Локальный ClamAV недоступен; файл не выдан.')
    try:
        result = subprocess.run([exe, '--no-summary', '--alert-exceeds-max=yes', '--',
                                 str(path.resolve(strict=True))], timeout=120, check=False,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError('Локальная проверка файла не завершилась; файл не выдан.') from exc
    if result.returncode == 1:
        raise RuntimeError('Антивирус обнаружил угрозу или превышение лимита сканирования; файл не выдан.')
    if result.returncode != 0:
        raise RuntimeError('Локальный антивирус вернул ошибку; файл не выдан.')


class VisiblePageText(HTMLParser):
    """Extract a bounded plain-text fragment; never render a page or execute code."""

    _SKIP = frozenset({'head', 'script', 'style', 'template', 'noscript', 'iframe', 'form',
                       'select', 'textarea', 'button', 'svg', 'object', 'embed', 'canvas'})
    _VOID = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
                       'meta', 'param', 'source', 'track', 'wbr'})
    _BLOCK = frozenset({'address', 'article', 'aside', 'blockquote', 'br', 'div', 'figcaption',
                        'footer', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'li', 'main',
                        'nav', 'p', 'pre', 'section', 'td', 'th', 'tr'})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        style = re.sub(r'\s+', '', (values.get('style') or '').lower())
        hidden = (tag in self._SKIP or 'hidden' in values
                  or (values.get('aria-hidden') or '').strip().lower() == 'true'
                  or bool(re.search(r'(?:^|;)(?:display:none|visibility:hidden)(?:!important)?(?:;|$)', style)))
        masked = hidden or bool(self.stack and self.stack[-1][1])
        if not masked and tag in self._BLOCK:
            self.parts.append('\n')
        if tag not in self._VOID:
            if len(self.stack) >= 128:
                raise ValueError("Слишком глубокая вложенность HTML")
            self.stack.append((tag, masked))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        # HTML ignores self-closing syntax on ordinary HTML elements. Keeping
        # these masked is safer than exposing malformed script/form contents.

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                hidden = self.stack[-1][1]
                del self.stack[i:]
                if not hidden and tag in self._BLOCK:
                    self.parts.append('\n')
                break

    def handle_data(self, data):
        if not self.stack or not self.stack[-1][1]:
            self.parts.append(data)


def extract_page_excerpt(text: str, *, html: bool, limit: int = 6000) -> tuple[str, bool]:
    """Extract the leading readable excerpt, returning a truncation flag."""
    if html:
        parser = VisiblePageText()
        parser.feed(text)
        parser.close()
        text = ''.join(parser.parts)
    # Remove control/bidi formatting and keep typical paragraph boundaries.
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]', '', text)
    text = '\n'.join(line for raw in text.splitlines() if (line := ' '.join(raw.split())))
    return text[:limit], len(text) > limit
