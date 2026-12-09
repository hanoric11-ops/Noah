"""Regression audit suite for Block 2 (Command Center / Palette / Home / PWA / Workflows)
and Block 3 (Island / Teach Me / Screen Translator / Dictation / Game Coach).
"""
from __future__ import annotations

import math
from types import SimpleNamespace


def test_block2_quick_palette_home_widgets_pwa_and_workflows(tmp_path, monkeypatch):
    from noah.home_widgets import HomeWidgetsStore, clear_weather_cache, get_home_weather
    from noah.quick_palette import RecentPaletteStore, safe_calc_expression, search_palette_commands
    from noah.remote.pwa import build_remote_deck_snapshot, execute_remote_deck_action
    from noah.workflow_builder import WorkflowEngine

    # 1) quick_palette: AST calc rejects bool; search_palette_commands preserves chat.ask even when >= limit match
    assert safe_calc_expression("= True + 1") is None
    assert safe_calc_expression("= 24 * 60") == "1440"
    res_many = search_palette_commands("а", limit=5)
    assert len(res_many) == 5
    assert res_many[-1]["id"] == "chat.ask"

    rps = RecentPaletteStore(tmp_path)
    rps.record("nav.home")
    assert rps.load() == ["nav.home"]

    # 2) home_widgets: zero-width invisible tasks/notes rejected; weather error prefixes not cached as ok
    hw = HomeWidgetsStore(tmp_path, profile="work")
    assert hw.add_task("\u200b\ufeff   ")["ok"] is False
    assert hw.add_note("\u200b\xa0")["ok"] is False
    assert hw.park_task("\u200b")["ok"] is False
    t_ok = hw.add_task("Реальная задача")
    assert t_ok["ok"] is True

    clear_weather_cache()
    import noah.actions.web as web_mod
    monkeypatch.setattr(web_mod, "get_weather", lambda city: "Не удалось получить погоду для города.")
    w_err = get_home_weather(city="Москва", force=True, auto_fetch=True)
    assert w_err["ok"] is False

    # 3) remote/pwa: active profile respected + task_delete/tasks_clear_done/note_delete + /api/workflows/run summary
    import noah.config as cfg_mod
    monkeypatch.setattr(cfg_mod, "load", lambda: {"profiles": {"active": "work"}})

    snap = build_remote_deck_snapshot(data_dir=tmp_path)
    assert snap["home"]["tasks_total"] == 1
    assert snap["home"]["tasks"][0]["title"] == "Реальная задача"

    code_add, res_add = execute_remote_deck_action("/api/home", {"action": "task_add", "title": "Из PWA"}, data_dir=tmp_path)
    assert code_add == 200 and res_add["ok"] is True
    tid = res_add["item"]["id"]
    code_del, res_del = execute_remote_deck_action("/api/home", {"action": "task_delete", "id": tid}, data_dir=tmp_path)
    assert code_del == 200 and res_del["ok"] is True

    # WorkflowEngine: summary present + NaN/bool threshold resilience + PWA returns 200 on step failure vs 404 on missing
    def _exec(name, args, safe_only):
        if name == "fail_step":
            return False, "boom"
        return True, "done"

    wfe = WorkflowEngine(tmp_path, executor=_exec)
    wf = wfe.save_workflow({
        "id": "wf-err",
        "name": "Тест падения",
        "trigger_type": "system_alert",
        "trigger_config": {"ram_pct_gte": True, "cooldown_min": 5},
        "steps": [{"id": "s1", "title": "Шаг", "kind": "action", "action_name": "fail_step"}],
    })
    assert wf["id"] == "wf-err"
    runs_nan = wfe.poll_triggers(now_ts=float("nan"), metrics={"ram_pct": float("nan"), "disk_free_gb": "bad"})
    assert runs_nan == []

    code_wf, res_wf = execute_remote_deck_action("/api/workflows/run", {"id": "wf-err"}, data_dir=tmp_path)
    assert code_wf == 200 and res_wf["ok"] is False
    assert "summary" in res_wf and "завершился с ошибкой" in res_wf["summary"]

    code_missing, _ = execute_remote_deck_action("/api/workflows/run", {"id": "no-such"}, data_dir=tmp_path)
    assert code_missing == 404

    # 4) core._home_action edge cases: timer_start bool rejection, avatar_beat NaN clamp, clipboard_copy failure propagation
    from noah.core import NoahCore
    core = NoahCore.__new__(NoahCore)
    core._profile = "default"
    core._config = {}
    core._home_widgets_dir = tmp_path
    r_tmr = core._home_action({"action": "timer_start", "minutes": True})
    assert r_tmr["ok"] is False
    r_beat = core._home_action({"action": "avatar_beat", "level": float("nan")})
    assert r_beat["ok"] is True and math.isfinite(r_beat["beat_level"]) and r_beat["beat_level"] == 0.0

    import noah.actions.clip as clip_mod
    monkeypatch.setattr(clip_mod, "_clipboard_write", lambda _txt: "Ошибка доступа к буферу")
    r_clip = core._home_action({"action": "clipboard_copy", "text": "hello"})
    assert r_clip["ok"] is False


