"""Регрессионные тесты: каталог 394 навыков, зеркала моделей, ORT CUDA probe,
стабильность будилки/ядра, нативный краш-лог, Web3D/frozen-safety и CRLF панели.
"""
from __future__ import annotations

import io
import sys
import types
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent.parent


def test_skills_taxonomy_and_embedding_fix(monkeypatch):
    from noah.skills import SKILL_CATEGORIES, SKILL_PURPOSES, SkillRegistry

    reg = SkillRegistry()
    all_sk = reg.list_skills()
    assert len(all_sk) >= 394

    cats = reg.categories_summary()
    purps = reg.purposes_summary()
    assert len(cats) == len(SKILL_CATEGORIES) == 9
    assert len(purps) == len(SKILL_PURPOSES) == 5
    assert sum(c["count"] for c in cats) == len(all_sk)
    assert sum(p["count"] for p in purps) == len(all_sk)

    dev_only = reg.list_skills(category="dev")
    assert dev_only and all(s["category"] == "dev" for s in dev_only)
    auto_only = reg.list_skills(purpose="automation")
    assert auto_only and all(s["purpose"] == "automation" for s in auto_only)
    by_title = reg.list_skills(search="python", sort_by="title")
    titles = [str(s["title"]).lower() for s in by_title]
    assert titles == sorted(titles)

    # При llamacpp (не ollama) _embedding_scores НЕ должен ломиться в :11434
    monkeypatch.setattr("noah.config.load", lambda: {"brains": {"local": {"provider": "llamacpp"}}})
    assert reg._embedding_scores("помоги с кодом", [s["name"] for s in all_sk[:5]]) == {}


def test_modelstore_non_sharded_urls_and_dlman_mirror_fallback(tmp_path, monkeypatch):
    from noah import dlman, modelstore as ms

    for mid in ("qwen25-7b", "qwen25-14b"):
        sp = ms.model(mid)
        assert sp is not None
        assert "Qwen/Qwen2.5-" not in sp.url
        assert "bartowski/" in sp.url
        assert sp.fallback_urls

    # Проверка автоматического перехода на зеркало при HTTP 404
    monkeypatch.setattr(dlman, "_STATE", tmp_path / "dl.json", raising=False)
    calls: list[str] = []
    payload = b"GGUF_MIRROR_OK" * 8

    class _Resp(io.BytesIO):
        status = 200
        headers = {"Content-Length": str(len(payload))}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _fake_urlopen(req, timeout=120):
        u = req.full_url if hasattr(req, "full_url") else str(req)
        calls.append(u)
        if "primary.example" in u:
            raise HTTPError(u, 404, "Not Found", {}, None)
        return _Resp(payload)

    monkeypatch.setattr(dlman, "urlopen", _fake_urlopen)
    dst = tmp_path / "model.gguf"
    out = dlman.download(
        "test-mirror",
        "https://primary.example/file.gguf",
        dst,
        min_size=16,
        max_retries=1,
        fallback_urls=("https://mirror.example/file.gguf",),
    )
    assert out.read_bytes() == payload
    assert any("primary.example" in u for u in calls)
    assert any("mirror.example" in u for u in calls)


def test_firstrun_fallback_to_next_chat_candidate(tmp_path, monkeypatch):
    from noah import firstrun as fr

    fake_plan = {
        "models_dir": str(tmp_path / "models"),
        "models_dir_reason": "тест",
        "needs_server_binary": False,
        "main_model": {
            "id": "qwen25-7b",
            "name": "Qwen2.5 7B",
            "size_gb": 4.7,
            "installed": False,
        },
        "vision_model": None,
        "recommendations": [
            {"id": "qwen25-7b", "name": "Qwen2.5 7B", "size_gb": 4.7},
            {"id": "qwen3-4b", "name": "Qwen3 4B", "size_gb": 2.6},
        ],
    }
    monkeypatch.setattr(fr, "build_full_stack_plan", lambda **kw: fake_plan)
    monkeypatch.setattr("noah.config.load", lambda: {"brains": {"local": {}, "route_mode": "local_first"}})
    monkeypatch.setattr("noah.config.save", lambda c: None)

    tried: list[str] = []
    selected: list[str] = []

    def _fake_install(mid, **kw):
        tried.append(mid)
        if mid == "qwen25-7b":
            raise RuntimeError("404 Not Found")
        return tmp_path / f"{mid}.gguf"

    monkeypatch.setattr(fr, "install", _fake_install)
    monkeypatch.setattr(fr, "select", lambda mid, **kw: selected.append(mid))
    monkeypatch.setattr(fr, "model", lambda mid: types.SimpleNamespace(id=mid))

    res = fr.auto_provision_stack()
    assert res["ok"] is True
    assert tried == ["qwen25-7b", "qwen3-4b"]
    assert selected == ["qwen3-4b"]
    assert res["chat_model"] == "qwen3-4b"


