"""Хаб шины сообщений Ной.

Обычно — отдельный процесс (python -m noah.hub). В собранном .exe запускается
фоновым потоком внутри того же процесса (start_in_thread).

v0.9.1 «Живой отклик»: у КАЖДОГО клиента своя очередь исходящих сообщений.
Раньше рассылка была последовательной (await client.send(...) по цепочке) —
если интерфейс на мгновение замер (перерисовка, модальное окно), его TCP-буфер
переполнялся, await вис, и ВСЯ шина вставала: ядро переставало получать
команды (в т.ч. «создать напоминание») до перезапуска. Теперь медленный клиент
никого не блокирует: его очередь просто отбрасывает старейшие сообщения.

v0.29.5: «import websockets» обёрнут — раньше при отсутствующей библиотеке
любой импорт noah.hub падал жёстким ImportError (голый traceback без
подсказки). Теперь недостающая библиотека даёт понятное сообщение с
инструкцией (как это уже делает noah/bus.py), а поток шины перестал умирать
молча — причина пишется в журнал.
"""
import argparse
import asyncio
import json
import logging
import threading
from pathlib import Path

try:
    import websockets
except Exception:  # pragma: no cover
    websockets = None

_WS_HINT = ("Библиотека websockets недоступна — шина сообщений не может "
            "работать. В собранном Ной.exe библиотеки зашиты; из исходников "
            "поставьте зависимости из requirements.txt вашим менеджером "
            "пакетов (pip install -r requirements.txt) или запустите "
            "Noah_FixPython.bat.")

# v0.36.1 «Тишина в консоли»: лаунчер и служба ядра проверяют «шина уже
# слушает?» обычным TCP-коннектом, без HTTP-запроса. Для websockets это
# оборванное рукопожатие, и он печатал в консоль простыню
#     opening handshake failed ...
#     EOFError: connection closed while reading HTTP request line
#     websockets.exceptions.InvalidMessage: did not receive a valid HTTP request
# Хозяин видел эти трейсбеки при КАЖДОМ запуске (ещё до строки «шина
# запущена») и думал, что шина сломалась. На самом деле это была лишь
# успешная проверка порта. Теперь у шины свой журнал, где всё, что
# websockets пишет о внутренностях соединений (в т.ч. неудачные
# рукопожатия), уходит в DEBUG: без отладки — тишина, с отладкой —
# подробности. Настоящие проблемы (нет библиотеки, порт занят) модуль
# пишет сам через noah.journal и обычный logging с уровнем ERROR.
class _QuietLibraryLogger(logging.Logger):
    """Журнал для websockets: любые его сообщения — только в DEBUG."""

    def _log(self, level, msg, args, exc_info=None, extra=None, **kw):  # noqa: D102
        return super()._log(logging.DEBUG, msg, args, exc_info, extra, **kw)


class _NullHandler(logging.Handler):
    """Ничего не печатает: библиотека не должна шуметь в консоль хозяина."""

    def emit(self, record):  # noqa: D102 — стандартный интерфейс logging
        return None


def _serve_logger() -> logging.Logger:
    """Тихий журнал для websockets (свой, чтобы не трогать корневой)."""
    logger = _QuietLibraryLogger("noah.hub.serve")
    logger.addHandler(_NullHandler())
    logger.propagate = False
    return logger


_SERVE_LOG = _serve_logger()


async def _serve(port: int):
    """Поднять шину на 127.0.0.1:port. Возвращает сервер websockets."""
    if websockets is None:
        raise RuntimeError(_WS_HINT)
    try:
        return await websockets.serve(_handler, "127.0.0.1", port,
                                      max_size=16 * 1024 * 1024,
                                      logger=_SERVE_LOG)
    except TypeError:              # очень старый websockets: без параметра logger
        return await websockets.serve(_handler, "127.0.0.1", port,
                                      max_size=16 * 1024 * 1024)


# клиент → его личная очередь исходящих
CLIENTS: "dict[object, asyncio.Queue[str]]" = {}

# сколько сообщений может «подвиснуть» на одном клиенте. У живой панели
# очередь никогда не растёт; у замёрзшей — переполнится, и старое уйдёт.
PER_CLIENT_QUEUE = 400


def _token_path() -> "Path":
    """Токен шины: data/noah.token (права 600 на Unix)."""
    from noah import DATA_DIR
    from pathlib import Path as _P
    return _P(DATA_DIR) / "noah.token"


def _load_or_create_token() -> str:
    """v0.33: генерируем случайный токен при первом старте."""
    import secrets as _s
    tp = _token_path()
    if tp.is_file():
        tok = tp.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    tok = _s.token_urlsafe(32)
    tp.parent.mkdir(parents=True, exist_ok=True)
    tp.write_text(tok, encoding="utf-8")
    try:
        import os as _os
        _os.chmod(tp, 0o600)  # права 600, если поддерживается
    except Exception:
        pass
    return tok


_TOKEN = _load_or_create_token()


async def _pump(ws, q: "asyncio.Queue[str]") -> None:
    """Свой отправитель на каждого клиента: не зависит от чужих скоростей."""
    while True:
        raw = await q.get()
        await ws.send(raw)


