"""Регрессия: в коде не должно быть неопределённых имён (NameError).

Этот тест ловит класс сбоев, которые ломают запуск на ПК (например,
panel.py использовал supervisor_mod без импорта). Запускается через
pyflakes (CLI), если он доступен — иначе пропускается.
"""
import os
import subprocess
import sys

import pytest


def _pyflakes_ok() -> bool:
    try:
        import pyflakes  # noqa: F401
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _pyflakes_ok(), reason="pyflakes не установлен")
def test_no_undefined_names_in_package():
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "noah")
    proc = subprocess.run(
        [sys.executable, "-m", "pyflakes", root],
        capture_output=True, text=True, timeout=120,
    )
    bad = [ln for ln in proc.stdout.splitlines()
           if "undefined name" in ln or "is not defined" in ln]
    assert not bad, "неопределённые имена в коде:\n" + "\n".join(bad)
