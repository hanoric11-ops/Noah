"""Точка входа `python -m noah.main` — тонкий переходник на run_noah.py.

История (аудит 24.11.2026): раньше main.py вёл свою жизнь и ВСЕГДА падал
с AttributeError при старте: у модуля noah.config нет атрибута brains
(там только load()/save()/DEFAULTS), а у NoahCore нет атрибута name. При
этом STATUS.txt рекомендовал именно этот способ запуска. Единый вход в
программу — run_noah.py (GUI/консоль/скрытый старт, чёрный ящик журнала,
закрытие зомби-экземпляра на порту шины) — теперь и `python -m noah.main`
ведёт туда же, никаких отдельных «жизней» больше нет.
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def main() -> None:
    import run_noah  # noqa: PLC0415 — путь уже вставлен выше

    run_noah.main()


if __name__ == "__main__":
    main()
