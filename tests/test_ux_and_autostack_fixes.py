"""Тесты для 8 UX/runtime фиксов и автоподбора локального стека (модели, диски, зрение, голос)."""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import numpy as np


def _isolate_data_dir(monkeypatch, tmp_dir: Path) -> Path:
    from noah import config as cfgmod
    from noah import paths as paths_mod

    tmp_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_dir))
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(paths_mod, "_config_override", None)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_dir / "config.json")
    return tmp_dir


def test_voice_bluemouth_calm_pacing_and_prosody_pauses(tmp_path, monkeypatch):
    from noah import _blue_shim as bs
    from noah import config as cfgmod
    from noah import paths as paths_mod
    from noah.voice_engine import BlueMouth

    assert cfgmod.DEFAULTS["voice"]["voice_length_scale"] >= 1.0
    assert 0.9 <= cfgmod.DEFAULTS["voice"]["voice_speed"] <= 1.05
    assert cfgmod.DEFAULTS["voice"]["voice_sentence_silence"] >= 0.10
    assert cfgmod.DEFAULTS["voice"]["tts_voice"] == "maya"

    # Проверка миграции устаревших замедленных дефолтов при load()
    data_d = _isolate_data_dir(monkeypatch, tmp_path / "cfg_data")
    old_file = data_d / "config.json"
    old_file.write_text(
        json.dumps({
            "voice": {
                "voice_length_scale": 1.08,
                "voice_speed": 0.92,
                "voice_sentence_silence": 0.36,
            }
        }),
        encoding="utf-8",
    )
    migrated = cfgmod.load()
    assert migrated["voice"]["voice_length_scale"] == cfgmod.DEFAULTS["voice"]["voice_length_scale"]
    assert migrated["voice"]["voice_speed"] == cfgmod.DEFAULTS["voice"]["voice_speed"]
    assert migrated["voice"]["voice_sentence_silence"] == cfgmod.DEFAULTS["voice"]["voice_sentence_silence"]

    # Паузы на границах предложений (без рваных микропауз на каждой запятой)
    segs = BlueMouth._split_prosody_segments("Привет, Ной! Как дела? Всё хорошо.", base_silence=0.14)
    assert len(segs) >= 3
    assert any(p >= 0.12 for _txt, p in segs[:-1])
    assert segs[-1][1] == 0.0

    # Инвариант _chunk_text сохранён
    assert len(bs._chunk_text("Пˈервое предложˈение. Вторˈое.", max_len=200)) == 1

    # Склейка сегментов и реальных пауз в speak_wav
    monkeypatch.setattr(paths_mod, "speech_root", lambda: tmp_path)
    (tmp_path / "bluev3" / "onnx").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bluev3" / "onnx" / "vocab.json").write_text(
        json.dumps({
            "pad_id": 0,
            "char_to_id": {"_": 0, " ": 1, ".": 2, ",": 3, "p": 4, "r": 5, "a": 6, "ˈ": 7},
        }),
        encoding="utf-8",
    )
    bm = BlueMouth()
    bm._load_g2p()
    bm._g2p = lambda t: ("prˈa.", set())
    bm.ensure = lambda v=None: None
    bm._load_style = lambda v=None: setattr(bm, "_style", object())

    calls: list[dict] = []

    class _FakeTts:
        cfgs = {"blue_release": {"inference": {"steps": 6, "cfg_scale": 3.0}}}
        sample_rate = 44100

        def __call__(self, ipa, *, lang, style, total_step, speed, cfg_scale, silence_duration, text_is_phonemes):
            calls.append({"ipa": ipa, "speed": speed, "silence": silence_duration})
            return np.full((1000,), 0.25, dtype=np.float32), 44100

    bm._tts = _FakeTts()
    wav_one = bm.speak_wav("Привет")
    size_one = wav_one.stat().st_size
    calls.clear()

    wav_two = bm.speak_wav("Первое предложение. Второе предложение!")
    size_two = wav_two.stat().st_size
    assert len(calls) == 2
    assert size_two > size_one * 2  # за счёт паузы тишины между фразами


