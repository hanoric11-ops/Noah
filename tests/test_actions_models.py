"""Тесты noah/actions/models.py (пункт 1: управление моделями через actions)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from noah.actions import REGISTRY


EXPECTED = {
    "models_status": "safe",
    "models_recommend": "safe",
    "models_install": "confirm",
    "models_select": "confirm",
    "models_remove": "confirm",
    "models_set_route": "confirm",
    "models_wizard": "confirm",
}


def test_models_actions_registered():
    """Все действия моделей в REGISTRY с нужными уровнями риска."""
    for name, risk in EXPECTED.items():
        assert name in REGISTRY, f"{name} не зарегистрировано"
        assert REGISTRY[name].risk == risk, f"{name}: risk={REGISTRY[name].risk}"


def test_models_status_runs():
    out = REGISTRY["models_status"].func()
    assert "Локальные модели" in out


def test_models_recommend_runs():
    out = REGISTRY["models_recommend"].func()
    assert "Железо" in out


def test_models_set_route_valid(monkeypatch):
    import noah.config as cfg_mod
    saved = {}
    monkeypatch.setattr(cfg_mod, "save", lambda d: saved.update(d))
    monkeypatch.setattr(cfg_mod, "load", lambda: {"brains": {}})
    out = REGISTRY["models_set_route"].func("local_only")
    assert "local_only" in out
    assert saved["brains"]["route_mode"] == "local_only"


def test_models_set_route_invalid():
    out = REGISTRY["models_set_route"].func("bad-mode")
    assert "Неверный режим" in out


def test_models_install_unknown():
    out = REGISTRY["models_install"].func("unknown-id")
    assert "Нет такой модели" in out


def test_models_select_unknown():
    out = REGISTRY["models_select"].func("unknown-id")
    assert "Нет такой модели" in out


def test_models_remove_unknown():
    out = REGISTRY["models_remove"].func("unknown-id")
    assert "Нет такой модели" in out
