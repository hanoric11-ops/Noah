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
import logging
import threading

try:
    import websockets
except Exception:  # pragma: no cover
    websockets = None

_WS_HINT = ("Библиотека websockets недоступна — шина сообщений не может "
            "работать. В собранном Ной.exe библиотеки зашиты; из исходников "
            "поставьте зависимости из requirements.txt вашим менеджером "
            "пакетов (pip install -r requirements.txt) или запустите "
            "Noah_FixPython.bat.")

# клиент → его личная очередь исходящих
CLIENTS: "dict[object, asyncio.Queue[str]]" = {}

# сколько сообщений может «подвиснуть» на одном клиенте. У живой панели
# очередь никогда не растёт; у замёрзшей — переполнится, и старое уйдёт.
PER_CLIENT_QUEUE = 400


async def _pump(ws, q: "asyncio.Queue[str]") -> None:
    """Свой отправитель на каждого клиента: не зависит от чужих скоростей."""
    while True:
        raw = await q.get()
        await ws.send(raw)


async def _handler(ws) -> None:
    q: "asyncio.Queue[str]" = asyncio.Queue(maxsize=PER_CLIENT_QUEUE)
    CLIENTS[ws] = q
    logging.info("Шина: подключился клиент (%s). Всего: %d",
                 ws.remote_address, len(CLIENTS))
    pump = asyncio.ensure_future(_pump(ws, q))
    try:
        async for raw in ws:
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
    except websockets.ConnectionClosed:
        pass
    finally:
        pump.cancel()
        CLIENTS.pop(ws, None)
        logging.info("Шина: клиент отключился. Осталось: %d", len(CLIENTS))


async def _main(port: int) -> None:
    if websockets is None:
        raise RuntimeError(_WS_HINT)
    async with websockets.serve(_handler, "127.0.0.1", port, max_size=16 * 1024 * 1024):
        logging.info("Шина Ной запущена: ws://127.0.0.1:%d", port)
        await asyncio.Future()


def start_in_thread(port: int):
    """Запускает шину в фоновом потоке (режим exe). Возвращает функцию остановки."""
    loop = asyncio.new_event_loop()
    stop_evt = asyncio.Event()

    async def _serve():
        if websockets is None:
            raise RuntimeError(_WS_HINT)
        async with websockets.serve(_handler, "127.0.0.1", port, max_size=16 * 1024 * 1024):
            await stop_evt.wait()

    def _run():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_serve())
        except Exception:
            # раньше здесь был молчаливый pass: поток шины умирал без следа
            # в журнале, а панель бесконечно ждала подключения
            logging.exception("Шина Ной не смогла стартовать. %s", _WS_HINT)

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