def test_wake_voice_service_dispatches_to_core_inbox(monkeypatch, tmp_path):
    from noah.core import VoiceService

    sent_bus: list[dict] = []
    dispatched: list[dict] = []

    # Изолируем от реального железа микрофона/TTS
    vs = VoiceService(
        {"voice": {"engine": "auto", "wake_word": "ной", "wake_enabled": True}},
        sent_bus.append,
        local_dispatch=dispatched.append,
    )
    vs._on_command("открой калькулятор")

    assert any(m.get("type") == "chat.user_echo" and m.get("text") == "открой калькулятор" for m in sent_bus)
    assert any(
        m.get("type") == "chat.user"
        and m.get("text") == "открой калькулятор"
        and m.get("channel") == "voice"
        for m in dispatched
    )

    # Без local_dispatch — fallback через bus_send
    sent_bus.clear()
    vs_no_local = VoiceService(
        {"voice": {"engine": "auto", "wake_word": "ной"}},
        sent_bus.append,
    )
    vs_no_local._on_command("привет")
    assert any(m.get("type") == "chat.user" and m.get("channel") == "voice" for m in sent_bus)


def test_panel_crlf_and_ui_fixes_markers():
    p = Path("noah/ui/panel.py")
    raw = p.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n"), "panel.py должен сохранять строгий CRLF"
    text = raw.decode("utf-8")
    assert "avatar_install_done = Signal(object)" in text
    assert "def _avatar_install_done_ui(" in text
    assert "def _refresh_avatar_combo(" in text
    assert "def _open_n8n_setup_dialog(" in text
    assert "def _maybe_start_autoprovision(" in text
    assert "format_review_summary" in text
    assert '"maya"' in text
    assert 'str(self.cfg.get("voice", {}).get("tts_voice", "sveta")' not in text


def test_avatar_non_android_has_no_cyan_halo():
    src = Path("noah/ui/avatar.py").read_text(encoding="utf-8")
    idx_portrait = src.index("self._style != \"android\" and self._portrait is not None")
    idx_android = src.index("def _draw_android", idx_portrait) if "def _draw_android" in src else src.index("1) мягкое свечение позади", idx_portrait)
    portrait_block = src[idx_portrait:idx_android]
    assert "QPen" not in portrait_block
    assert "drawEllipse" not in portrait_block


def test_system_default_browser_and_n8n_graceful_status(tmp_path, monkeypatch):
    from noah.actions import n8n as n8n_mod
    from noah.actions import system as sys_mod
    from noah import config as cfgmod

    # 1. Браузер по умолчанию никогда не подменяется about:blank при запуске
    _isolate_data_dir(monkeypatch, tmp_path / "sys_data")
    open_calls: list = []

    class _BrowserProc:
        pid = 4321

    monkeypatch.setattr(sys_mod, "_find_default_browser", lambda: Path("/usr/bin/firefox"))
    monkeypatch.setattr(
        sys_mod.subprocess,
        "Popen",
        lambda cmd, **kw: (open_calls.append(cmd), _BrowserProc())[1],
    )
    res_br = sys_mod.start_program("браузер")
    assert "запущен" in res_br.lower() or "открыт" in res_br.lower()
    assert open_calls and "about:blank" not in " ".join(map(str, open_calls[0]))

    # 2. n8n при недоступном сервисе даёт дружественный статус + сохраняет конфиг
    monkeypatch.setattr(n8n_mod.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        n8n_mod.requests,
        "request",
        lambda *a, **kw: (_ for _ in ()).throw(n8n_mod.requests.ConnectionError("refused")),
    )
    out = n8n_mod.n8n("workflows")
    assert isinstance(out, str)
    assert "не подключён" in out or "не запущен" in out

    saved = n8n_mod.save_config(base_url="http://127.0.0.1:5699/", api_key="secret-k")
    assert saved["base"] == "http://127.0.0.1:5699"
    cfg_after = cfgmod.load()
    assert cfg_after["n8n"]["base_url"] == "http://127.0.0.1:5699"
    assert cfg_after["n8n"]["api_key"] == "secret-k"


def test_evolution_russian_facts_and_summary_formatting(tmp_path):
    from noah.mind.evolution import EvolutionEngine, format_review_summary

    ev = EvolutionEngine(tmp_path / "evolve")
    txt = ev._facts_text(
        {
            "version": "0.37.0",
            "time": "2026-12-02 18:00",
            "python_files": 72,
            "journal_errors_tail": 0,
            "memory": {"notes": 5, "topics": 2},
            "ideas": {"total": 1, "pending": 1},
            "heartbeat": 3,
        },
        ["Проверяй диски при старте"],
    )
    assert "Модулей кода в проекте (размер кодовой базы, не показатель активности): 72" in txt
    assert "Циклов пульса системы: 3" in txt

    long_review = (
        "ВЫВОД: Система Ной работает стабильно, память заполнена корректно, критических ошибок "
        "в журнале за последнее время не обнаружено и все локальные службы отвечают вовремя.\n"
        "УРОК: Следить за свободным местом на диске."
    )
    short = format_review_summary(long_review, max_len=90)
    assert len(short) <= 95
    assert short.endswith("…") or short.endswith(".")
    # Убеждаемся, что не обрывается внутри слова
    stripped = short.rstrip("….")
    assert stripped.split()[-1] in long_review