def test_ort_cuda_probe_prevents_repeated_error_126(monkeypatch):
    from noah import _blue_shim as bs

    fake_ort = types.SimpleNamespace(
        get_available_providers=lambda: [
            "CUDAExecutionProvider",
            "DmlExecutionProvider",
            "CPUExecutionProvider",
        ]
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", fake_ort)
    monkeypatch.setattr(bs, "_cuda_ort_runtime_ready", lambda _ort: False)
    assert bs.select_ort_providers("auto") == ["DmlExecutionProvider", "CPUExecutionProvider"]
    assert bs.select_ort_providers("cuda") == ["DmlExecutionProvider", "CPUExecutionProvider"]
    assert bs.select_ort_providers("cpu") == ["CPUExecutionProvider"]


def test_core_voice_service_no_wake_restart_on_tts_only_change(monkeypatch):
    from noah import core, voice_engine as ve

    old_cfg = {
        "voice": {"wake_enabled": True, "tts_voice": "v1", "tts_device": "cpu"},
        "ui": {"language": "ru"},
    }
    vs = core.VoiceService(old_cfg, lambda *_a: None)
    vs._built = True

    reconf_calls: list[dict] = []
    restart_calls: list[str] = []
    monkeypatch.setattr(ve.ENGINE, "reconfigure", lambda cfg: reconf_calls.append(cfg) or {})
    monkeypatch.setattr(vs, "start_wake", lambda **kw: restart_calls.append("start_wake"))
    monkeypatch.setattr(vs, "stop_wake", lambda: restart_calls.append("stop_wake"))

    # Меняем только tts_voice и tts_device — рот перенастраивается, уши НЕ перезапускаются!
    new_cfg = {
        "voice": {"wake_enabled": True, "tts_voice": "v2", "tts_device": "dml"},
        "ui": {"language": "ru"},
    }
    assert vs._sig(old_cfg) == vs._sig(new_cfg)
    assert vs._tts_sig(old_cfg) != vs._tts_sig(new_cfg)
    vs.on_config_updated(new_cfg)
    assert len(reconf_calls) == 1
    assert restart_calls == []


def test_supervisor_noop_whitelist_and_loadguard_stop(monkeypatch):
    from noah import llama_server as ls, loadguard, supervisor as sup

    cfg = {"security": {"auto_adapt_whitelist": True}}
    monkeypatch.setattr("noah.config.load", lambda: cfg)
    saved = []
    monkeypatch.setattr("noah.config.save", lambda c: saved.append(c))
    logged = []
    monkeypatch.setattr(sup, "_log_host_change", lambda *a: logged.append(a))

    r = sup.set_auto_adapt_enabled(True, who="settings_save")
    assert r["ok"] and r.get("unchanged") is True
    assert saved == [] and logged == []

    # LoadGuard должен вызывать llama_server.stop()
    stopped = []
    monkeypatch.setattr(ls, "_procs", {"main": object()})
    monkeypatch.setattr(ls, "stop", lambda: stopped.append("ok"))
    out = loadguard.release_vram_for_studio()
    assert stopped == ["ok"]
    assert "llama-server" in out["freed"]


def test_journal_native_crash_collection(tmp_path, monkeypatch):
    from noah import journal

    monkeypatch.setattr(journal, "_crash_dir_override", tmp_path, raising=False)
    monkeypatch.setattr(journal, "crash_dir", lambda: tmp_path)
    monkeypatch.setattr(journal, "error", lambda *a, **kw: None)
    monkeypatch.setattr(journal, "tail", lambda n=60: ["line1", "line2"])

    nf = tmp_path / "native_fatal.log"
    nf.write_text("Fatal Python error: Segmentation fault\nCurrent thread 0x01:\n", encoding="utf-8")
    journal._collect_previous_native_crash()
    assert not nf.exists()
    reports = list(tmp_path.glob("crash_*_native.log"))
    assert len(reports) == 1
    assert "Segmentation fault" in reports[0].read_text(encoding="utf-8")


def test_frozen_safe_subprocess_and_web3d_and_panel_contracts(monkeypatch):
    from noah.actions import studio as studio_act
    from noah.ui import avatar_lib as alib, render_sprites

    # 1. frozen safe run_render_sprites
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    rendered = []
    monkeypatch.setattr(render_sprites, "render", lambda **kw: rendered.append(kw))
    monkeypatch.setattr(alib, "sprites_ready", lambda st: True)
    assert alib.run_render_sprites(style="samurai", model_path="/tmp/m.glb") is True
    assert rendered and rendered[0]["style"] == "samurai"

    # 2. frozen safe studio_engine_install dry_run
    monkeypatch.setattr("shutil.which", lambda cmd: None if "python" in cmd or cmd == "py" else "/usr/bin/git")
    res = studio_act.studio_engine_install("comfyui", dry_run=True)
    assert res["ok"] is True
    assert not any("Noah.exe" in " ".join(c) or "-m" in " ".join(c) for c in res["commands"])

    # 3. scene.js содержит setPaused, loadNonce и texture.dispose()
    scene_js = (ROOT / "noah" / "ui" / "web3d" / "scene.js").read_text(encoding="utf-8")
    assert "setPaused(" in scene_js
    assert "loadNonce" in scene_js
    assert "normalMap" in scene_js and "roughnessMap" in scene_js

    # 4. wake.py не содержит одностороннюю трещотку min(rms, noise)
    wake_src = (ROOT / "noah" / "wake.py").read_text(encoding="utf-8")
    assert "min(rms, noise)" not in wake_src

    # 5. panel.py — строгий CRLF, без s.role, с AA_ShareOpenGLContexts и no-op silent save
    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n"), "panel.py должен иметь строгий CRLF"
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert "s.role" not in panel_src
    assert "AA_ShareOpenGLContexts" in panel_src
    assert "set_paused(" in panel_src
    assert "cfg_changed = (cfg != prev_cfg)" in panel_src
