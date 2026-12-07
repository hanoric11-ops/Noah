"""Регрессионные тесты: автоустановка разных моделей, кастомные GGUF, память KnowledgeStore и выгрузка RAM/VRAM."""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from noah import config as cfgmod, dlman, firstrun, loadguard, modelstore, voice_director, voice_engine
from noah.actions import REGISTRY
from noah.mind.memory import KnowledgeStore
from noah.paths import set_data_dir_override


@pytest.fixture(autouse=True)
def _isolated_sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    set_data_dir_override(tmp_path)
    cfg_p = tmp_path / "config.json"
    cfg_p.write_text(json.dumps(cfgmod.DEFAULTS, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_p)
    yield tmp_path


def _fake_dl(key, url, dst, **kw):
    p = Path(dst)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"GGUF_TEST_" + key.encode())
    dlman._record(key, status="done", url=url, path=str(p), size=p.stat().st_size)
    return p


def test_custom_gguf_install_select_status_remove(tmp_path, monkeypatch):
    """Сторонние и квантованные GGUF (hf:/URL/локальные) ставятся, видны в статусе, выбираются и удаляются."""
    with pytest.raises(ValueError):
        modelstore.install("https://evil.example.com/model.gguf")
    with pytest.raises(ValueError):
        modelstore.install("hf:owner/repo/../secret.gguf")

    monkeypatch.setattr("noah.dlman.download", _fake_dl)
    p = modelstore.install("hf:bartowski/Qwen2.5-3B-Instruct-GGUF/Qwen2.5-3B-Instruct-Q4_K_M.gguf")
    assert p.is_file() and p.name == "Qwen2.5-3B-Instruct-Q4_K_M.gguf"

    # В реестре загрузок и в списке установленных моделей
    assert dlman.entry("model:custom:Qwen2.5-3B-Instruct-Q4_K_M.gguf")["status"] == "done"
    inst_ids = [m.model_id for m in modelstore.installed_models()]
    assert "Qwen2.5-3B-Instruct-Q4_K_M.gguf" in inst_ids
    assert modelstore.is_installed("Qwen2.5-3B-Instruct-Q4_K_M.gguf")

    # Действия чата models_status / models_select / models_remove
    sel_msg = REGISTRY["models_select"].func("Qwen2.5-3B-Instruct-Q4_K_M.gguf", route_mode="local_only")
    assert "выбрана" in sel_msg
    assert modelstore.selected_model_id() == "Qwen2.5-3B-Instruct-Q4_K_M.gguf"
    assert modelstore.model_path_for_selected() == p

    st_txt = REGISTRY["models_status"].func()
    assert "Qwen2.5-3B-Instruct-Q4_K_M" in st_txt

    rem_msg = REGISTRY["models_remove"].func("Qwen2.5-3B-Instruct-Q4_K_M.gguf")
    assert "удалена" in rem_msg
    assert not p.exists()
    assert modelstore.selected_model_id() == ""


def test_models_persisted_in_knowledge_store_and_graph(tmp_path, monkeypatch):
    """Автопровизионинг, смена модели и клон голоса сохраняются и обновляются в KnowledgeStore."""
    prof = {
        "cpu": "Ryzen",
        "cpu_cores": 8,
        "ram_gb": 16.0,
        "gpu_name": "RTX 3060",
        "gpu_vram_gb": 6.0,
        "disk_free_gb": 80.0,
    }
    with patch("noah.hwprobe.probe", return_value=prof), \
         patch("noah.dlman.download", side_effect=_fake_dl), \
         patch("noah.llama_server.download_prismml_server", return_value=tmp_path / "llama-server"), \
         patch("noah.llama_server.ensure_for_config", return_value={"started": False, "reason": "mock"}):
        res = firstrun.auto_provision_stack()

    assert res["ok"] is True
    assert firstrun.needs_auto_provision() is False

    # Выбираем вторую модель (визионную) + клон голоса Qwen3-TTS
    with patch("noah.dlman.download", side_effect=_fake_dl):
        modelstore.install("smolvlm-500m-vision")
    modelstore.select("smolvlm-500m-vision")

    wav = tmp_path / "ref.wav"
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 16000 * 2)
    studio = voice_director.Qwen3TTSStudio(data_dir=tmp_path)
    ok_v, _ = studio.register_profile("narrator1", str(wav), "привет мир")
    assert ok_v is True

    ks = KnowledgeStore(tmp_path / "mind" / "memory.db")
    try:
        model_notes = [n for n in ks.notes(kind="факт", limit=50) if n.get("source") == "modelstore"]
        assert len(model_notes) == 1, "заметка о моделях должна обновляться без дублей"
        content = model_notes[0]["content"]
        assert "Qwen2.5-7B-Instruct-Q4_K_M.gguf" in content
        assert "smolvlm-500m-vision" in content
        assert "narrator1" in content
        assert model_notes[0]["version"] >= 2
        assert len(ks.history(model_notes[0]["id"])) >= 1

        node = ks.graph_node("Ной")
        assert node is not None
        assert any(l.get("relation") == "использует_модель" for l in (node.get("links") or []))
    finally:
        ks.close()