def test_system_skills_russian_localization():
    from noah.skills import SkillRegistry

    reg = SkillRegistry()
    skills = reg.list_skills()
    assert len(skills) >= 200
    for sk in skills:
        assert sk.get("title"), f"Пустой title у {sk.get('name')}"
        assert sk.get("description"), f"Пустой description у {sk.get('name')}"
        assert any("а" <= ch.lower() <= "я" or ch in "ёЁ" for ch in sk["title"]), (
            f"title не на русском: {sk}"
        )


def test_modelstore_multidrive_and_vlm_mmproj(tmp_path, monkeypatch):
    from noah import modelstore as ms

    # 1. Выбор оптимального диска при малом месте на C: и большом на D:
    c_dir = tmp_path / "C_noah" / "models"
    d_dir = tmp_path / "D_noah" / "models"
    chosen, info = ms.select_optimal_models_dir(
        required_gb=4.0,
        persist=False,
        candidates=[
            {"path": str(c_dir), "label": "Диск C:", "mount": "C:\\", "free_gb": 8.0, "total_gb": 100.0, "is_default": True},
            {"path": str(d_dir), "label": "Диск D:", "mount": "D:\\", "free_gb": 220.0, "total_gb": 500.0, "is_default": False},
        ],
    )
    assert chosen == d_dir
    assert "оптимальный диск" in info["reason"]

    # 2. Каталог содержит VLM-модели с mmproj; загрузка качает оба файла
    v_spec = ms.model("smolvlm-500m-vision")
    assert v_spec is not None and v_spec.role_hint == "vision" and v_spec.mmproj_filename

    _isolate_data_dir(monkeypatch, tmp_path / "data")
    dl_keys: list[str] = []

    def _fake_dl(*, key, url, dst, min_size=0, progress=None, **_kw):
        dl_keys.append(key)
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_bytes(b"GGUF" * 32)
        return Path(dst)

    from noah import dlman
    monkeypatch.setattr(dlman, "download", _fake_dl)
    res_path = ms.install("smolvlm-500m-vision")
    assert res_path.exists()
    assert ms._mmproj_path(v_spec).exists()
    assert len(dl_keys) == 2
    assert ms.is_installed("smolvlm-500m-vision") is True

    # Vision-модель не путает needs_wizard() для чат-мозга
    assert ms.needs_wizard() is True
    rem_msg = ms.remove("smolvlm-500m-vision")
    assert "удалена" in rem_msg.lower()
    assert ms.is_installed("smolvlm-500m-vision") is False


