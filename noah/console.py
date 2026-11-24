"""Консольный режим Ной (запасной вариант без графики).

Запуск: python run_noah.py --console
"""
import queue as _queue

from noah.bus import BusClient


def run_console(port: int) -> None:
    print("=" * 62)
    print(" Ной — консольный режим (без графики)")
    print(" Команды: /новый — новый диалог, /выход — завершить")
    print("=" * 62)

    q: "_queue.Queue[dict]" = _queue.Queue()
    bus = BusClient(f"ws://127.0.0.1:{port}", origin="ui-console", on_message=q.put)
    bus.start()

    def wait_reply() -> None:
        """Ждёт ответ/статусы, обрабатывает подтверждения."""
        while True:
            try:
                msg = q.get(timeout=0.3)
            except _queue.Empty:
                continue
            t = msg.get("type")
            if t == "chat.assistant":
                brain = f" ({msg.get('brain')})" if msg.get("brain") else ""
                print(f"\nНой{brain}: {msg.get('text', '')}\n")
                return
            if t == "chat.status":
                detail = msg.get("detail") or ""
                state = msg.get("state", "")
                if state in ("thinking", "acting", "waiting_confirm"):
                    print(f"  … {detail or state}")
            elif t == "action.confirm_request":
                print("\n  ⚠ ПОДТВЕРЖДЕНИЕ ДЕЙСТВИЯ")
                print("  ", msg.get("title", ""))
                for d in msg.get("details", []):
                    print("   •", d)
                ans = input("  Разрешить? [да/нет] > ").strip().lower()
                bus.send({"type": "action.confirm_response", "id": msg.get("id"),
                          "approved": ans in ("да", "y", "yes", "1")})
            elif t == "core.info":
                print(f"  [ядро на связи: мозг {msg.get('local_model') or '?'}]")

    while True:
        try:
            line = input("Вы: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nДо встречи!")
            break
        if not line:
            continue
        if line.lower() in ("/выход", "/exit", "/q"):
            print("До встречи!")
            break
        if line.lower() in ("/новый", "/new"):
            bus.send({"type": "chat.new_session"})
            print("  [новый диалог начат]")
            continue
        bus.send({"type": "chat.user", "text": line})
        wait_reply()

    bus.stop()
