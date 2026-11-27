"""
Noah \u2014 AI assistant system

This is the main module initialization file.
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"

for _d in (DATA_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

APP_NAME = "Noah"
__all__ = ("BASE_DIR", "LOG_DIR", "DATA_DIR", "__version__", "APP_NAME")
__version__ = "0.29.7"
