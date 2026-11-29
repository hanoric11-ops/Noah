"""Тесты noah/firstrun.py (пункт 1: визард первого запуска)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.firstrun as fr


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    import noah.config as cfg_mod
    monkeypatch.setattr(cfg_mod, "save", lambda d: None)
    monkeypatch.setattr(cfg_mod, "load", lambda: {
        "brains": {"local": {}, "route_mode": "local_first"},
        "firstrun": {},
    })
    # песочница — 3.8 ГБ; подменяем железо на «сильную машину», чтобы
    # рекомендации были честно непустыми
    monkeypatch.setattr("noah.hwprobe.probe", lambda force=False: {
        "cpu": "тестовый ЦП", "cpu_cores": 12, "ram_gb": 32.0,
        "disk_free_gb": 200.0, "gpu_name": "RTX-тестовая", "gpu_vram_gb": 12.0,
        "studio_mode": "gpu", "probed": "now",
    })


def test_needs_wizard_delegates():
    """needs_wizard() — то же, что modelstore.needs_wizard."""
    assert fr.needs_wizard() == True


def test_wizard_plan_shape():
    plan = fr.wizard_plan()
    assert plan["needed"] is True
    assert plan["hardware_line"]
    assert isinstance(plan["recommendations"], list)
    assert plan["status"]


def test_run_wizard_autoselect(monkeypatch):
    """Автовыбор: ставится первая рекомендация, installed+select проходят."""
    installed = []
    monkeypatch.setattr(fr, "install", lambda mid, progress=None: installed.append(mid))
    monkeypatch.setattr(fr, "select", lambda mid, route_mode="local_first": f"ok:{mid}")
    out = fr.run_wizard()
    assert out["ok"] is True
    assert installed, "должна быть установка модели"
    assert out["chosen"] in installed
    assert "без Ollama" in out["message"]


def test_run_wizard_choose_callback(monkeypatch):
    """Колбэк выбора — выбираем конкретную модель."""
    monkeypatch.setattr(fr, "install", lambda mid, progress=None: None)
    monkeypatch.setattr(fr, "select", lambda mid, route_mode="local_first": f"ok:{mid}")

    def choose(recs):
        return recs[-1]["id"] if recs else None

    out = fr.run_wizard(choose=choose)
    assert out["ok"] is True
    assert out["chosen"] == choose(fr.wizard_plan()["recommendations"])


def test_run_wizard_choose_bad_id_falls_back(monkeypatch):
    """Колбэк вернул плохой id — автовыбор первой рекомендации."""
    monkeypatch.setattr(fr, "install", lambda mid, progress=None: None)
    monkeypatch.setattr(fr, "select", lambda mid, route_mode="local_first": None)
    out = fr.run_wizard(choose=lambda recs: "bad-id")
    assert out["ok"] is True
    assert out["chosen"]


def test_run_wizard_progress_passed(monkeypatch):
    """Прогресс-колбэк передаётся в install."""
    seen = []
    def fake_install(mid, progress=None):
        if progress:
            progress(0.5, "половина")
    def fake_select(mid, route_mode="local_first"):
        return "ok"
    monkeypatch.setattr(fr, "install", fake_install)
    monkeypatch.setattr(fr, "select", fake_select)

    def progress(p, note):
        seen.append((p, note))

    fr.run_wizard(progress=progress)
    assert seen and seen[0][0] == 0.5


def test_run_wizard_no_fitting_model(monkeypatch):
    """Железо не позволяет ни одну модель — честный отчёт."""
    monkeypatch.setattr(fr, "recommend", lambda prof=None, limit=3: [])
    out = fr.run_wizard()
    assert out["ok"] is False
    assert "не хватает" in out["message"] or "не позволяет" in out["message"]
