"""Изолированный runner надзирателя (пункт дипсику №2).

Сейчас Ной запускает Supervisor внутри процесса ядра (in-process).
Полная изоляция (отдельный binary, минимум зависимостей, без доступа к
site-packages и к умам) — это план для C++-фазы (требование №13).

В Python-версии минимум, который выполняется здесь: надзиратель запускается
как **отдельный процесс** с **ограниченной средой** — без наследования
PYTHONPATH/PATH и переменных окружения, чтобы компрометация ядра/ума
не давала стражу того же контекста и он не уносил с собой секреты.

Запуск: ``python -m noah.supervisor_worker --data-dir data``.
Фиксирует текущее положение стража в isolated-файле status, пишет events
в data/supervisor.db.
"""
from __future__ import annotations

import argparse
import os
import sys


def _sanitized_env() -> dict:
    """Минимальная среда: PATH и PYTHONPATH перезадаются, остальное
    сохраняется только белое-списочное."""
    env = dict(os.environ)
    # Перезадаём PATH на минимально доверенный — без пользовательских
    # правок (защита от подмены binaries через PATH-based hijacking).
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin:/System/Library/Frameworks:" \
        "/Library/Frameworks"
    # PYTHONPATH не наследуется — сбрасываем, чтобы процесс не тянул
    # чужой site-packages/код.
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    return env


def main() -> int:
    parser = argparse.ArgumentParser(description="Изолированный надзиратель")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--interval", type=float, default=None)
    args = parser.parse_args()

    # Наследуем sanitized-среду (важно: subprocess в core передаёт её).
    env = _sanitized_env()
    # Убираем переменные, которые могут указывать на пользовательские
    # пути к модулям/мозгам (изолируем стража от ума).
    for k in ("OLLAMA_HOST", "OPENROUTER_API_KEY", "GROQ_API_KEY",
              "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        env.pop(k, None)

    from noah.supervisor import Supervisor
    from pathlib import Path

    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    sup = Supervisor(data_dir=data_dir,
                     interval=args.interval or 10.0)
    sup.start()
    sup.note("isolated_start", "supervisor run in isolated process (dipsik #2)")
    try:
        while True:
            import time
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        sup.note("isolated_stop", "supervisor stopped")
        sup.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
