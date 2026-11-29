"""v0.33.1 «Штурм безопасности»: socket-guard + DLP-принуждение.

Проверяет реальное принуждение:
- socket-guard БЛОКИРУЕТ соединение к IP вне whitelist.
- socket-guard ПРОПУСКАЕТ localhost и whitelist.
- DLP-guard блокирует секреты в web_search / get_weather.
"""
import socket
import tempfile
from pathlib import Path

from noah.supervisor import (
    Supervisor,
    install_socket_guard,
    resolved_allowed_ips,
    uninstall_socket_guard,
)


def _free_local_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_socket_guard_blocks_non_whitelist(tmp_path):
    """Guard физически блокирует соединение к IP вне whitelist."""
    sup = Supervisor(data_dir=tmp_path)
    sup.start()
    install_socket_guard(supervisor=sup)
    try:
        c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        c.settimeout(3)
        try:
            c.connect(("8.8.8.8", 53))
            c.close()
            assert False, "соединение к 8.8.8.8 не заблокировано"
        except OSError as e:
            msg = str(e).lower().replace("ё", "е")
            assert "запрещ" in msg or "блокиров" in msg or "whitelist" in msg \
                or "надзиратель" in msg, f"не guard-блок: {e}"
    finally:
        uninstall_socket_guard()
        sup.stop()


def test_socket_guard_allows_localhost(tmp_path):
    """Guard пропускает localhost (шина, мозг Ollama)."""
    sup = Supervisor(data_dir=tmp_path)
    sup.start()
    install_socket_guard(supervisor=sup)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    try:
        c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        c.settimeout(3)
        c.connect(("127.0.0.1", port))  # localhost — разрешено
        c.close()
    finally:
        uninstall_socket_guard()
        sup.stop()
        srv.close()


def test_dlp_enforced_in_web_search():
    """DLP-принуждение: карту в поисковик НЕ отправить."""
    from noah.actions.web import web_search, get_weather
    r = web_search("моя карта 4111 1111 1111 1111")
    assert "не отправляю" in r or "надзиратель" in r or "Ошибка" in r
    r2 = get_weather("4111 1111 1111 1111")
    assert "не отправляю" in r2 or "надзиратель" in r2 or "Ошибка" in r2


def test_whitelist_resolves():
    """Whitelist разрешает ожидаемые host (не пуст)."""
    ips = resolved_allowed_ips()
    assert "127.0.0.1" in ips
    assert len(ips) > 5
