"""Клиент шины сообщений Ной.

Потокобезопасный WebSocket-клиент для связи всех процессов.
Используется и ядром, и интерфейсом, и консольным режимом.
"""
import json
import logging
import queue
import threading
import time
from typing import Callable, Optional

try:
    from websockets.sync.client import connect as _ws_connect
except Exception:  # pragma: no cover
    _ws_connect = None

log = logging.getLogger("noah.bus")

MAX_OUTBOX = 200


class BusClient:
    """Подключается к хабу, автоматически переподключается, входящие отдаёт в callback."""

    def __init__(self, url: str, origin: str, on_message: Optional[Callable[[dict], None]] = None):
        self.url = url
        self.origin = origin
        self.on_message = on_message
        self._send_lock = threading.Lock()
        self._ws = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._outbox: "queue.Queue[str]" = queue.Queue(maxsize=MAX_OUTBOX)

    # ---------- жизненный цикл ----------
    def start(self) -> None:
        if _ws_connect is None:
            raise RuntimeError("Библиотека websockets недоступна. В собранном Ной.exe "
                           "библиотеки зашиты; из исходников поставьте библиотеки "
                           "из requirements.txt вашим менеджером пакетов.")
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"bus-{self.origin}")
        self._thread.start()

    def stop(self) -> None:
        with self._send_lock:
            self._running = False
            ws = self._ws
            self._ws = None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def status(self) -> dict:
        """Non-secret runtime snapshot for diagnostics."""
        outbox = getattr(self, "_outbox", None)
        qsize = 0
        try:
            qsize = int(outbox.qsize()) if outbox is not None else 0
        except Exception:
            qsize = 0
        return {
            "name": "bus",
            "kind": "component",
            "running": bool(getattr(self, "_running", False)),
            "ready": bool(self.connected),
            "enabled": True,
            "queue_size": qsize,
            "last_error": "",
        }

    # ---------- внутреннее ----------
    def _run(self) -> None:
        while self._running:
            try:
                with _ws_connect(self.url, max_size=16 * 1024 * 1024, open_timeout=5) as ws:
                    try:
                        from noah.hub import _TOKEN

                        # Don't let application sends overtake the first frame.
                        ws.send(json.dumps({"type": "auth", "token": _TOKEN}))
                        with self._send_lock:
                            if not self._running:
                                return
                            self._ws = ws
                        log.info("Шина: подключено (%s)", self.url)
                        self._flush_outbox()
                        while self._running:
                            try:
                                raw = ws.recv(timeout=1.0)
                            except TimeoutError:
                                continue
                            if raw is None:
                                break
                            try:
                                msg = json.loads(raw)
                            except Exception:
                                continue
                            if self.on_message:
                                try:
                                    self.on_message(msg)
                                except Exception:
                                    log.exception("Ошибка в обработчике сообщения")
                    finally:
                        with self._send_lock:
                            if self._ws is ws:
                                self._ws = None
            except Exception:
                pass
            if self._running:
                time.sleep(2.0)

    def _flush_outbox(self) -> None:
        while True:
            with self._send_lock:
                ws = self._ws
                if ws is None:
                    return
                try:
                    raw = self._outbox.get_nowait()
                except queue.Empty:
                    return
                try:
                    ws.send(raw)
                except Exception:
                    self._outbox.put_nowait(raw)
                    raise

    # ---------- публичная отправка ----------
    def send(self, msg: dict, *, queue_on_failure: bool = True) -> bool:
        """Send now, optionally buffering failures in the in-memory outbox."""
        msg = dict(msg)
        msg.setdefault("origin", self.origin)
        msg.setdefault("ts", time.time())
        raw = json.dumps(msg, ensure_ascii=False)
        with self._send_lock:
            ws = self._ws
            if ws is None:
                if not queue_on_failure:
                    return False
                try:
                    self._outbox.put_nowait(raw)
                except queue.Full:
                    log.warning("Исходящая очередь переполнена — сообщение отброшено")
                return False
            try:
                ws.send(raw)
                return True
            except Exception:
                self._ws = None
                if not queue_on_failure:
                    return False
                try:
                    self._outbox.put_nowait(raw)
                except queue.Full:
                    pass
                return False