def test_block3_island_teach_translator_dictation_and_coach(tmp_path):
    from noah.dictation import clean_dictation_text
    from noah.game_coach import GameCoachEngine
    from noah.island_tools import KeepAwakeController, TimerManager, fmt_bytes, fmt_duration
    from noah.screen_translator import translate_text
    from noah.teach_overlay import TeachGuideEngine, resolve_hint_rect
    from noah.ui.island import IslandModel

    # 1) island_tools: NaN/inf/bool resilience
    assert fmt_duration(float("nan")) == "00:00"
    assert fmt_bytes(float("inf")) == "0 Б"
    tm = TimerManager()
    assert tm.start_timer(minutes=True)["duration_sec"] == 60
    synced = tm.sync_from_snapshot([
        {"id": "bad1", "remaining_sec": float("nan"), "duration_sec": 60},
        {"id": "bad2", "remaining_sec": True, "duration_sec": 60},
        {"id": "good", "remaining_sec": 120, "duration_sec": 120},
    ])
    assert [t["id"] for t in synced] == ["good"]
    ka = KeepAwakeController(spawn_inhibit_process=False)
    assert ka.enable(duration_min=True)["duration_min"] == 0

    # 2) teach_overlay: invalid / bool / NaN rect falls back safely without ValueError
    assert resolve_hint_rect("center", 1280, 720, explicit_rect=[float("nan"), 10, 100, 100]) == (427, 250, 426, 220)
    assert resolve_hint_rect("island", 1280, 720, explicit_rect=[True, 10, 100, 100]) == (480, 4, 320, 62)
    eng = TeachGuideEngine()
    st = eng.start_guide([{"title": "T", "instruction": "Body", "rect": [float("nan"), 0, 10, 10]}])
    assert st["ok"] is True and st["current"]["rect"] is None

    # 3) screen_translator: provider error strings do not pass as ok=True translations; zh/ja native check
    err_router = SimpleNamespace(chat=lambda _msgs, **_kw: ("Ошибка Ollama: модель не найдена", [], "err"))
    tr_err = translate_text("Open settings menu", target_lang="ru", router=err_router)
    assert tr_err["ok"] is False and tr_err["translated_text"] == "" and "Ошибка Ollama" in tr_err["error"]

    tr_zh = translate_text("你好世界，这是中文测试内容。", target_lang="zh", router=err_router)
    assert tr_zh["ok"] is True and tr_zh["model"].startswith("ocr-native")

    # 4) dictation: decimals, times, and URLs are not broken by punctuation spacing
    assert clean_dictation_text("версия 3.14 точка") == "Версия 3.14."
    assert clean_dictation_text("встреча в 10:30 запятая возьми 1,5 литра воды точка") == "Встреча в 10:30, возьми 1,5 литра воды."
    assert clean_dictation_text("сайт https://noah.local/docs?a=1.2 точка") == "Сайт https://noah.local/docs?a=1.2."

    # 5) game_coach: ignores provider error text and falls back to tips; passes tools=None & task_profile='simple'
    seen_kw = {}

    def _coach_chat(msgs, tools=None, task_profile="main"):
        seen_kw["tools"] = tools
        seen_kw["task_profile"] = task_profile
        return ("Ошибка провайдера: timeout", [], "err")

    gc = GameCoachEngine(tmp_path)
    coach_res = gc.coach_from_screen(
        question="Что делать?",
        game_hint="Minecraft",
        ocr_text="HP 4",
        router=SimpleNamespace(chat=_coach_chat),
    )
    assert seen_kw == {"tools": None, "task_profile": "simple"}
    assert "Ошибка провайдера" not in coach_res["advice"]
    assert "ведро воды" in coach_res["advice"]

    # 6) IslandModel: NaN reminder due_ts, invalid shelf size, invalid confirm ts
    im = IslandModel()
    im.set_confirm_pending({"id": "c1", "title": "Run", "ts": "bad"})
    assert im.confirm_pending is not None
    im.add_shelf_files([{"name": "f.txt", "path": "/tmp/f.txt", "size": "bad"}])
    assert im.shelf_items[0]["size"] == 0
    im.clear_shelf()
    im.set_reminders([{"id": 1, "text": "Позвонить", "due_ts": float("nan")}])
    disp = im.compute_display(now=100.0)
    assert disp["mode"] == "reminder" and "Позвонить" in disp["title"]
