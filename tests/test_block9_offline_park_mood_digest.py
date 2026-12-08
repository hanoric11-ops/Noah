"""Тесты Блока 9: Оффлайн-команды без LLM, Park & Resume, Mood/Tone и Дневной дайджест."""
from __future__ import annotations

from datetime import datetime
import json


def test_offline_commands_grammar_and_guards():
    from noah.offline_commands import match_and_execute_offline

    dt = datetime(2026, 12, 8, 14, 35)
    r_time = match_and_execute_offline("который час", now_dt=dt)
    assert r_time is not None and "14:35" in r_time.reply

    r_date = match_and_execute_offline("какая дата", now_dt=dt)
    assert r_date is not None and "8 декабря 2026" in r_date.reply

    r_batt = match_and_execute_offline("заряд батареи", battery_fn=lambda: {"percent": 87, "plugged": True})
    assert r_batt is not None and "87%" in r_batt.reply

    calls = []
    r_vol = match_and_execute_offline(
        "поставь громкость на 45%",
        volume_setter=lambda v: calls.append(("vol", v)) or f"Громкость: {v}%",
    )
    assert r_vol is not None and calls == [("vol", 45)]

    r_br = match_and_execute_offline(
        "яркость 80",
        brightness_setter=lambda b: {"ok": True, "level": b, "message": f"Яркость {b}%"},
    )
    assert r_br is not None and "80%" in r_br.reply

    r_med = match_and_execute_offline(
        "следующий трек",
        media_sender=lambda cmd: {"ok": cmd == "next"},
    )
    assert r_med is not None and r_med.action == "offline_media_next"

    r_app = match_and_execute_offline(
        "заглуши chrome",
        app_volume_fn=lambda app, muted=None, level_pct=None: {"ok": True, "matched": [app], "muted": muted},
    )
    assert r_app is not None and "chrome" in r_app.reply

    # Guards: persona, attachments, complex query, URLs
    assert match_and_execute_offline("громкость 45", persona_slug="cat") is None
    assert match_and_execute_offline("громкость 45", has_attachments=True) is None
    assert match_and_execute_offline("как работает громкость в windows?") is None
    assert match_and_execute_offline("проверь https://example.com громкость 45") is None


def test_home_widgets_park_and_resume(tmp_path):
    from noah.home_widgets import HomeWidgetsStore

    st = HomeWidgetsStore(data_dir=tmp_path, profile="tester")
    p1 = st.park_task("Рефакторинг auth", context="auth.py:142", active_window="VS Code", open_apps=["code", "firefox"], note="проверить JWT")
    assert p1["ok"] is True
    assert p1["parked_total"] == 1

    st2 = HomeWidgetsStore(data_dir=tmp_path, profile="tester")
    items = st2.list_parked()
    assert len(items) == 1
    assert items[0]["title"] == "Рефакторинг auth"

    res = st2.resume_task()
    assert res["ok"] is True
    assert "auth.py:142" in res["summary"]
    assert "JWT" in res["summary"]
    assert res["item"]["status"] == "resumed"

    dl = st2.delete_parked(res["item"]["id"])
    assert dl["ok"] is True
    assert dl["parked_total"] == 0


def test_companion_mood_and_tone_detection(tmp_path):
    from noah.companion_life import CompanionLifeEngine, detect_user_tone

    assert detect_user_tone("Устал, ничего не работает, ошибка достала")["tone"] == "stressed"
    assert detect_user_tone("Срочно нужен фикс!!")["tone"] == "urgent"
    assert detect_user_tone("Спасибо большое, круто получилось!")["tone"] == "positive"
    assert detect_user_tone("Ахах ну прикол))")["tone"] == "playful"

    eng = CompanionLifeEngine(tmp_path)
    st1 = eng.update_mood_from_interaction("Устал, всё сломалось")
    assert st1["mood"] == "empathetic"
    assert st1["last_tone"] == "stressed"
    assert st1["empathy_hint"]

    st2 = eng.update_mood_from_interaction("Срочно помоги!!", metrics={"cpu_pct": 95})
    assert st2["mood"] == "focused"
    assert st2["energy"] < 82


def test_memory_daily_digest_and_mind_action(tmp_path):
    from noah.mind import Mind
    from noah.mind.memory import KnowledgeStore, MemoryConsolidator

    ks = KnowledgeStore(tmp_path / "memory.db")
    try:
        ks.remember("Пользователь любит эспрессо без сахара", topic="еда", importance=2)
        ks.remember("Рабочий стек: Python и PySide6", topic="разработка", importance=2)
        ks.add_reflection("тест", "Проверка", "Все тесты зелёные")

        cons = MemoryConsolidator()
        dig = cons.build_daily_digest(
            ks,
            parked_tasks=[{"title": "Написать отчёт", "status": "parked"}],
            reminders=[{"text": "Позвонить коллеге"}],
            hours=24,
        )
        assert dig["status"] == "ok"
        assert "эспрессо" in dig["markdown"]
        assert "Написать отчёт" in dig["markdown"]
        assert dig["stats"]["parked_open"] == 1
    finally:
        ks.close()

    mind = Mind(data_dir=tmp_path / "mind")
    try:
        mind.mind_action("remember", content="Мой проект называется Ной", topic="проект")
        w = mind.mind_action("what_i_know", limit=50)
        assert w["status"] == "ok"
        assert len(w["notes"]) >= 1
        d = mind.mind_action("daily_digest", hours=24)
        assert d["status"] == "ok"
        assert "Ной" in d["markdown"]
    finally:
        mind.close()


def test_registry_and_core_offline_short_circuit(tmp_path, monkeypatch):
    from noah.actions import REGISTRY
    import noah.actions.companion as comp_act
    from noah.core import NoahCore

    assert "park_resume" in REGISTRY
    assert "companion_mood" in REGISTRY
    assert "daily_digest" in REGISTRY

    monkeypatch.setattr(comp_act, "DATA_DIR", tmp_path)
    out_p = REGISTRY["park_resume"].func(action="park", title="Тест-задача", context="строка 10")
    assert "Запарковал" in out_p
    out_r = REGISTRY["park_resume"].func(action="resume")
    assert "Тест-задача" in out_r
    mood_json = json.loads(REGISTRY["companion_mood"].func(action="detect", text="Спасибо, супер!"))
    assert mood_json["mood"] == "cheerful"

    # Проверка, что NoahCore._do_chat перехватывает оффлайн-команду без обращения к Router.chat()
    class _ForbiddenRouter:
        def chat(self, *a, **kw):
            raise AssertionError("Router.chat() не должен вызываться для детерминированной оффлайн-команды!")

    core = object.__new__(NoahCore)
    core._router = _ForbiddenRouter()
    core._config = {}
    core._profile = "default"
    core._home_widgets_dir = tmp_path
    core._bus = None
    core._answer_cache = {}
    import threading
    core._answer_cache_lock = threading.Lock()

    ans = NoahCore._do_chat(core, [{"role": "user", "content": "который час"}])
    assert isinstance(ans, dict)
    assert "Сейчас " in ans["content"]

    from pathlib import Path
    panel_src = (Path(__file__).resolve().parents[1] / "noah" / "ui" / "panel.py").read_text(encoding="utf-8")
    assert "btn_hw_tab_parked" in panel_src
    assert '"action": "park_task"' in panel_src
    assert '"action": "resume_task"' in panel_src
    assert '"action": "delete_parked"' in panel_src
