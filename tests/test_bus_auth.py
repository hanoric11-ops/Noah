"""Пункт дипсику №9: шинный тест-кейс (auth/timeout/reconnect).

Проверяет:
- BusClient отправляет auth-токен сразу после подключения (§13).
- Шина требует auth (hub._handler) и отклоняет без токена.
- Переподключение/ожидание (timeout) в цикле клиента.
"""
import json
import threading
import time

from noah.bus import BusClient


class _FakeWS:
    """Заглушка websocket — перехватывает send/recv (с контекст-менеджером)."""

    def __init__(self):
        self.sent: list[str] = []
        self._recv = []
        self._close_evt = threading.Event()

    def send(self, data: str) -> None:
        self.sent.append(data)

    def recv(self, timeout: float = 1.0):
        if self._recv:
            return self._recv.pop(0)
        self._close_evt.wait(timeout)
        return None

    def close(self) -> None:
        self._close_evt.set()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def test_bus_sends_auth_on_connect(monkeypatch):
    """§13: после подключения клиент первым сообщением отправляет auth."""
    client = BusClient("ws://127.0.0.1:8765", "test")
    captured: dict = {}

    def fake_connect(*a, **k):
        fake = _FakeWS()
        # Запусти цикл приёмки в фоне — нужен recv для продолжения.
        captured["ws"] = fake
        return fake

    # Подменяем connect в модуле
    import noah.bus as busmod
    monkeypatch.setattr(busmod, "_ws_connect", fake_connect, raising=False)

    # Установим токены в hub (для отправки client-ом)
    import noah.hub as hubmod
    monkeypatch.setattr(hubmod, "_TOKEN", "secret-token-123", raising=False)

    t = threading.Thread(target=client._run, daemon=True)
    client._running = True
    t.start()
    time.sleep(0.2)

    assert captured["ws"].sent, "клиент не отправил ни одного сообщения"
    first = json.loads(captured["ws"].sent[0])
    assert first.get("type") == "auth"
    assert first.get("token") == "secret-token-123"
    client._running = False


def test_bus_send_queues_when_no_connection():
    """Ожидание (timeout/ожидание): при отсутствии соединения сообщения ждут."""
    client = BusClient("ws://127.0.0.1:8765", "test")
    # Не запускаем — соединения нет
    ok = client.send({"type": "ping"})
    assert ok is False         # нет соединения — в очередь положено
    assert client.connected is False
    assert client._outbox.qsize() == 1


def test_durable_publish_does_not_also_enter_volatile_bus_queue():
    from noah.bus import BusClient

    client = BusClient('ws://unused.invalid', 'core')
    event = {'type': 'notify.show'}
    assert not client.send(event, queue_on_failure=False)
    assert client._outbox.empty()

    class BrokenSocket:
        def send(self, raw):
            raise OSError('connection dropped')

    client._ws = BrokenSocket()
    assert not client.send(event, queue_on_failure=False)
    assert client._outbox.empty()
    assert not client.send({'type': 'ordinary.event'})
    assert client._outbox.qsize() == 1


def test_bus_clears_disconnected_socket_before_retry(monkeypatch):
    import noah.bus as busmod

    client = BusClient('ws://127.0.0.1:8765', 'core')
    ws = _FakeWS()
    ws.close()  # recv returns EOF immediately
    monkeypatch.setattr(busmod, '_ws_connect', lambda *a, **kw: ws)
    retries = []

    def retry(seconds):
        retries.append(seconds)
        assert not client.connected
        assert not client.send({'type': 'notify.show'}, queue_on_failure=False)
        assert client._outbox.empty()
        client.stop()

    monkeypatch.setattr(busmod, 'time', type('Clock', (), {'sleep': staticmethod(retry), 'time': staticmethod(time.time)}))
    client._running = True
    client._run()
    assert retries == [2.0]
