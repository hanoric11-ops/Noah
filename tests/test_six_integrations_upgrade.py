"""Тесты 6 интеграций: UI/UX Pro Max, Qwen3-TTS, System Informer, SillyTavern, Ouroboros, Winhance."""
from __future__ import annotations

import json
import sys
import types
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.actions import REGISTRY, execute  # noqa: E402
from noah.paths import set_data_dir_override  # noqa: E402


def _make_wav(path: Path, seconds: float = 2.0, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x01\x00" * int(sr * seconds))


def test_ui_ux_pro_max_skill_design_tokens_and_appgen(tmp_path):
    set_data_dir_override(str(tmp_path))
    from noah import ui_ux
    from noah.skills import SkillRegistry

    sr = SkillRegistry()
    sk = sr.get_skill("ui-ux-pro-max")
    assert sk is not None and sk["category"] == "dev"
    assert any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in sk["title"])

    st = ui_ux.status()
    assert st["ready"] is True
    assert len(st["domains"]) >= 10 and len(st["stacks"]) >= 20

    ds_res = ui_ux.build_design_system("dark fintech glassmorphism dashboard", project_name="FinHub")
    assert ds_res["ok"] is True
    tvars = ui_ux.extract_appgen_theme_vars(ds_res)
    assert tvars.get("acc") and tvars.get("bg") and tvars.get("btn-fg")
    assert tvars["acc"] != tvars["bg"]

    assert REGISTRY["ui_ux_design"].risk_for({}) == "safe"
    act_out = json.loads(execute("ui_ux_design", {"action": "design_system", "query": "minimalist SaaS analytics"}))
    assert act_out["ok"] is True and act_out["tokens_css"]

    gen_msg = execute("appgen_generate", {
        "name": "ux-probe-app",
        "kind": "web",
        "description": "Финансовый дашборд",
        "design_query": "fintech dark dashboard",
    })
    assert "ux-probe-app" in gen_msg
    css_txt = (tmp_path / "apps" / "ux-probe-app" / "style.css").read_text(encoding="utf-8")
    assert "--acc:" in css_txt and "--btn-fg:" in css_txt


