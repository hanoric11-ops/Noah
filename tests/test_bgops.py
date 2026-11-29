"""Тесты noah/bgops.py + noah/loadguard.py (пункт 2: фоновые службы)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.bgops as bg
import noah.loadguard as lg


class FakeSvc:
    """Фейковая служба с set_interval — как Supervisor/SystemWatcher."""

    def __init__(self):
        self.interval = 20.0

    def set_interval(self, seconds):
        self.interval = seconds


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    bg._bg = None
    bg._active = False
    lg.stop()


def test_tight_relaxed_tables():
    assert bg.TIGHT["supervisor"] < bg.RELAXED["supervisor"]
    assert bg.TIGHT["syswatch"] < bg.RELAXED["syswatch"]
    assert bg.TIGHT["loadguard"] < bg.RELAXED["loadguard"]


def test_set_active_switches_intervals():
    sup, sw = FakeSvc(), FakeSvc()
    svc = bg.BackgroundServices(supervisor=sup, syswatch=sw)
    svc.set_active(True)
    assert sup.interval == bg.TIGHT["supervisor"]
    assert sw.interval == bg.TIGHT["syswatch"]
    assert svc.active() is True
    svc.set_active(False)
    assert sup.interval == bg.RELAXED["supervisor"]
    assert sw.interval == bg.RELAXED["syswatch"]
    assert svc.active() is False


def test_set_active_idempotent():
    """Уже в простое — повторный вызов не перезаписывает интервал."""
    sup, sw = FakeSvc(), FakeSvc()
    svc = bg.BackgroundServices(supervisor=sup, syswatch=sw)
    svc.set_active(False)   # уже False — не дёргаем
    assert sup.interval == 20.0   # конструкторное значение, без изменений


def test_start_loadguard_and_report():
    sup, sw = FakeSvc(), FakeSvc()
    svc = bg.BackgroundServices(supervisor=sup, syswatch=sw)
    svc.start()
    rep = svc.report()
    assert rep["mode"] == "прост"
    assert rep["supervisor"]["interval"] == bg.RELAXED["supervisor"]
    assert "Нагрузка" in rep["loadguard"]
    line = svc.report_line()
    assert "Фон" in line and "надзиратель" in line
    svc.stop()


def test_loadguard_sample_fallback():
    """Без psutil — запасной путь process_time работает."""
    import noah.loadguard
    monkey = pytest.MonkeyPatch()
    monkey.setattr(noah.loadguard, "_psutil", lambda: None)
    try:
        s = noah.loadguard.sample(interval=0.1)
        assert "cpu_pct" in s and "source" in s
        assert s["source"] == "process_time"
    finally:
        monkey.undo()


def test_loadguard_interval_setter():
    lg.set_interval(10.0)
    assert lg._interval == 10.0
    lg.set_interval(0.1)      # ниже минимума — поднят до 5
    assert lg._interval == 5.0


def test_loadguard_report_line_empty():
    # fresh state — нет измерений
    assert "измерения" in lg.report_line() or "ЦП" in lg.report_line()


def test_get_bgops_singleton():
    sup = FakeSvc()
    a = bg.get_bgops(supervisor=sup)
    b = bg.get_bgops()
    assert a is b
