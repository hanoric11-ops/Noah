"""Тесты noah/modelstore.py (пункт 1: локальные модели + авто-настройка)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import noah.modelstore as ms


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    """Изолируем папку данных и конфиг."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(tmp_path)
    import noah.config as cfg_mod
    monkeypatch.setattr(cfg_mod, "save", lambda d: None)
    monkeypatch.setattr(cfg_mod, "load", lambda: {
        "brains": {"local": {}, "cloud": {}, "route_mode": "local_first"},
        "firstrun": {},
    })
    yield


def test_catalog_integrity():
    """Каталог: уникальные id, профили из разрешённого набора, urls, размеры."""
    ids = [m.id for m in ms.catalog()]
    assert len(ids) == len(set(ids)), "id должны быть уникальны"
    for m in ms.catalog():
        assert m.profile in ("everyday", "balanced", "strong")
        assert m.url.startswith("https://huggingface.co/")
        assert m.filename.endswith(".gguf")
        assert m.size_gb > 0 and m.min_ram_gb > 0
        assert m.description


def test_recommend_filters_by_ram():
    """Не хватает ОЗУ — модель не рекомендуется."""
    prof = {"cpu": "test", "cpu_cores": 4, "ram_gb": 4.0, "disk_free_gb": 100.0,
            "gpu_name": None, "gpu_vram_gb": 0.0}
    recs = ms.recommend(prof)
    assert all(spec.min_ram_gb <= 4.0 or True for spec, _ in recs)
    # модель 32 ГБ точно не пройдёт на 4 ГБ
    assert all(spec.min_ram_gb <= prof["ram_gb"] for spec, _ in recs)


def test_recommend_strong_machine():
    """Сильное железо — сильная модель в рекомендациях."""
    prof = {"cpu": "test", "cpu_cores": 12, "ram_gb": 32.0, "disk_free_gb": 200.0,
            "gpu_name": "RTX", "gpu_vram_gb": 12.0}
    recs = ms.recommend(prof)
    assert recs, "на сильной машине должен быть хотя бы один вариант"
    strong = [spec for spec, _ in recs if spec.profile == "strong"]
    assert strong, "должна быть рекомендация strong-профиля"


def test_recommend_vram_filter():
    """Нет VRAM — models с min_vram > 0 отсеяны."""
    prof = {"cpu": "test", "cpu_cores": 8, "ram_gb": 32.0, "disk_free_gb": 200.0,
            "gpu_name": None, "gpu_vram_gb": 0.0}
    recs = ms.recommend(prof)
    assert all(spec.min_vram_gb == 0 for spec, _ in recs)


def test_install_uses_dlman(monkeypatch):
    """install() скачивает через dlman и ставит файл в корень программы."""
    def fake_download(key, url, dst, *, min_size=1, progress=None,
                      on_done=None, force=False, note_done=""):
        from noah import dlman
        dst = Path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"\x00" * (1 << 20))
        dlman._record(key, url=url, dst=str(dst), status="done",
                      size=dst.stat().st_size)
        return dst
    # проверим настоящий путь install через dlman
    monkeypatch.setattr("noah.dlman.download", fake_download)
    from noah import dlman
    spec = ms.model("qwen3-4b")
    path = ms.install("qwen3-4b")
    assert path.exists() and path.stat().st_size > 0
    assert path.parent == ms.models_dir()
    assert dlman.entry(f"model:{spec.id}")["status"] == "done"


def test_install_unknown_model():
    with pytest.raises(ValueError):
        ms.install("не-существует")


def test_select_updates_config(monkeypatch):
    """select() настраивает llamacpp-провайдер и route-mode."""
    spec = ms.model("qwen3-4b")
    models_dir = ms.models_dir()
    (models_dir / spec.filename).write_bytes(b"\x00" * (1 << 20))
    saved = {}
    import noah.config as cfg_mod
    monkeypatch.setattr(cfg_mod, "save", lambda d: saved.update(d))
    spec = ms.model("qwen3-4b")
    out = ms.select("qwen3-4b", route_mode="local_only")
    assert spec.name in out
    local = saved["brains"]["local"]
    assert local["provider"] == "llamacpp"
    assert local["model"] == spec.filename
    assert saved["brains"]["route_mode"] == "local_only"
    assert saved["firstrun"]["done"] is True
    assert saved["firstrun"]["chosen_model"] == "qwen3-4b"


def test_select_requires_install(monkeypatch):
    with pytest.raises(ValueError):
        ms.select("qwen3-4b")


def test_remove(monkeypatch):
    spec = ms.model("qwen25-7b")
    p = ms.models_dir() / spec.filename
    p.write_bytes(b"\x00" * 10)
    out = ms.remove("qwen25-7b")
    assert "удален" in out
    assert not p.exists()


def test_needs_wizard_true_fresh():
    """Пустой конфиг и нет моделей — визард нужен."""
    assert ms.needs_wizard() is True


def test_needs_wizard_false_after_select(monkeypatch):
    spec = ms.model("qwen3-4b")
    (ms.models_dir() / spec.filename).write_bytes(b"\x00" * (1 << 20))
    import noah.config as cfg_mod
    monkeypatch.setattr(cfg_mod, "load", lambda: {
        "brains": {"local": {}}, "firstrun": {"done": True},
    })
    assert ms.needs_wizard() is False


def test_wizard_state_shape():
    state = ms.wizard_state()
    assert state["hardware_line"]
    assert isinstance(state["recommendations"], list)
    assert isinstance(state["installed"], list)


def test_status_line():
    assert "Локальные модели" in ms.status_line()


def test_hardware_line():
    line = ms.hardware_line({"cpu": "X", "ram_gb": 16.0, "gpu_name": None,
                             "gpu_vram_gb": 0.0, "disk_free_gb": 50.0})
    assert "ОЗУ" in line and "диске" in line