def test_qwen3_tts_wavs_list_custom_voice_design_and_xvector(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    from noah.voice_director import Qwen3TTSStudio

    calls: list[tuple[str, dict]] = []

    class _FakeModel:
        def __init__(self, mid: str):
            self.mid = mid

        def generate_custom_voice(self, **kw):
            calls.append(("custom", kw))
            return [[0.1, -0.1, 0.2, -0.2] * 250], 24000

        def generate_voice_design(self, **kw):
            calls.append(("design", kw))
            return [[0.05, -0.05] * 300], 24000

        def generate_voice_clone(self, **kw):
            calls.append(("clone", kw))
            return [[0.15, -0.15] * 200], 24000

    fake_cls = types.SimpleNamespace(from_pretrained=lambda mid, **_k: _FakeModel(mid))
    fake_mod = types.ModuleType("qwen_tts")
    fake_mod.Qwen3TTSModel = fake_cls
    monkeypatch.setitem(sys.modules, "qwen_tts", fake_mod)

    studio = Qwen3TTSStudio(data_dir=tmp_path)
    studio._MODEL_CACHE.clear()

    # 1. CustomVoice (9 официальных спикеров + instruct)
    out_c = tmp_path / "custom.wav"
    r1 = studio.synthesize_or_fallback(
        "Привет из Ноя!",
        mode="custom_voice",
        speaker="Vivian",
        instruct="Warm cheerful tone",
        language="Russian",
        out_path=out_c,
    )
    assert r1["ok"] is True and r1["mode"] == "custom_voice" and out_c.is_file()

    # 2. VoiceDesign (1.7B)
    out_d = tmp_path / "design.wav"
    r2 = studio.synthesize_or_fallback(
        "Сигнал принят.",
        mode="voice_design",
        instruct="Calm deep radio announcer",
        language="Russian",
        out_path=out_d,
    )
    assert r2["ok"] is True and r2["mode"] == "voice_design" and out_d.is_file()

    # 3. x_vector_only clone без ref_text
    ref_wav = tmp_path / "ref.wav"
    _make_wav(ref_wav, seconds=2.0)
    ok_p, _ = studio.register_profile("xvec", str(ref_wav), ref_text="", x_vector_only=True)
    assert ok_p is True
    out_x = tmp_path / "clone.wav"
    r3 = studio.synthesize_or_fallback("Тест клона", profile_name="xvec", out_path=out_x)
    assert r3["ok"] is True and r3["mode"] == "clone" and out_x.is_file()
    assert any(kind == "clone" and kw.get("x_vector_only_mode") is True for kind, kw in calls)

    sp = json.loads(execute("voice_studio", {"action": "speakers"}))
    assert len(sp["custom_speakers"]) == 9
    inst = json.loads(execute("voice_studio", {"action": "install", "dry_run": True}))
    assert inst["ok"] is True and inst["dry_run"] is True


def test_system_informer_sillytavern_ouroboros_winhance(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    from noah import companions as cmp
    from noah import personas

    # 1. System Informer: живая инспекция процессов и dry_run установки
    si = json.loads(execute("system_informer", {"action": "inspect", "limit": 5}))
    assert si["ok"] is True and isinstance(si["top_mem"], list)
    si_inst = json.loads(execute("system_informer", {"action": "install", "dry_run": True}))
    assert si_inst["ok"] is True and si_inst["dry_run"] is True

    # 2. SillyTavern: мост /v1 и двусторонняя синхронизация карточек JSON
    st_dir = tmp_path / "SillyTavern"
    (st_dir / "data" / "default-user" / "characters").mkdir(parents=True, exist_ok=True)
    (st_dir / "server.js").write_text("// stub", encoding="utf-8")
    (st_dir / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("NOAH_SILLYTAVERN_DIR", str(st_dir))

    br = json.loads(execute("sillytavern", {"action": "bridge_config"}))
    assert br["ok"] is True and "/v1" in br["primary_endpoint_noah"]

    # Импорт из SillyTavern -> Noah и экспорт Noah -> SillyTavern
    (st_dir / "data" / "default-user" / "characters" / "luna.json").write_text(
        json.dumps({"spec": "chara_card_v2", "data": {"name": "Луна", "description": "Помощница"}}),
        encoding="utf-8",
    )
    sync_res = json.loads(execute("sillytavern", {"action": "sync_cards", "direction": "both"}))
    assert sync_res["ok"] is True and any("Луна" in s or "luna" in s for s in sync_res["imported"])
    assert personas.list_personas()
    assert (st_dir / "data" / "default-user" / "characters").is_dir()

    # 3. Ouroboros: запрет живого ядра Ноя + безопасная песочница + порт != 8765
    o_st = json.loads(execute("ouroboros", {"action": "status"}))
    assert o_st["port"] == 18765

    blocked = json.loads(execute("ouroboros", {
        "action": "delegate",
        "prompt": "рефакторинг",
        "workspace": str(ROOT / "noah"),
    }))
    assert blocked["ok"] is False and "Заблокировано" in blocked["error"]

    ws_out = json.loads(execute("ouroboros", {
        "action": "prepare_workspace",
        "workspace": str(ROOT / "noah" / "i18n"),
        "name": "i18n-copy",
    }))
    assert ws_out["ok"] is True and "sandbox" in ws_out["workspace"]
    dlg = json.loads(execute("ouroboros", {
        "action": "delegate",
        "prompt": "Проверь локализацию",
        "workspace": ws_out["workspace"],
        "dry_run": True,
    }))
    assert dlg["ok"] is True and dlg["dry_run"] is True and "--patch-out" in dlg["command"]

    # 4. Winhance: советы и обязательный os_backup перед запуском
    wh_adv = json.loads(execute("winhance", {"action": "advise", "profile": "privacy"}))
    assert wh_adv["ok"] is True and wh_adv["profile"] == "privacy"

    fake_exe = tmp_path / "Winhance.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setenv("NOAH_WINHANCE_BIN", str(fake_exe))
    monkeypatch.setattr(cmp.platform, "system", lambda: "Windows")
    backup_calls = []
    monkeypatch.setattr("noah.actions.system_os.create_os_backup", lambda: (backup_calls.append(1) or {"path": str(tmp_path / "bkp")}))
    popen_calls = []
    monkeypatch.setattr(cmp.subprocess, "Popen", lambda argv, **_kw: (popen_calls.append(argv) or types.SimpleNamespace(pid=4242)))

    st_wh = cmp.start_winhance(auto_backup=True)
    assert st_wh["ok"] is True and len(backup_calls) == 1 and popen_calls and popen_calls[0][0] == str(fake_exe)


def test_core_and_panel_contracts_for_new_integrations():
    from noah.core import _KNOWN_TYPES
    from noah.supervisor import guard_outbound_url

    assert "companion.action" in _KNOWN_TYPES
    assert "voice.qwen3_install" in _KNOWN_TYPES

    core_src = (ROOT / "noah" / "core.py").read_text(encoding="utf-8")
    bus_src = (ROOT / "noah" / "core_bus.py").read_text(encoding="utf-8")
    handlers_src = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / "noah" / "core_handlers").glob("*.py"))
    )
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    for tok in ("companion.action", "companion.result", "voice.qwen3_install", "ui_ux_design"):
        assert tok in core_src + bus_src + handlers_src and tok in panel_src

    for url in (
        "https://systeminformer.com/downloads",
        "https://sillytavern.app/",
        "https://ouroboros-agent.ai/",
        "https://winhance.net/",
    ):
        ok, why = guard_outbound_url(url)
        assert ok is True, f"{url}: {why}"
