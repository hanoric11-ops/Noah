"""Конфтест для pytest: стуль stubs, если нет внешних зависимостей.

Ной использует requests (интернет) и websockets (шина) — в CI/песочнице
они могут не быть установлены. Тесты, не связанные с этими модулями,
должны работать на pure-stdlib: поэтому здесь подменяем `requests`
заглушкой, чтобы импорт noah.* не падал.
"""
import os
import sys
import types

# PySide6: тестам не нужен дисплей — по умолчанию offscreen-платформа Qt.
# (библиотеки Qt находятся через RUNPATH $ORIGIN; системного libGL/xkb/dbus
# в песочнице нет — в site-packages/PySide6/Qt/lib лежат их заглушки)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

if "requests" not in sys.modules:
    try:
        import requests  # noqa: F401
    except Exception:
        req = types.ModuleType("requests")
        req.get = lambda *a, **k: None
        req.post = lambda *a, **k: None
        req.request = lambda *a, **k: None
        req.exceptions = types.ModuleType("requests.exceptions")

        class _ReqErr(Exception):
            pass

        req.exceptions.RequestException = _ReqErr
        req.exceptions.ConnectionError = _ReqErr
        req.exceptions.Timeout = _ReqErr
        sys.modules["requests"] = req