async def _handler(ws) -> None:
    """Обработчик подключения к шине.

    v0.33 (пункт дипсику №13): шина слушает 127.0.0.1 — любой локальный
    процесс теоретически может подключиться. Поэтому вводим токен:
    клиент обязан первым сообщением отправить {"type": "auth", "token":
    <токен>}, и только после проверки допускается к обмену. Токен
    генерируется при первом старте в data/noah.token (права 600).
    """
    q: "asyncio.Queue[str]" = asyncio.Queue(maxsize=PER_CLIENT_QUEUE)
    authorized = False
    logging.info("Шина: попытка подключения (%s).", ws.remote_address)
    pump = asyncio.ensure_future(_pump(ws, q))
    try:
        async for raw in ws:
            if not authorized:
                # Первый сообщение — авторизация.
                try:
                    msg = json.loads(raw)
                except Exception:
                    msg = {}
                if isinstance(msg, dict) and msg.get("type") == "auth":
                    token = str(msg.get("token") or "")
                    # hmac.compare_digest — защита от timing-attack (пункт 6).
                    # v0.36.1: сравниваем БАЙТЫ: compare_digest у строк падает
                    # TypeError на любом не-ASCII символе, и шина закрывала
                    # соединение без ответа вообще (клиент не понимал, что
                    # токен неверный, — молчаливое зависание).
                    import hmac as _hmac
                    _tok_ok = False
                    try:
                        _tok_ok = bool(token) and _hmac.compare_digest(
                            token.encode("utf-8"), _TOKEN.encode("utf-8"))
                    except Exception:
                        _tok_ok = False
                    if _tok_ok:
                        authorized = True
                        CLIENTS[ws] = q
                        logging.info("Шина: авторизован клиент (%s). Всего: %d",
                                     ws.remote_address, len(CLIENTS))
                    else:
                        logging.warning("Шина: отклонил клиент (%s) — неверный токен",
                                        ws.remote_address)
                        try:
                            await ws.send(json.dumps({"type": "auth_error"}))
                        except Exception:
                            pass
                        await ws.close()
                        return
                continue
            # Авторизован: рассылаем сообщение всем клиентам.
            dead = []
            for client, cq in list(CLIENTS.items()):
                if client is ws:
                    continue
                try:
                    cq.put_nowait(raw)
                except asyncio.QueueFull:
                    # клиент не успевает читать — он замер или умер.
                    # сбрасываем его очередь и держим самое свежее сообщение.
                    try:
                        while True:
                            cq.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    try:
                        cq.put_nowait(raw)
                    except asyncio.QueueFull:
                        dead.append(client)
                except Exception:
                    dead.append(client)
            for d in dead:
                CLIENTS.pop(d, None)
                try:
                    await d.close()
                except Exception:
                    pass
    except Exception as _exc:       # нормальное закрытие соединения — не сбой
        logging.debug("Шина: соединение закрыто (%s: %s)",
                      type(_exc).__name__, _exc)
    finally:
        pump.cancel()
        CLIENTS.pop(ws, None)
        logging.info("Шина: клиент отключился. Осталось: %d", len(CLIENTS))


async def _main(port: int) -> None:
    async with await _serve(port):
        logging.info("Шина Ной запущена: ws://127.0.0.1:%d", port)
        await asyncio.Future()


def start_in_thread(port: int):
    """Запускает шину в фоновом потоке (режим exe). Возвращает функцию остановки."""
    loop = asyncio.new_event_loop()
    stop_evt = asyncio.Event()

    async def _serve_loop():
        async with await _serve(port):
            logging.info("Шина Ной слушает: ws://127.0.0.1:%d", port)
            await stop_evt.wait()

    def _run():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_serve_loop())
        except Exception as exc:
            # раньше здесь был молчаливый pass: поток шины умирал без следа
            # в журнале, а панель бесконечно ждала подключения.
            # v0.36.1: честная причина вместо подсказки про библиотеку —
            # чаще всего порт занят другим экземпляром (Errno 98/10048).
            hint = _WS_HINT if websockets is None else (
                "порт %d занят другой программой или вторым экземпляром Ноя"
                % int(port))
            logging.error("Шина Ной не смогла стартовать: %s: %s. %s",
                          type(exc).__name__, exc, hint)
            try:
                import noah.journal as _journal
                _journal.error("шина", "не смогла стартовать",
                               detail=f"{type(exc).__name__}: {exc}")
            except Exception:
                pass

    th = threading.Thread(target=_run, daemon=True, name="noah-hub")
    th.start()

    def stop() -> None:
        try:
            loop.call_soon_threadsafe(stop_evt.set)  # корректное завершение _serve
            th.join(timeout=3)
            loop.call_soon_threadsafe(loop.stop)
            loop.close()
        except Exception:
            pass

    return stop


def main() -> None:
    parser = argparse.ArgumentParser(description="Хаб шины сообщений Ной")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    if websockets is None:
        print(_WS_HINT)
        raise SystemExit(2)
    try:
        asyncio.run(_main(args.port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
