"""Тесты Блока 10: Audio-Beat танец, Petting, Edge-Sleep, Teach Me и 5с GameCoach HUD."""
from __future__ import annotations

import json
from pathlib import Path
import struct


def test_compute_audio_beat_and_edge_sleep():
    from noah.avatar_effects import PettingTracker, compute_audio_beat, is_edge_docked

    # Silence -> 0.0
    assert compute_audio_beat([0] * 128) == 0.0
    assert compute_audio_beat([]) == 0.0

    # Loud PCM16 signal -> strong beat
    loud = [16000, -16000] * 64
    b1 = compute_audio_beat(loud)
    assert 0.3 <= b1 <= 1.0

    # Bytes input
    raw = struct.pack("<" + "h" * len(loud), *loud)
    assert compute_audio_beat(raw) == b1

    # Edge-Sleep geometry
    assert is_edge_docked(4, 300, 160, 160, 0, 0, 1920, 1040) is True
    assert is_edge_docked(1755, 300, 160, 160, 0, 0, 1920, 1040) is True
    assert is_edge_docked(800, 875, 160, 160, 0, 0, 1920, 1040) is True
    assert is_edge_docked(800, 400, 160, 160, 0, 0, 1920, 1040) is False

    # Petting detector: back-and-forth strokes on head zone
    pt = PettingTracker(threshold_px=80.0, cooldown_sec=3.0)
    triggered = False
    for i, x in enumerate([40.0, 75.0, 42.0, 82.0, 45.0, 85.0]):
        if pt.record(x, 35.0, width=160.0, height=160.0, now_ts=10.0 + i * 0.08):
            triggered = True
            break
    assert triggered is True
    assert pt.pet_count == 1
    # Cooldown suppresses immediate re-trigger
    assert pt.record(60.0, 35.0, width=160.0, height=160.0, now_ts=11.0) is False
    # Outside head zone resets cleanly
    assert pt.record(60.0, 140.0, width=160.0, height=160.0, now_ts=20.0) is False


def test_teach_guide_engine_and_spotlight_coords():
    from noah.teach_overlay import TeachGuideEngine, resolve_hint_rect

    eng = TeachGuideEngine()
    recs = eng.list_recipes()
    assert any(r["id"] == "first_run" for r in recs)

    st = eng.start_guide("island_pro")
    assert st["ok"] is True
    assert st["active"] is True
    assert st["step_index"] == 0
    assert st["steps_total"] == 3

    st2 = eng.next_step()
    assert st2["step_index"] == 1
    st1 = eng.prev_step()
    assert st1["step_index"] == 0

    eng.next_step()
    eng.next_step()
    done = eng.next_step()
    assert done["completed"] is True
    assert done["active"] is False

    custom = eng.start_guide(json.dumps([
        {"title": "Кнопка", "instruction": "Нажмите здесь", "rect": [100, 200, 180, 50]},
    ]))
    assert custom["active"] is True
    assert custom["current"]["rect"] == [100, 200, 180, 50]
    assert eng.stop_guide()["active"] is False

    assert resolve_hint_rect("island", 1920, 1080) == (800, 4, 320, 62)
    assert resolve_hint_rect("center", 1920, 1080, [10, 20, 300, 90]) == (10, 20, 300, 90)


def test_avatar_and_web3d_block10_contracts():
    import ast

    av_src = Path("noah/ui/avatar.py").read_text(encoding="utf-8")
    av_tree = ast.parse(av_src)
    methods = {n.name for n in ast.walk(av_tree) if isinstance(n, ast.FunctionDef)}
    for req in ("set_audio_beat", "feed_audio_pcm", "set_sleep", "_push_web3d_beat", "_push_web3d_sleep"):
        assert req in methods

    js_src = Path("noah/ui/web3d/scene.js").read_text(encoding="utf-8")
    for js_api in ("setBeat(", "triggerPet(", "setSleeping(", "beatLevel:", "sleeping:"):
        assert js_api in js_src


def test_game_coach_5s_hud_payload(tmp_path):
    from noah.game_coach import GameCoachEngine, format_hud_advice

    hud = format_hud_advice("🎮 Игровой коуч · Dota 2\n• Проверьте BKB\n• Следите за Рошаном", "Dota 2")
    assert hud["ttl_sec"] == 5.0
    assert "Dota 2" in hud["title"]
    assert len(hud["text"]) <= 96
    assert "Проверьте BKB" in hud["text"]

    eng = GameCoachEngine(tmp_path)
    res = eng.coach_from_screen(window_titles=["Factorio 2.0"], ocr_text="Boiler water low", game_hint="Factorio")
    assert res["ok"] is True
    assert isinstance(res.get("hud"), dict)
    assert res["hud"]["ttl_sec"] == 5.0


def test_teach_action_registry_and_bus():
    from noah.actions import REGISTRY
    from noah.core import NoahCore, _process_bus_message

    assert "teach_me_guide" in REGISTRY
    lst = json.loads(REGISTRY["teach_me_guide"].func(action="list"))
    assert len(lst) >= 4
    st = json.loads(REGISTRY["teach_me_guide"].func(action="start", recipe="first_run"))
    assert st["active"] is True

    sent = []

    class _FakeBus:
        def send(self, m):
            sent.append(m)

    core = object.__new__(NoahCore)
    core._stopped = False
    core._config = {}
    core._profile = "default"
    core._mind = None
    core._reminders = None

    _process_bus_message(core, _FakeBus(), {"type": "teach.action", "action": "start", "recipe": "island_pro"})
    assert sent and sent[-1]["type"] == "teach.state"
    assert sent[-1]["active"] is True
    _process_bus_message(core, _FakeBus(), {"type": "teach.action", "action": "stop"})
    assert sent[-1]["active"] is False
