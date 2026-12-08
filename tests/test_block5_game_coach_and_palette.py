"""Тесты Блока 5: Игровой Companion & Screen Coaching + Быстрая палитра команд."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.game_coach import GameCoachEngine, match_game_from_titles  # noqa: E402
from noah.quick_palette import (  # noqa: E402
    RecentPaletteStore,
    safe_calc_expression,
    search_palette_commands,
)


def test_game_detection_and_session_lifecycle(tmp_path):
    assert match_game_from_titles(["Chrome", "Minecraft 1.21.4 - Fabric"]) is not None
    assert match_game_from_titles(["Notepad", "Explorer"]) is None

    eng = GameCoachEngine(tmp_path)
    d1 = eng.detect_active_game(["Dota 2"], now_ts=1000.0)
    assert d1["detected"] is True
    assert d1["game"] == "Dota 2"
    assert d1["genre"] == "moba"

    d2 = eng.detect_active_game(["Dota 2"], now_ts=1900.0)
    assert d2["duration_min"] == 15.0

    # Выход из игры — архивируем сессию
    d3 = eng.detect_active_game(["Desktop"], now_ts=2200.0)
    assert d3["detected"] is False
    summary = eng.session_summary()
    assert len(summary["sessions"]) == 1
    assert summary["sessions"][0]["game"] == "Dota 2"
    assert summary["sessions"][0]["duration_min"] == 20.0


def test_game_coach_from_screen_with_mock_router_and_fallback(tmp_path):
    eng = GameCoachEngine(tmp_path)

    # 1) Без LLM — база знаний + OCR выжимка
    res_fb = eng.coach_from_screen(
        question="где искать алмазы?",
        ocr_text="Y: 12 Health: 18/20",
        window_titles=["Minecraft 1.21"],
        router=None,
    )
    assert res_fb["ok"] is True
    assert res_fb["game"] == "Minecraft"
    assert res_fb["model"] == "knowledge-base"
    assert "Y: 12" in res_fb["advice"]

    # 2) С моком локального роутера
    class _MockRouter:
        def chat(self, msgs):
            assert "Minecraft" in msgs[0]["content"]
            assert "Creeper" in msgs[0]["content"]
            return ("Отойдите от крипера и перекройте вход блоком.", 42, "mock-llm")

    res_llm = eng.coach_from_screen(
        question="что делать?",
        ocr_text="Creeper near chest",
        window_titles=["Minecraft"],
        router=_MockRouter(),
    )
    assert res_llm["ok"] is True
    assert res_llm["model"] == "mock-llm"
    assert "крипера" in res_llm["advice"].lower()


def test_quick_palette_search_calculator_and_recent(tmp_path):
    assert safe_calc_expression("= 24 * 60") == "1440"
    assert safe_calc_expression("(1920 * 1080) / 1000") == "2073.6"
    assert safe_calc_expression("__import__('os').system('echo x')") is None
    assert safe_calc_expression("2 ** 999") is None

    res_calc = search_palette_commands("= 15 * 4")
    assert res_calc[0]["id"] == "calc.result"
    assert res_calc[0]["title"] == "= 60"

    res_nav = search_palette_commands("граф знаний")
    assert any(it["id"] == "graph.sync" for it in res_nav)
    assert any(it["id"] == "chat.ask" for it in res_nav)

    store = RecentPaletteStore(tmp_path)
    store.record("game.coach")
    top = search_palette_commands("", recent_ids=store.load())
    assert top[0]["id"] == "game.coach"


def test_block5_registry_skills_and_core_bus(tmp_path):
    import noah.actions as actions_pkg
    from noah.core import NoahCore, _process_bus_message
    from noah.skills import SkillRegistry

    reg = actions_pkg.REGISTRY
    assert "game_coach" in reg
    assert "quick_command" in reg

    sr = SkillRegistry()
    assert sr.get_skill("game-coach") is not None
    assert sr.get_skill("quick-palette") is not None
    ctx1 = sr.context_block("подсказка по игре игровой коуч") or ""
    assert "game-coach" in ctx1
    ctx2 = sr.context_block("палитра команд") or ""
    assert "quick-palette" in ctx2

    tools = NoahCore._select_tools_for_query(
        [{"function": {"name": n}} for n in reg],
        "игровой коуч подскажи по экрану",
    )
    names = {t["function"]["name"] for t in tools}
    assert "game_coach" in names

    tools_pal = NoahCore._select_tools_for_query(
        [{"function": {"name": n}} for n in reg],
        "быстрая палитра команд",
    )
    assert "quick_command" in {t["function"]["name"] for t in tools_pal}

    sent: list[dict] = []

    class _Bus:
        def send(self, msg):
            sent.append(msg)

    core = NoahCore.__new__(NoahCore)
    core._router = None
    _process_bus_message(core, _Bus(), {"type": "palette.action", "action": "search", "query": "= 7*8"})
    assert sent[-1]["type"] == "palette.result"
    assert sent[-1]["items"][0]["title"] == "= 56"

    _process_bus_message(
        core,
        _Bus(),
        {"type": "game_coach.action", "action": "coach", "game_hint": "Factorio", "ocr_text": "Iron low"},
    )
    assert sent[-1]["type"] == "game_coach.result"
    assert sent[-1]["ok"] is True
    assert "Factorio" in sent[-1]["advice"]

    raw_qc = actions_pkg.REGISTRY["quick_command"].func(query="= 6*7")
    parsed = json.loads(raw_qc)
    assert parsed[0]["title"] == "= 42"
