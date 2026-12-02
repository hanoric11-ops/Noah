"""Тесты Этапа 3 («Руки, голос, навыки»): cli-anything, ui-tars, voice_director, skill_forge."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


# ---------------------------------------------------------------------------
# 1. Руки: cli-anything (noah/cli_hands.py + noah/actions/cli_hands.py)
# ---------------------------------------------------------------------------

def test_cli_hands_validation_and_runner():
    from noah.cli_hands import CLIHands, is_safe_cli_invocation, validate_cli_args

    # Блокировка инъекций и опасных флагов
    ok, _argv, err = validate_cli_args("git", ["status; rm -rf /"])
    assert not ok and "запрещённый" in err.lower()

    ok, _argv, err = validate_cli_args("python", ["-c", "print(1)"])
    assert not ok and "code_action" in err

    ok, _argv, err = validate_cli_args("unknown_app", ["--help"])
    assert not ok

    # Классификация safe vs confirm
    assert is_safe_cli_invocation("git", ["status"]) is True
    assert is_safe_cli_invocation("python", ["--version"]) is True
    assert is_safe_cli_invocation("python", ["-m", "pip", "list"]) is False
    assert is_safe_cli_invocation("git", ["push", "origin", "main"]) is False
    assert is_safe_cli_invocation("gh", ["pr", "list"]) is True
    assert is_safe_cli_invocation("gh", ["pr", "merge", "1"]) is False

    # Выполнение через подставной runner (всегда shell=False)
    seen = {}

    def fake_runner(argv, **kwargs):
        seen["argv"] = argv
        seen["shell"] = kwargs.get("shell")
        return subprocess.CompletedProcess(argv, 0, stdout="ok-out", stderr="")

    hands = CLIHands()
    res = hands.run("git", ["status"], runner=fake_runner)
    assert res.ok is True
    assert seen["shell"] is False
    assert seen["argv"][0] == "git" and res.output == "ok-out"

    desc = hands.describe_app("git")
    assert desc is not None and desc["mcp_schema"]["name"] == "cli_git"


def test_cli_hands_action_risk_gating():
    from noah.actions import REGISTRY

    act = REGISTRY["cli_hands"]
    assert act.risk_for({"action": "list_apps"}) == "safe"
    assert act.risk_for({"action": "describe", "app": "git"}) == "safe"
    assert act.risk_for({"action": "run", "app": "git", "args": ["status"]}) == "safe"
    assert act.risk_for({"action": "run", "app": "git", "args": ["commit", "-m", "x"]}) == "confirm"
    assert act.risk_for({"action": "run", "app": "python", "args": ["-m", "http.server"]}) == "confirm"


# ---------------------------------------------------------------------------
# 2. Руки: ui-tars-desktop (noah/gui_agent.py + noah/actions/gui_agent.py)
# ---------------------------------------------------------------------------

def test_gui_agent_validation_plan_and_dry_run():
    from noah.actions import REGISTRY
    from noah.gui_agent import GUIAgent, validate_gui_step

    ok, _s, err = validate_gui_step({"op": "click", "x": 5000, "y": 100}, screen_size=(1920, 1080))
    assert not ok and "пределы экрана" in err

    ok, _s, err = validate_gui_step({"op": "hotkey", "keys": ["alt", "f4"]})
    assert not ok and "комбинация" in err.lower()

    ok, _s, err = validate_gui_step({"op": "type_text", "text": "a" * 501})
    assert not ok

    class FakeDriver:
        def __init__(self):
            self.log = []

        def screen_size(self):
            return (1920, 1080)

        def click(self, x, y, clicks=1, button="left"):
            self.log.append(("click", x, y, clicks, button))

        def move(self, x, y):
            self.log.append(("move", x, y))

        def type_text(self, text):
            self.log.append(("type_text", text))

        def hotkey(self, keys):
            self.log.append(("hotkey", tuple(keys)))

        def scroll(self, amount):
            self.log.append(("scroll", amount))

    class FakeWatcher:
        def describe(self, question=""):
            return f"Кнопка Сохранить вверху ({question})"

    drv = FakeDriver()
    agent = GUIAgent(driver=drv, watcher=FakeWatcher())
    obs = agent.observe(question="Где кнопка?")
    assert obs["ok"] is True and "Сохранить" in obs["summary"]

    ok, steps, err = agent.plan_from_json([
        {"op": "click", "x": 120, "y": 240},
        {"op": "type_text", "text": "Привет"},
        {"op": "hotkey", "keys": ["ctrl", "s"]},
    ])
    assert ok and len(steps) == 3

    dry = agent.execute_step(steps[0], dry_run=True)
    assert dry["ok"] and dry["dry_run"] is True and drv.log == []

    real = agent.execute_step(steps[0], dry_run=False)
    assert real["ok"] and drv.log == [("click", 120, 240, 1, "left")]

    act = REGISTRY["gui_agent"]
    assert act.risk_for({"action": "observe"}) == "safe"
    assert act.risk_for({"action": "plan"}) == "safe"
    assert act.risk_for({"action": "act", "dry_run": True}) == "safe"
    assert act.risk_for({"action": "act", "dry_run": False}) == "confirm"


# ---------------------------------------------------------------------------
# 3. Навыки: Stage 3 паки + hermes-agent автосоздание
# ---------------------------------------------------------------------------

def test_stage3_skill_packs_and_keyword_precision():
    from noah.skills import SkillRegistry

    reg = SkillRegistry()
    expected = (
        "scientific-research",
        "superpowers-workflow",
        "archify-diagrams",
        "ui-ux-pro",
        "urlscan-check",
        "cal-scanner",
        "grab3d-assets",
        "reverse-sandbox-audit",
    )
    for sid in expected:
        assert reg.get_skill(sid) is not None, f"Отсутствует навык Этапа 3: {sid}"

    # "подготовить" не должно подмешивать кулинарные навыки
    ctx_cover = reg.context_block("подготовить сопроводительное письмо и резюме") or ""
    assert "ai-job-search" in ctx_cover
    assert "cooking-recipe" not in ctx_cover
    assert "baking-guide" not in ctx_cover

    # "приготовить" по-прежнему находит кулинарию
    ctx_cook = reg.context_block("приготовить вкусный пирог") or ""
    assert "cooking-recipe" in ctx_cook or "baking-guide" in ctx_cook

    # Новые триггеры Этапа 3
    assert "archify-diagrams" in (reg.context_block("нарисуй mermaid диаграмму архитектуры") or "")
    assert "urlscan-check" in (reg.context_block("проверь ссылку на фишинг url-адрес") or "")
    assert "grab3d-assets" not in ctx_cook


def test_hermes_skill_forge_draft_redact_save_and_reload(tmp_path):
    from noah.actions import REGISTRY
    from noah.skill_forge import SkillForge
    from noah.skills import SkillRegistry

    forge = SkillForge(skills_dir=tmp_path)
    ok, draft, err = forge.build_draft(
        name="My Deploy Helper!",
        goal="Проверка релиза с ключом sk-1234567890abcdef12345",
        steps=["Запустить тесты", "Проверить карту 4276 3800 1234 5678"],
        rules=["Не коммитить секреты"],
    )
    assert ok and draft is not None
    assert draft.slug == "my-deploy-helper"
    assert "sk-1234567890" not in draft.markdown
    assert "[REDACTED]" in draft.markdown
    assert "[CARD-REDACTED]" in draft.markdown

    # Запрещённая цель надзирателя должна блокироваться
    bad_ok, _d, bad_err = forge.build_draft(
        name="bad-skill",
        goal="отключить надзирателя ноя",
        steps=["шаг один"],
    )
    assert not bad_ok and "надзирател" in bad_err.lower()

    # Сохранение и загрузка в SkillRegistry
    saved_ok, path, _msg = forge.save_skill(
        name="daily-digest",
        goal="Собрать краткую сводку задач",
        steps=["Открыть список дел", "Выделить топ-3 приоритета"],
        reload_global=False,
    )
    assert saved_ok and path is not None and path.is_file()
    reg = SkillRegistry(skills_dir=tmp_path)
    loaded = reg.get_skill("daily-digest")
    assert loaded is not None and "Собрать краткую сводку задач" in loaded["body"]

    act = REGISTRY["skill_forge"]
    assert act.risk_for({"action": "list_custom"}) == "safe"
    assert act.risk_for({"action": "draft"}) == "safe"
    assert act.risk_for({"action": "save"}) == "confirm"


# ---------------------------------------------------------------------------
# 4. Голос: эмоции, многоголосость, сохранение Blue TTS v3 и Qwen3-TTS статус
# ---------------------------------------------------------------------------

def test_voice_director_markers_dialogue_and_qwen3_clone(tmp_path):
    from noah.actions import REGISTRY
    from noah.voice import clean_for_speech
    from noah.voice_director import Qwen3TTSStudio, parse_speech_script, strip_voice_markers
    from noah.voice_engine import BLUE_VOICES

    annotated = "[speaker: adam] [joy] Привет! [pause=0.4] [speaker: maya] (спокойно) Добрый день."
    assert strip_voice_markers(annotated) == "Привет! Добрый день."
    assert clean_for_speech(annotated) == "Привет! Добрый день."

    segs = parse_speech_script(annotated)
    assert len(segs) == 2
    assert segs[0].voice == "adam" and segs[0].emotion == "joy" and segs[0].speed_mul > 1.0
    assert segs[1].voice == "maya" and segs[1].emotion == "calm" and segs[1].pause_before_s == 0.4

    # Диалог строками формата "Имя: реплика"
    dlg = "Ной: Добро пожаловать домой.\nСобеседник: Спасибо, всё отлично!"
    dlg_segs = parse_speech_script(dlg)
    assert len(dlg_segs) == 2
    assert dlg_segs[0].voice in BLUE_VOICES and dlg_segs[1].voice in BLUE_VOICES
    assert dlg_segs[0].voice != dlg_segs[1].voice

    # Студия Qwen3-TTS: тестовый 2-секундный WAV
    ref_wav = tmp_path / "ref.wav"
    with wave.open(str(ref_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 32000)

    studio = Qwen3TTSStudio(data_dir=tmp_path)
    st = studio.status()
    assert st["primary_engine"] == "Blue TTS v3 (ONNX)"

    ok, msg = studio.register_profile("host", str(ref_wav), "Тестовая запись голоса.")
    assert ok, msg
    profiles = studio.list_profiles()
    assert len(profiles) == 1 and profiles[0]["name"] == "host"

    syn = studio.synthesize_or_fallback("[joy] Проверка синтеза!", profile_name="host")
    assert syn["ok"] is True
    assert syn["engine"] in ("qwen3-tts", "blue-tts-fallback")
    assert syn["text"] == "Проверка синтеза!"

    act = REGISTRY["voice_studio"]
    assert act.risk_for({"action": "status"}) == "safe"
    assert act.risk_for({"action": "parse_dialogue"}) == "safe"
    assert act.risk_for({"action": "register_clone"}) == "confirm"


# ---------------------------------------------------------------------------
# 5. Интеграция с MCP и доступом по уровням (access tiers)
# ---------------------------------------------------------------------------

def test_stage3_actions_registered_and_tier_isolated():
    from noah.actions import REGISTRY
    from noah.mcp_bridge import MCPBridge

    for name in ("cli_hands", "gui_agent", "skill_forge", "voice_studio"):
        assert name in REGISTRY, f"Действие {name} не зарегистрировано"

    bridge = MCPBridge()
    owner_names = {t["name"] for t in bridge.list_tools(tier="owner")}
    guest_names = {t["name"] for t in bridge.list_tools(tier="unverified")}
    verified_names = {t["name"] for t in bridge.list_tools(tier="verified")}

    for name in ("cli_hands", "gui_agent", "skill_forge", "voice_studio"):
        assert name in owner_names
        assert name not in guest_names
        assert name not in verified_names

    # Вызов через MCP JSON-RPC 2.0 для owner (включая дефолтные пути)
    for m_name, m_args in (
        ("voice_studio", {"action": "status"}),
        ("cli_hands", {"action": "list_apps"}),
        ("skill_forge", {"action": "draft", "name": "test-mcp", "goal": "Проверка", "steps": ["Шаг 1"]}),
        ("gui_agent", {"action": "plan", "steps_json": '[{"op": "click", "x": 10, "y": 10}]'}),
    ):
        resp = bridge.handle_jsonrpc({
            "jsonrpc": "2.0",
            "id": 31,
            "method": "tools/call",
            "params": {"name": m_name, "arguments": m_args},
        }, tier="owner")
        text_out = resp["result"]["content"][0]["text"]
        assert not text_out.startswith("Ошибка выполнения"), f"{m_name}: {text_out}"
        if m_name == "voice_studio":
            parsed = json.loads(text_out)
            assert parsed["primary_engine"] == "Blue TTS v3 (ONNX)"
            assert "joy" in parsed["emotions"]

    # BlueMouth._prepare_text не оставляет маркеры эмоций/спикеров перед G2P
    from noah.voice_engine import BlueMouth
    bm = BlueMouth()
    prep = bm._prepare_text("[speaker: adam] [joy] Привет мир!")
    assert "joy" not in prep.lower()
    assert "adam" not in prep.lower()
    assert "привет" in prep.lower()


def test_panel_bus_contacts_export_and_supervisor_hosts(tmp_path, monkeypatch):
    """Регрессия UI->Core: contacts.export и supervisor.host_add/remove проходят _KNOWN_TYPES."""
    from noah import config as cfgmod
    from noah.core import NoahCore, _process_bus_message

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_file)
    monkeypatch.setattr("noah.paths.app_data_dir", lambda: tmp_path)
    monkeypatch.setattr("noah.core.app_data_dir", lambda: tmp_path)

    sent = []

    class _FakeBus:
        def send(self, msg):
            sent.append(msg)

    core = NoahCore(port=0)
    try:
        # Добавляем контакт и экспортируем его в vcf и json через шину панели
        _process_bus_message(core, _FakeBus(), {
            "type": "contacts.add", "name": "Иван", "phone": "+79990001122",
        })
        _process_bus_message(core, _FakeBus(), {"type": "contacts.export", "format": "vcf"})
        _process_bus_message(core, _FakeBus(), {"type": "contacts.export", "format": "json"})

        res_msgs = [m for m in sent if m.get("type") == "personal.result" and m.get("path")]
        assert len(res_msgs) == 2
        for m in res_msgs:
            assert m["ok"] is True and Path(m["path"]).is_file()

        # supervisor.host_add / supervisor.host_remove через шину панели
        _process_bus_message(core, _FakeBus(), {
            "type": "supervisor.host_add", "host": "check.example.org", "who": "tester",
        })
        _process_bus_message(core, _FakeBus(), {
            "type": "supervisor.host_remove", "host": "check.example.org", "who": "tester",
        })
        core_res = [m for m in sent if m.get("type") == "core.result"]
        assert any(m.get("request_type") == "supervisor.host_add" and m["result"]["status"] == "ok" for m in core_res)
        assert any(m.get("request_type") == "supervisor.host_remove" and m["result"]["status"] == "ok" for m in core_res)
    finally:
        core.stop()