def test_core_boot_autopick_filter_modelstate_no_attr_error(tmp_path, monkeypatch):
    """Модели из installed_models() корректно фильтруются по role_hint (как в core.py и panel.py)."""
    monkeypatch.setattr("noah.dlman.download", _fake_dl)
    modelstore.install("smolvlm-500m-vision")
    (modelstore.models_dir() / "my-local-chat-Q4_K_M.gguf").write_bytes(b"GGUF_CHAT")

    inst = modelstore.installed_models()
    chat_inst = [
        s for s in inst
        if getattr(modelstore.model(s.model_id), "role_hint", getattr(s, "role_hint", "main")) != "vision"
    ]
    assert [c.model_id for c in chat_inst] == ["my-local-chat-Q4_K_M.gguf"]
    modelstore.select(chat_inst[0].model_id)
    assert modelstore.selected_model_id() == "my-local-chat-Q4_K_M.gguf"


def test_bluemouth_idle_unload_and_engine_cfg():
    """BlueMouth поддерживает публичный unload(), таймер tts_idle_unload_min и пересборку."""
    mouth = voice_engine.BlueMouth(idle_unload_min=0.05)
    mouth._tts = object()
    mouth._style = object()
    mouth._loaded_voice = "maya"
    mouth._g2p = object()

    assert mouth.unload() is True
    assert mouth._tts is None and mouth._style is None and mouth._g2p is None
    assert mouth.unload() is False

    # Проверка передачи tts_idle_unload_min через Engine.reconfigure
    eng = voice_engine.Engine()
    eng.ears = type("E", (), {
        "set_language": lambda s, l: None,
        "set_device": lambda s, d: False,
        "set_options": lambda s, **kw: False,
        "_lang": "ru",
        "_use_gigaam_enabled": False,
    })()
    eng.mouth = mouth
    eng.reconfigure({"voice": {"tts_idle_unload_min": 3, "tts_voice": "maya", "language": "ru"}})
    assert mouth._idle_unload_min == 3.0
    mouth.set_idle_unload_min(0)


def test_loadguard_releases_qwen3_tts_and_voice_gpu(monkeypatch):
    """release_vram_for_studio() сбрасывает Qwen3TTSStudio._MODEL_CACHE и GPU-сессии речи."""
    with voice_director.Qwen3TTSStudio._MODEL_CACHE_LOCK:
        voice_director.Qwen3TTSStudio._MODEL_CACHE["Qwen/Qwen3-TTS-test"] = object()

    class FakeMouth:
        _tts = object()
        _active_provider = "CUDAExecutionProvider"
        unloaded = False

        def unload(self):
            self.unloaded = True
            self._tts = None
            return True

    class FakeGigaAM:
        _sess = object()
        _provider = "CUDAExecutionProvider"
        unloaded = False

        def unload(self):
            self.unloaded = True
            self._sess = None

    fm = FakeMouth()
    fg = FakeGigaAM()
    monkeypatch.setattr(voice_engine.ENGINE, "mouth", fm)
    monkeypatch.setattr(voice_engine.ENGINE, "ears", type("E", (), {"_gigaam": fg})())

    res = loadguard.release_vram_for_studio({})
    assert "qwen3-tts:Qwen/Qwen3-TTS-test" in res["freed"]
    assert "bluetts-gpu" in res["freed"]
    assert "gigaam-gpu" in res["freed"]
    assert voice_director.Qwen3TTSStudio._MODEL_CACHE == {}
    assert fm.unloaded and fg.unloaded
