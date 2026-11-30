"""Тесты noah/ui/avatar_lib.py — свои модели аватаров (v0.36.3)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.ui.avatar_lib as alib


@pytest.fixture(autouse=True)
def _isolated_avatar_dir(tmp_path, monkeypatch):
    """Изолировать папку аватаров (AVATARS_DIR) в tmp."""
    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(alib, "MANIFEST_FILE",
                        tmp_path / "avatars" / "manifest.json")
    yield


def _make_model(path: Path, size: int = 20_000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)
    return path


def test_register_custom_ok(tmp_path):
    f = _make_model(tmp_path / "hero.glb")
    entry = alib.register_custom(f)
    assert entry["style"] == "hero"
    assert entry["format"] == "glb"
    assert (alib._custom_dir() / "hero.glb").exists()
    assert f.exists()
    assert "hero" in alib.list_custom()


def test_register_custom_bad_format(tmp_path):
    f = _make_model(tmp_path / "notes.txt")
    with pytest.raises(RuntimeError, match="неверный файл модели"):
        alib.register_custom(f)


def test_register_custom_too_small(tmp_path):
    f = _make_model(tmp_path / "tiny.glb", size=100)
    with pytest.raises(RuntimeError, match="неверный файл модели"):
        alib.register_custom(f)


def test_register_custom_custom_name(tmp_path):
    f = _make_model(tmp_path / "model.glb")
    entry = alib.register_custom(f, name="Моя модель")
    assert entry["style"] == "моя-модель"


def test_scan_folder(tmp_path):
    folder = tmp_path / "models"
    _make_model(folder / "a.glb")
    _make_model(folder / "b.obj")
    _make_model(folder / "readme.md")      # не модель
    added = alib.scan_folder(folder)
    assert {a["style"] for a in added} == {"a", "b"}
    assert set(alib.list_custom()) == {"a", "b"}


def test_scan_folder_missing(tmp_path):
    with pytest.raises(RuntimeError, match="папка не существует"):
        alib.scan_folder(tmp_path / "nope")


def test_custom_path_and_remove(tmp_path):
    f = _make_model(tmp_path / "hero.glb")
    alib.register_custom(f)
    assert alib.custom_path("hero") is not None
    assert alib.remove_custom("hero") is True
    assert alib.custom_path("hero") is None
    assert "hero" not in alib.list_custom()


def test_remove_unknown():
    assert alib.remove_custom("не-существует") is False


def test_set_active_custom_requires_sprites(tmp_path):
    f = _make_model(tmp_path / "hero.glb")
    alib.register_custom(f)
    assert alib.set_active("hero") is False
    assert alib.active_style() == "android"


def test_set_active_custom_with_sprites(tmp_path):
    f = _make_model(tmp_path / "hero.glb")
    alib.register_custom(f)
    sd = alib.sprite_dir("hero")
    for state in ("idle", "thinking", "acting", "waiting_confirm", "error"):
        (sd / f"{state}.png").write_bytes(b"\x00" * 500)
    assert alib.sprites_ready("hero") is True
    assert alib.set_active("hero") is True
    assert alib.active_style() == "hero"


def test_render_custom_missing():
    assert alib.render_custom("не-существует") is False


def test_manifest_persists(tmp_path):
    f = _make_model(tmp_path / "hero.glb")
    alib.register_custom(f)
    data = alib.load_manifest()
    assert "hero" in data.get("custom", {})


def test_render_signature_has_style():
    """render_sprites.render — параметризован по стилю (v0.36.3)."""
    import inspect
    from noah.ui import render_sprites
    sig = inspect.signature(render_sprites.render)
    assert "style" in sig.parameters
    assert sig.parameters["style"].default == "samurai"
