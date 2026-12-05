"""
Noah — AI assistant system

This is the main module initialization file.
"""
import sys
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))
RESOURCE_DIR = Path(
    getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)
).resolve()
BASE_DIR = (
    Path(sys.executable).resolve().parent
    if IS_FROZEN
    else Path(__file__).resolve().parent.parent
)
for _p in (BASE_DIR, RESOURCE_DIR):
    _ps = str(_p)
    if _ps not in sys.path:
        sys.path.insert(0, _ps)

# v0.30.0 «Пути данных — один источник правды» (аудит п.1.4): DATA_DIR
# больше не hardcoded — это app_data_dir() из noah/paths.py (data/ рядом
# с программой, иначе общая C:/ProgramData/Noah). actions/avatar и
# прочие потребители получают ОДНУ папку данных.
from noah.paths import app_data_dir  # noqa: E402  — paths не зависит от noah

DATA_DIR = app_data_dir()
try:
    LOG_DIR = BASE_DIR / "logs"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _probe = LOG_DIR / ".noah_log_probe.tmp"
    _probe.write_text("ok", encoding="utf-8")
    _probe.unlink(missing_ok=True)
except Exception:
    LOG_DIR = DATA_DIR / "logs"
    LOG_DIR.mkdir(parents=True, exist_ok=True)

DATA_DIR.mkdir(parents=True, exist_ok=True)

APP_NAME = "Noah"
__all__ = (
    "BASE_DIR",
    "RESOURCE_DIR",
    "IS_FROZEN",
    "LOG_DIR",
    "DATA_DIR",
    "__version__",
    "APP_NAME",
)
__version__ = "0.37.2"