def test_llama_server_vision_mmproj_and_screensense_fallback(tmp_path, monkeypatch):
    from noah import llama_server as ls
    from noah import modelstore as ms
    from noah import screensense as ss
    from PIL import Image

    _isolate_data_dir(monkeypatch, tmp_path / "data")
    v_spec = ms.model("smolvlm-500m-vision")
    assert v_spec is not None
    m_path = ms._model_path(v_spec)
    mm_path = ms._mmproj_path(v_spec)
    m_path.parent.mkdir(parents=True, exist_ok=True)
    m_path.write_bytes(b"0" * (16 << 20))
    mm_path.write_bytes(b"1" * (4 << 20))

    # Проверка _spawn args для --mmproj на порту 8082
    spawn_cmds: list[list[str]] = []

    class _DummyProc:
        pid = 9999

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_bin = tmp_path / "llama-server"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    from noah import hwprobe
    monkeypatch.setattr(
        hwprobe,
        "probe",
        lambda force=False: {"ram_gb": 16.0, "gpu_vram_gb": 8.0, "disk_free_gb": 120.0, "cpu_cores": 8, "gpu_name": "RTX 3070"},
    )
    monkeypatch.setattr(ls, "find_server_binary", lambda *a, **kw: fake_bin)
    monkeypatch.setattr(ls, "_server_help", lambda _b: "--flash-attn --jinja")
    monkeypatch.setattr(ls, "server_version_info", lambda _b: {"supports_bonsai_q2": True, "build": 9999})
    monkeypatch.setattr(ls.subprocess, "Popen", lambda cmd, **kw: (spawn_cmds.append(list(cmd)), _DummyProc())[1])
    monkeypatch.setattr(ls, "is_up", lambda port, host="127.0.0.1": int(port) in ls._procs)

    info = ls.ensure_vision_server(v_spec.id)
    assert info["ok"] is True
    assert info["port"] == ls.DEFAULT_VISION_PORT
    assert spawn_cmds and "--mmproj" in spawn_cmds[0]
    ls.stop()

    # ScreenWatcher + PIL.ImageGrab fallback + устойчивость к временному сбою захвата
    img = Image.new("RGB", (64, 48), (120, 140, 200))
    grab_state = {"calls": 0}

    def _flaky_grab():
        grab_state["calls"] += 1
        if grab_state["calls"] <= 2:
            return None
        return img

    monkeypatch.setattr(ss.ScreenWatcher, "_grab_pil_image", staticmethod(_flaky_grab))
    watcher = ss.ScreenWatcher(
        cfg={"enabled": True, "watch_interval_sec": 5, "vision_enabled": True, "vision_model": "auto"},
        data_dir=tmp_path / "data",
    )
    assert watcher._capture_thumb() is None  # 1-й сбой
    assert watcher._capture_thumb() is None  # 2-й сбой
    assert watcher._capture_thumb() is not None  # 3-й успешен

    # describe() использует локальный VLM (/v1/chat/completions) в приоритете
    monkeypatch.setattr(ss.ScreenWatcher, "_grab_pil_image", staticmethod(lambda: img))
    monkeypatch.setattr(
        ls,
        "ensure_vision_server",
        lambda model_ref="": {
            "ok": True,
            "port": 8082,
            "base_url": "http://127.0.0.1:8082/v1",
            "model": "smolvlm-500m-vision",
        },
    )

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "Открыт редактор кода Python."}}]}

    import requests as _req
    monkeypatch.setattr(_req, "post", lambda url, **kw: _FakeResp())
    desc = watcher.describe("что на экране?")
    assert "редактор кода Python" in desc


def test_firstrun_full_stack_plan_and_autoprovision(tmp_path, monkeypatch):
    from noah import config as cfgmod
    from noah import firstrun as fr
    from noah import llama_server as ls
    from noah import modelstore as ms

    _isolate_data_dir(monkeypatch, tmp_path / "data")
    monkeypatch.setattr(fr, "_ollama_reachable", lambda timeout_s=0.35: False)
    monkeypatch.setattr(
        fr.hwprobe,
        "probe",
        lambda: {"ram_gb": 16.0, "gpu_vram_gb": 8.0, "disk_free_gb": 120.0, "cpu_cores": 8, "gpu_name": "RTX 3070"},
    )
    monkeypatch.setattr(ls, "find_server_binary", lambda *a, **kw: None)

    plan = fr.build_full_stack_plan(persist_dir=False)
    assert plan["main_model"] is not None
    assert plan["vision_model"] is not None
    assert plan["needs_server_binary"] is True
    assert fr.needs_auto_provision() is True

    # Симулируем установку полного комплекта (движок + мозг + зрение)
    monkeypatch.setattr(ls, "download_prismml_server", lambda progress=None: tmp_path / "llama-server")
    installed_ids: list[str] = []

    def _fake_install(mid, progress=None):
        spec = ms.model(mid)
        mp = ms._model_path(spec)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_bytes(b"G" * (16 << 20))
        if spec.mmproj_filename:
            mmp = ms._mmproj_path(spec)
            mmp.write_bytes(b"M" * (4 << 20))
        installed_ids.append(mid)
        return mp

    monkeypatch.setattr(fr, "install", _fake_install)
    monkeypatch.setattr(ls, "ensure_for_config", lambda: {"started": True, "port": 8080})

    res = fr.auto_provision_stack()
    assert res["ok"] is True
    assert "llama-server" in res["installed"]
    assert res["chat_model"] in installed_ids
    assert res["vision_model"] in installed_ids

    cfg = cfgmod.load()
    assert cfg["brains"]["local"]["provider"] == "llamacpp"
    assert cfg["firstrun"]["chosen_model"] == res["chat_model"]
    assert cfg["screensense"]["vision_model"] == res["vision_model"]
    assert fr.needs_auto_provision() is False

    # В среде pytest (без force=True) авто-фоновый поток безопасно не стартует
    assert fr.auto_provision_async() is None
    assert inspect.signature(fr.auto_provision_async).parameters["force"].default is False
