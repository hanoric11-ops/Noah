"""Регрессия v0.36.1: шина не пугает хозяина трейсбеками при старте.

Лаунчер (`run_noah._port_busy`) и служба ядра (`core.serve_forever`)
проверяют «порт уже слушает?» простым TCP-коннектом без HTTP-запроса.
websockets на такой проверке печатал в консоль:

    opening handshake failed
    ...
    EOFError: connection closed while reading HTTP request line
    websockets.exceptions.InvalidMessage: did not receive a valid HTTP request

Хозяин принимал это за поломку шины. Тест держит три вещи:
  1) живая шина принимает такую проверку и НЕ пишет трейсбек;
  2) шина по-прежнему работает: auth + рассылка сообщений (токен v0.33);
  3) порт действительно слушается сразу после старта.
"""
import asyncio
import json
import socket
import threading
import time

import pytest

websockets = pytest.importorskip("websockets")

from noah import hub  # noqa: E402


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _probe(port: int) -> bool:
    """Тот же тупой TCP-коннект, что делает лаунчер (без HTTP)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _wait_port(port: int, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _probe(port):
            return True
        time.sleep(0.05)
    return False


def test_probe_does_not_print_handshake_traceback(capsys):
    """Проверка порта не должна давать трейсбек в консоль."""
    port = _free_port()
    stop = hub.start_in_thread(port)
    try:
        assert _wait_port(port), "шина не начала слушать порт"
        # несколько проверок подряд — как на реальном старте
        for _ in range(3):
            assert _probe(port)
        time.sleep(0.3)
    finally:
        stop()
    captured = capsys.readouterr()
    text = (captured.out or "") + (captured.err or "")
    assert "opening handshake failed" not in text
    assert "InvalidMessage" not in text
    assert "Traceback" not in text


def test_hub_still_authenticates_and_broadcasts():
    """Шина жива: клиент проходит auth и получает чужое сообщение."""
    port = _free_port()
    stop = hub.start_in_thread(port)
    done = threading.Event()
    received: list[dict] = []

    def _worker():
        async def _run():
            async with websockets.connect(f"ws://127.0.0.1:{port}") as a, \
                       websockets.connect(f"ws://127.0.0.1:{port}") as b:
                await a.send(json.dumps({"type": "auth", "token": hub._TOKEN}))
                await b.send(json.dumps({"type": "auth", "token": hub._TOKEN}))
                await asyncio.sleep(0.2)
                await a.send(json.dumps({"type": "ping", "n": 1}))
                raw = await asyncio.wait_for(b.recv(), timeout=5)
                received.append(json.loads(raw))
        try:
            asyncio.run(_run())
        finally:
            done.set()

    try:
        assert _wait_port(port), "шина не начала слушать порт"
        threading.Thread(target=_worker, daemon=True).start()
        assert done.wait(10), "рассылка через шину не сработала"
    finally:
        stop()
    assert received and received[0]["type"] == "ping"


def test_bad_token_is_rejected_quietly(capsys):
    """Неверный токен: клиента отключают, но без трейсбека в консоли."""
    port = _free_port()
    stop = hub.start_in_thread(port)
    answer: list[dict] = []

    def _worker():
        async def _run():
            async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
                await ws.send(json.dumps({"type": "auth", "token": "не-тот"}))
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=5)
                    answer.append(json.loads(raw))
                except Exception:
                    pass
        asyncio.run(_run())

    try:
        assert _wait_port(port), "шина не начала слушать порт"
        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t.join(10)
    finally:
        stop()
    assert answer and answer[0]["type"] == "auth_error"
    captured = capsys.readouterr()
    assert "Traceback" not in (captured.out or "") + (captured.err or "")


def test_serve_uses_quiet_logger():
    """Модуль обязан передавать websockets свой тихий журнал."""
    import inspect
    src = inspect.getsource(hub._serve)
    assert "logger=" in src, "шина снова печатает трейсбеки рукопожатий"
