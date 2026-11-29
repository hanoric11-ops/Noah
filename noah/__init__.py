"""
Noah — AI assistant system

This is the main module initialization file.
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

# v0.30.0 «Пути данных — один источник правды» (аудит п.1.4): DATA_DIR
# больше не hardcoded — это app_data_dir() из noah/paths.py (data/ рядом
# с программой, иначе общая C:/ProgramData/Noah). actions/avatar и
# прочие потребители получают ОДНУЮ папку данных.
from noah.paths import app_data_dir  # noqa: E402  — paths не зависит от noah

DATA_DIR = app_data_dir()
LOG_DIR = BASE_DIR / "logs"

for _d in (DATA_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

APP_NAME = "Noah"
__all__ = ("BASE_DIR", "LOG_DIR", "DATA_DIR", "__version__", "APP_NAME")
__version__ = "0.33.24"
