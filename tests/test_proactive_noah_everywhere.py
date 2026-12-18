# -*- coding: utf-8 -*-
"""Тесты сквозной проактивности Ноя: фоновая забота, экран, привычки, чат, аватар, островок и PWA."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _import_qt():
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt, QPointF
        return QApplication, Qt, QPointF
    except ImportError as exc:
        pytest.skip(f"PySide6 QtWidgets unavailable in headless env: {exc}")


def test_companion_life_defaults_have_proactive_flags():
    from noah.config import DEFAULTS

    cl = DEFAULTS.get("companion_life") or {}
    assert cl.get("proactive_chat_followups") is True
    assert cl.get("proactive_avatar_initiative") is True
    assert cl.get("proactive_screen_care") is True
    assert cl.get("proactive_task_care") is True


def test_screensense_activity_profile_burst_and_stagnant(tmp_path):
    from noah.screensense import ScreenWatcher

    w = ScreenWatcher({}, tmp_path)
    idle = w.activity_profile(now_ts=1000.0)
    assert idle["state"] == "idle"
    assert idle["watching"] is True

    # Вспышка переключений (>= 12 изменений за 5 минут)
    w._events = deque([1000.0 - i * 20.0 for i in range(13)], maxlen=60)
    w._total_changes = 13
    w._last_change_ts = 1000.0
    burst = w.activity_profile(now_ts=1000.0)
    assert burst["state"] == "burst"
    assert burst["changes_last_5m"] >= 12

    # Застой (>= 45 мин без заметных перемен)
    w._events = deque([6400.0], maxlen=60)
    w._total_changes = 1
    w._last_change_ts = 6400.0
    stagnant = w.activity_profile(now_ts=10000.0)
    assert stagnant["state"] == "stagnant"
    assert stagnant["stagnant_min"] >= 59


def test_companion_life_proactive_triggers_and_48h_mute(tmp_path):
    from noah.companion_life import CompanionLifeConfig, CompanionLifeEngine

    cfg = CompanionLifeConfig(quiet_start_hour=2, quiet_end_hour=4, daily_limit=10, min_cooldown_min=0)
    eng = CompanionLifeEngine(tmp_path, config=cfg)
    eng._state["last_greeting_day"] = "2026-06-15"
    eng._state["last_wrap_day"] = "2026-06-15"

    # Полдень 13:00 (вне 8-11 утра, 19-22 вечера и вне тихих часов 2-4)
    noon = time.mktime((2026, 6, 15, 13, 0, 0, 0, 0, -1))

    # 1. Отложенный контекст (Park & Resume) -> suggested_action home_action resume_parked
    ev_park = eng.evaluate(
        now_ts=noon,
        parked_title="Рефакторинг шины",
        open_tasks=0,
        force=True,
    )
    assert ev_park is not None
    assert ev_park["kind"] == "parked_resume"
    assert ev_park["suggested_action"]["action_type"] == "home_action"
    assert ev_park["suggested_action"]["payload"]["action"] == "resume_parked"

    # Два отказа (accepted=False) по parked_resume -> 48ч мут именно этого типа
    eng.record_feedback("parked_resume", False, now_ts=noon + 10)
    st = eng.record_feedback("parked_resume", False, now_ts=noon + 20)
    assert st["feedback"]["parked_resume"]["dismissed_streak"] == 2
    assert st["feedback"]["parked_resume"]["muted_until"] > noon + 40 * 3600

    # Теперь с тем же parked_title должен сработать следующий триггер: reminders_pileup
    ev_rem = eng.evaluate(
        now_ts=noon + 60,
        parked_title="Рефакторинг шины",
        pending_reminders=4,
        force=True,
    )
    assert ev_rem is not None
    assert ev_rem["kind"] == "reminders_pileup"
    assert ev_rem["suggested_action"]["action_type"] == "switch_page"
    assert ev_rem["suggested_action"]["payload"]["page"] == "remind"

    # Экранная активность (burst) при уважении флага proactive_screen_care
    ev_scr = eng.evaluate(
        now_ts=noon + 120,
        screen_activity={"state": "burst", "changes_last_5m": 14, "stagnant_min": 0},
        force=True,
    )
    assert ev_scr is not None
    assert ev_scr["kind"] == "screen_focus_care"
    assert ev_scr["suggested_action"]["action_type"] == "pomodoro_start"

    # Отключаем экранную заботу -> переход к peak_hour_ritual
    eng.update_config(CompanionLifeConfig(
        quiet_start_hour=2,
        quiet_end_hour=4,
        daily_limit=10,
        min_cooldown_min=0,
        proactive_screen_care=False,
    ))
    ev_peak = eng.evaluate(
        now_ts=noon + 180,
        screen_activity={"state": "burst", "changes_last_5m": 14, "stagnant_min": 0},
        peak_hour=13,
        force=True,
    )
    assert ev_peak is not None
    assert ev_peak["kind"] == "peak_hour_ritual"
    assert ev_peak["suggested_action"]["action_type"] == "pomodoro_start"

    # Без peak_hour и с >= 2 задач -> tasks_digest
    ev_tasks = eng.evaluate(
        now_ts=noon + 240,
        open_tasks=5,
        peak_hour=None,
        force=True,
    )
    assert ev_tasks is not None
    assert ev_tasks["kind"] == "tasks_digest"
    assert ev_tasks["suggested_action"]["action_type"] == "chat_prompt"

    # Проверяем status() обогащённый last_event, mood_state, feedback
    full_st = eng.status(now_ts=noon + 250)
    assert full_st["last_event"]["kind"] == "tasks_digest"
    assert "mood" in full_st["mood_state"]
    assert "parked_resume" in full_st["feedback"]


def test_build_chat_followups_context_and_empty():
    from noah.companion_life import build_chat_followups

    code_items = build_chat_followups(
        "Почини ошибку pytest в этом скрипте",
        "Traceback (most recent call last): AssertionError в `tests/test_app.py`\n```python\nassert 1 == 2\n```",
    )
    assert 2 <= len(code_items) <= 3
    assert all("label" in x and "prompt" in x for x in code_items)
    assert any("тест" in x["label"].lower() or "риск" in x["label"].lower() for x in code_items)

    task_items = build_chat_followups(
        "Напомни сделать отчёт и список задач на завтра",
        "Вот подробный план отчёта по кварталу и шаги для команды.",
    )
    assert 2 <= len(task_items) <= 3
    assert any("задач" in x["label"].lower() or "напомин" in x["label"].lower() for x in task_items)

    assert build_chat_followups("", "") == []


def test_core_active_profile_and_proactive_context(tmp_path, monkeypatch):
    import noah
    from noah.core import NoahCore
    from noah.home_widgets import HomeWidgetsStore

    monkeypatch.setattr(noah, "DATA_DIR", tmp_path)
    hw = HomeWidgetsStore(tmp_path, profile="work")
    hw.add_task("Сделать сборку")
    hw.park_task("Ветка v4", context="Тесты почти зелёные")

    core = NoahCore.__new__(NoahCore)
    core._config = {"companion_life": {"enabled": True}, "profiles": {"active": "work"}}
    core._profile = "work"
    core._memory = SimpleNamespace(stats=lambda: {"sessions": 1, "messages": 2})
    core._reminders = SimpleNamespace(pending=lambda limit=1000: [{"id": 1}, {"id": 2}])
    core._tools_schema = []
    core._personal = None
    core._fileindex = None
    core._screenwatcher = None
    core._syswatch = None
    core._voice = None
    core._gpu = None
    core._chat_busy = False
    core._llm_state_dict = lambda: {"ok": True}
    core._screen_state_dict = lambda: {"watching": False}

    assert core._active_profile() == "work"
    ctx = core._collect_proactive_context()
    assert ctx["open_tasks"] >= 1
    assert ctx["pending_reminders"] == 2
    assert ctx["parked_title"] == "Ветка v4"
    assert ctx["user_busy"] is False

    stats = core._stats_payload()
    assert "mood_state" in stats
    assert "mood" in stats["mood_state"]


def test_avatar_effects_mood_and_proactive_beacon():
    from noah.avatar_effects import compute_proactive_beacon, idle_micro_habit

    assert idle_micro_habit(2.5, state="idle", mood="focused") == "attentive"
    assert idle_micro_habit(15.0, state="idle", mood="focused") == "focus"
    assert idle_micro_habit(2.5, state="thinking", mood="calm") == "focus"

    off = compute_proactive_beacon(1.0, idle_for_s=5.0, has_proactive_hint=False, initiative_enabled=False)
    assert off["beacon_active"] is False and off["pulse"] == 0.0 and off["cue_action"] == ""

    on_hint = compute_proactive_beacon(1.2, idle_for_s=10.0, mood="cheerful", has_proactive_hint=True)
    assert on_hint["beacon_active"] is True
    assert on_hint["cue_action"] in ("wave", "nod")
    assert 0.5 <= on_hint["pulse"] <= 1.0

    on_idle = compute_proactive_beacon(0.0, idle_for_s=60.0, mood="cheerful", has_proactive_hint=False, initiative_enabled=True)
    assert on_idle["beacon_active"] is False
    assert on_idle["cue_action"] == "look"
    assert on_idle["pulse"] > 0.0


def test_web3d_scene_js_proactive_api_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed")

    script = r"""
import { registerHooks } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';

const root = __ROOT__;
const vendorDir = path.join(root, 'noah/ui/web3d/vendor');
const mapAlias = new Map([
  ['three', path.join(vendorDir, 'three.module.js')],
  ['three/addons/', path.join(vendorDir, 'jsm/')],
  ['@pixiv/three-vrm', path.join(vendorDir, 'three-vrm.module.min.js')],
]);
registerHooks({
  resolve(s, c, n) {
    for (const [k, t] of mapAlias) {
      if (s === k) return n(pathToFileURL(t).href, c);
      if (k.endsWith('/') && s.startsWith(k)) return n(pathToFileURL(path.join(t, s.slice(k.length))).href, c);
    }
    return n(s, c);
  }
});

const THREE = await import('three');
const src = fs.readFileSync(path.join(root, 'noah/ui/web3d/scene.js'), 'utf8')
  .replace(/^import .*$/gm, '');
const fake2d = {
  createRadialGradient() { return { addColorStop() {} }; },
  fillRect() {},
};
const ctx = {
  THREE,
  GLTFLoader: function(){ this.register = () => {}; },
  VRMLoaderPlugin: function(){},
  VRMUtils: {},
  console, Math, Number, String, Boolean, Array, Object, Map, Set, Float32Array, Uint16Array, Uint8Array,
  URL, URLSearchParams, performance,
  window: { innerWidth: 260, innerHeight: 260, devicePixelRatio: 1, location: { search: '' }, addEventListener: () => {} },
  document: {
    getElementById: () => ({ width: 260, height: 260, style: {}, getContext: () => ({}) }),
    createElement: (t) => t === 'canvas'
      ? { width: 64, height: 64, style: {}, getContext: (k) => (k === '2d' ? fake2d : {}) }
      : { style: {}, getContext: () => null },
  },
  navigator: {}, requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setTimeout, clearTimeout,
};
ctx.window.window = ctx.window; ctx.window.THREE = THREE; ctx.self = ctx.window;
vm.createContext(ctx);
vm.runInContext(src + `
;(() => {
  ambientAura = createAmbientAura();
  const idleMsBefore = _targetIdleFrameMs();
  window.NoahAvatarAPI.setMood('cheerful');
  window.NoahAvatarAPI.triggerProactiveCue('wave', true);
  stepAmbientAura(0.016, 4.0);
  const stAfterCue = window.NoahAvatarAPI.getStats();
  const idleMsDuring = _targetIdleFrameMs();
  window.NoahAvatarAPI.clearProactiveHint();
  const stAfterClear = window.NoahAvatarAPI.getStats();
  globalThis.__RES = { idleMsBefore, idleMsDuring, stAfterCue, stAfterClear };
})();
`, ctx);
console.log(JSON.stringify(ctx.__RES));
""".replace("__ROOT__", json.dumps(str(ROOT)))

    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["stAfterCue"]["mood"] == "cheerful"
    assert out["stAfterCue"]["hasProactiveHint"] is True
    assert out["stAfterCue"]["proactivePulse"] >= 0.8
    assert out["idleMsDuring"] < out["idleMsBefore"]
    assert out["stAfterClear"]["hasProactiveHint"] is False


def test_island_model_proactive_priority_and_clear():
    from noah.ui.island import IslandModel

    m = IslandModel()
    m.set_mood("cheerful")
    m.set_proactive_event(
        {
            "kind": "tasks_digest",
            "title": "3 задачи на сегодня",
            "text": "Помогу расставить приоритеты",
            "suggested_action": {"label": "Разобрать", "action_type": "chat_prompt", "payload": {"prompt": "Помоги"}},
        },
        ttl_sec=20.0,
    )
    d = m.compute_display()
    assert d["mode"] == "proactive"
    assert d["proactive_beacon"] is True
    assert d["proactive_kind"] == "tasks_digest"
    assert d["proactive_action"]["label"] == "Разобрать"

    # Режим работы ядра перекрывает проактивный импульс
    m.set_core_state("thinking", "Думаю…")
    d2 = m.compute_display()
    assert d2["mode"] == "working"

    m.set_core_state("idle", "")
    m.clear_proactive_event()
    d3 = m.compute_display()
    assert d3["mode"] == "idle"
    assert not d3.get("proactive_beacon")


def test_remote_pwa_proactive_endpoints_and_ui(tmp_path):
    from noah.remote import _html_page
    from noah.remote.pwa import execute_remote_deck_action

    code1, res1 = execute_remote_deck_action(
        "/api/companion_life",
        {"action": "pulse_now", "force": True},
        data_dir=tmp_path,
    )
    assert code1 == 200
    assert res1["ok"] is True
    assert "mood_state" in res1 and "status" in res1

    code2, res2 = execute_remote_deck_action(
        "/api/companion_life",
        {"action": "feedback", "kind": "tasks_digest", "accepted": False},
        data_dir=tmp_path,
    )
    assert code2 == 200
    assert res2["status"]["feedback"]["tasks_digest"]["dismissed_streak"] == 1

    html = _html_page("tok123")
    assert "requestRemoteProactive" in html


def test_panel_proactive_widgets_and_handlers_present():
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    for needle in (
        "proactiveCard",
        "self.proactive_mood_chip",
        "self.proactive_act_btn",
        "self.chat_followups_bar",
        "self.cb_proactive_followups",
        "self.cb_proactive_avatar",
        "def _set_chat_followups(",
        "def _apply_mood_state(",
        "def _execute_proactive_action(",
        "proactiveClicked",
        "proactive_action_requested",
        "proactive_dismissed",
    ):
        assert needle in src, f"Missing {needle} in panel.py"


def test_qt_avatar_and_island_proactive_widgets():
    QApplication, Qt, QPointF = _import_qt()
    from noah.ui.avatar import Avatar
    from noah.ui.island import create_island_widget

    app = QApplication.instance() or QApplication([])
    assert app is not None

    av = Avatar(size=120, renderer="qpainter", style="android", roaming=False, perching=False)
    clicked = []
    av.proactiveClicked.connect(lambda: clicked.append(True))
    av.set_mood("cheerful")
    av.set_proactive_hint(
        "Совет",
        "Сделаем паузу?",
        action={"label": "Ок", "action_type": "home_action"},
        emotion="curious",
        duration_s=12.0,
    )
    snap = av.animation_snapshot()
    assert snap["mood"] == "cheerful"
    assert snap["has_proactive_hint"] is True
    assert snap["proactive_beacon"] is True
    assert snap["proactive_pulse"] > 0.0
    av._dragging = True
    av._moved = False
    av.mouseReleaseEvent(SimpleNamespace(button=lambda: Qt.LeftButton, globalPosition=lambda: QPointF(10, 10)))
    assert clicked == [True]
    av.clear_proactive_hint()
    assert av.animation_snapshot()["has_proactive_hint"] is False
    av.close()

    isl = create_island_widget()
    acts = []
    dismissed = []
    isl.proactive_action_requested.connect(lambda a: acts.append(a))
    isl.proactive_dismissed.connect(lambda k: dismissed.append(k))
    isl.push_proactive(
        {
            "kind": "tasks_digest",
            "title": "3 задачи",
            "text": "Пора сверить план",
            "suggested_action": {"label": "Сверить", "action_type": "chat_prompt", "payload": {"prompt": "Сверь"}},
        }
    )
    assert not isl._btn_proactive.isHidden()
    isl._btn_proactive.click()
    assert len(acts) == 1 and acts[0]["_kind"] == "tasks_digest"

    # Повторный push + кнопка X: бережно закрывает подсказку и шлёт dismissed, не скрывая Островок
    isl.push_proactive({"kind": "break_reminder", "title": "Отдых", "text": "Разминка", "suggested_action": {"label": "Ок"}})
    isl._on_hide_clicked()
    assert dismissed == ["break_reminder"]
    assert isl._user_hidden is False
    isl.close()


def test_evolution_pulse_deduplicates_ideas_and_reports_count(tmp_path):
    from noah.mind.evolution import EvolutionEngine

    brain_calls = []

    def fake_brain(system, user):
        brain_calls.append(1)
        return (
            "ВЫВОД: Система стабильна и готова к фоновой оптимизации памяти.\n"
            "УРОК: Нужно регулярно сжимать длинную историю диалогов.\n"
            "ИДЕЯ: Ускорить локальный поиск по заметкам | Индексировать триграммы в SQLite\n"
        )

    evo = EvolutionEngine(tmp_path / "mind", brain=fake_brain, cfg={"background_interval_min": 5, "idle_wait_sec": 0})
    evo.set_evolve(True)

    t0 = time.time() + 400.0
    p1 = evo.pulse(now=t0, user_busy=False)
    assert p1 is not None
    assert p1["new_ideas_count"] == 1
    assert p1["latest_idea_title"] == "Ускорить локальный поиск по заметкам"
    assert len(evo.ideas()) == 1

    # Повторный цикл с той же идеей не плодит дубликат и сообщает new_ideas_count == 0
    p2 = evo.pulse(now=t0 + 600.0, user_busy=False)
    assert p2 is not None
    assert p2["new_ideas_count"] == 0
    assert len(evo.ideas()) == 1


def test_core_home_action_resume_parked_and_chat_error_followups(tmp_path, monkeypatch):
    import noah
    from noah.core import NoahCore, _dispatch_bus_message
    from noah.home_widgets import HomeWidgetsStore

    monkeypatch.setattr(noah, "DATA_DIR", tmp_path)
    hw = HomeWidgetsStore(tmp_path, profile="default")
    hw.park_task("Проверка патча", context="тесты")

    core = NoahCore.__new__(NoahCore)
    core._config = {"companion_life": {"enabled": True, "proactive_chat_followups": True}, "profiles": {"active": "default"}}
    core._profile = "default"
    core._home_widgets_dir = tmp_path
    core._get_active_profile = lambda: "default"
    core._chat_seq = 1
    core._chat_cancel_event = SimpleNamespace(clear=lambda: None, is_set=lambda: False)
    core._chat_busy = False
    core._memory = SimpleNamespace(stats=lambda: {"sessions": 0, "messages": 0}, context=lambda limit=10: [], add=lambda *a, **k: None)
    core._mind = None
    core._syswatch = None
    core._reminders = None

    def boom(_req):
        raise RuntimeError("LLM server offline")

    core.handle_message = boom

    res = core._home_action({"action": "resume_parked"})
    assert res["ok"] is True
    assert res["item"]["title"] == "Проверка патча"
    assert res["hud"]["title"] == "Возврат к задаче"

    sent = []
    bus = SimpleNamespace(send=lambda pkt: sent.append(pkt))
    _dispatch_bus_message(core, bus, {"type": "chat.user", "text": "Проверь логи", "rid": "r1"})
    deadline = time.time() + 3.0
    asst = []
    while time.time() < deadline:
        asst = [m for m in list(sent) if m.get("type") == "chat.assistant"]
        if asst:
            break
        time.sleep(0.02)
    assert len(asst) == 1
    assert asst[0]["ok"] is False
    assert "mood_state" in asst[0]
    assert len(asst[0]["followups"]) >= 2


def test_reminders_parse_due_timezone_and_leap_day():
    from datetime import datetime, timezone
    from noah.reminders import parse_due

    ts_utc = parse_due("2030-06-15T12:00:00+00:00")
    assert ts_utc == pytest.approx(datetime(2030, 6, 15, 12, 0, 0, tzinfo=timezone.utc).timestamp(), abs=2.0)

    ts_leap = parse_due("29.02")
    assert ts_leap is not None
    dt_leap = datetime.fromtimestamp(ts_leap)
    assert dt_leap.month == 2 and dt_leap.day == 29


def test_quick_palette_has_proactive_command_and_panel_nav_bug_fixed():
    from noah.quick_palette import search_palette_commands

    hits = search_palette_commands("проактивный совет")
    assert any((c.get("id") if isinstance(c, dict) else getattr(c, "id", None)) == "life.pulse_now" for c in hits)

    from tests.panel_source import panel_implementation_source

    src = panel_implementation_source()
    assert "self._nav(" not in src
    assert 'if path in page_map and hasattr(self, "_switch_page"):' in src
    assert 'msg.get("action") in ("resume_task", "resume_parked")' in src
    assert 'str(msg.get("action") or "") == "wf_trigger"' in src
    assert '"mind": getattr(self, "PAGE_MIND", 12)' in src


def test_avatar_effects_mood_liveness_and_action_motion():
    from noah.avatar_effects import (
        compute_action_motion,
        compute_proactive_beacon,
        idle_micro_habit,
        mood_liveness_profile,
    )

    tired = mood_liveness_profile("tired")
    cheer = mood_liveness_profile("cheerful")
    emp = mood_liveness_profile("empathetic")
    assert tired["breath_speed"] < cheer["breath_speed"]
    assert tired["lid_bias"] > 0.0
    assert cheer["sparkle_warmth"] > emp["sparkle_warmth"]

    for act in ("wave", "dance", "celebrate", "bow", "think", "stretch", "look_around", "present", "sit"):
        m = compute_action_motion(act, progress=0.5, elapsed_s=1.2)
        assert isinstance(m, dict)
        assert {"bob_k", "tilt_deg", "scale_x", "scale_y", "gaze_x", "gaze_y"} <= set(m.keys())
    idle_m = compute_action_motion("", progress=0.0, elapsed_s=1.0)
    assert idle_m["bob_k"] == 0.0 and idle_m["scale_x"] == 1.0

    # Проверяем микро-привычки и проактивные жесты по настроениям
    habits_emp = {idle_micro_habit(i * 11.0, "idle", mood="empathetic") for i in range(4)}
    assert habits_emp == {"attentive", "curious_tilt", "calm"}
    habits_tired = {idle_micro_habit(i * 13.0, "idle", mood="tired") for i in range(4)}
    assert habits_tired == {"calm", "shift_left", "shift_right"}
    habits_cheer = {idle_micro_habit(i * 7.5, "idle", mood="cheerful") for i in range(4)}
    assert habits_cheer == {"attentive", "shift_right", "curious_tilt", "shift_left"}

    cue_tired = compute_proactive_beacon(0.0, idle_for_s=50.0, mood="tired", has_proactive_hint=True)
    cue_emp = compute_proactive_beacon(0.0, idle_for_s=50.0, mood="empathetic", has_proactive_hint=False)
    cue_cheer = compute_proactive_beacon(18.0, idle_for_s=50.0, mood="cheerful", has_proactive_hint=False)
    assert cue_tired["cue_action"] == "nod"
    assert cue_emp["cue_action"] == "nod"
    assert cue_cheer["cue_action"] == "wave"


def test_web3d_scene_js_mood_and_proactive_wiring():
    js = (ROOT / "noah" / "ui" / "web3d" / "scene.js").read_text(encoding="utf-8")
    assert "function getMoodProfile(mood = 'calm')" in js
    assert "const moodP = getMoodProfile(state.mood);" in js
    assert "smoothPoseVal('proactiveBlend', state.hasProactiveHint ? 1.0 : 0.0" in js
    assert "phraseBreathGate" in js
    assert "speechBrowAccent" in js
    assert "tapK" in js


def test_avatar_2d_action_motion_and_mood_render(tmp_path):
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:
        pytest.skip("PySide6 недоступен")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    from noah.ui.avatar import Avatar

    av = Avatar(size=160, fps=20, renderer="qpainter")
    try:
        av.set_mood("tired")
        av.trigger_action("celebrate", duration=2.0)
        av._step_liveness(time.time() + 0.3)
        snap = av.animation_snapshot()
        assert snap["mood"] == "tired"
        assert snap["active_action"] == "celebrate"
        assert av._action_motion["bob_k"] != 0.0 or av._action_motion["scale_y"] != 1.0

        av.set_proactive_hint("Скоро встреча", "Через 15 минут созвон", emotion="curious")
        av.repaint()
        assert av.animation_snapshot()["has_proactive_hint"] is True
        assert av._proactive_beacon is True
    finally:
        av.close()


def test_companion_life_reminder_soon_personalization_and_late_night(tmp_path):
    from datetime import datetime
    from noah.companion_life import CompanionLifeEngine

    eng = CompanionLifeEngine(tmp_path, config={"quiet_start_hour": 23, "quiet_end_hour": 8, "min_cooldown_min": 5})
    base_ts = datetime(2026, 5, 14, 14, 0, 0).timestamp()

    # Напоминание за 15 мин срабатывает один раз для своего ID
    rem = {"id": 42, "text": "Созвон с командой", "due_ts": base_ts + 15 * 60}
    ev = eng.evaluate(
        now_ts=base_ts,
        local_hour=14,
        pending_reminders=1,
        upcoming_reminder=rem,
    )
    assert ev is not None
    assert ev["kind"] == "reminder_soon"
    assert "Созвон с командой" in ev["text"]
    assert eng.status(now_ts=base_ts)["remaining_today"] == 5

    # Повторно для того же reminder id в тот же день не беспокоит
    ev2 = eng.evaluate(
        now_ts=base_ts + 400.0,
        local_hour=14,
        pending_reminders=1,
        upcoming_reminder=rem,
    )
    assert ev2 is None

    # Утро персонализируется по имени и первой задаче
    eng2 = CompanionLifeEngine(tmp_path / "m2", config={"min_cooldown_min": 5})
    morning_ts = datetime(2026, 5, 14, 9, 30, 0).timestamp()
    ev_m = eng2.evaluate(
        now_ts=morning_ts,
        local_hour=9,
        open_tasks=2,
        top_task_title="Доделать релиз",
        user_name="Алекс",
    )
    assert ev_m is not None and ev_m["kind"] == "morning_greeting"
    assert "Алекс" in ev_m["title"]
    assert "Доделать релиз" in ev_m["text"]

    # Поздний вечер (22:00) даёт бережный финал дня после вечерней сводки
    eng3 = CompanionLifeEngine(tmp_path / "m3", config={"min_cooldown_min": 5, "daily_limit": 10})
    late_ts = datetime(2026, 5, 14, 22, 15, 0).timestamp()
    ev_e = eng3.evaluate(now_ts=late_ts, local_hour=22, user_name="Алекс")
    assert ev_e is not None and ev_e["kind"] == "evening_wrap"
    ev_late = eng3.evaluate(now_ts=late_ts + 400.0, local_hour=22, user_name="Алекс")
    assert ev_late is not None and ev_late["kind"] == "late_night_care"
    assert "Алекс" in ev_late["text"]


def test_core_proactive_context_includes_reminder_task_and_user(tmp_path, monkeypatch):
    import noah
    from noah.core import NoahCore
    from noah.home_widgets import HomeWidgetsStore
    from noah.reminders import ReminderStore

    monkeypatch.setattr(noah, "DATA_DIR", tmp_path)
    hw = HomeWidgetsStore(tmp_path, profile="default")
    hw.add_task("Сдать отчёт")

    rstore = ReminderStore(tmp_path / "reminders.db")
    due = time.time() + 900.0
    rstore.add("Проверить почту", due)

    core = NoahCore.__new__(NoahCore)
    core._profile = "default"
    core._get_active_profile = lambda: "default"
    core._profile_user_name = lambda: "Ирина"
    core._reminders = rstore
    core._screenwatcher = None
    core._syswatch = None
    core._chat_busy = False

    ctx = core._collect_proactive_context()
    assert ctx["open_tasks"] == 1
    assert ctx["top_task_title"] == "Сдать отчёт"
    assert ctx["user_name"] == "Ирина"
    assert isinstance(ctx["upcoming_reminder"], dict)
    assert ctx["upcoming_reminder"]["text"] == "Проверить почту"


def test_island_pomodoro_finish_urgent_and_panel_proactive_controls(tmp_path, monkeypatch):
    from noah.remote.pwa import execute_remote_deck_action
    from noah.reminders import ReminderStore
    from noah.ui.island import IslandModel

    monkeypatch.setattr(
        "noah.home_widgets.collect_system_metrics",
        lambda *_a, **_kw: {"cpu_pct": 12.0, "ram_pct": 35.0, "disk_free_gb": 120.0},
    )

    m = IslandModel()
    m.set_fullscreen_active(True)
    m.start_pomodoro(minutes=1, label="Спринт", now=100.0)
    disp = m.compute_display(now=200.0)
    assert disp["mode"] == "alert"
    assert disp["visible"] is True
    assert "Фокус" in disp["title"]

    rstore = ReminderStore(tmp_path / "reminders.db")
    rstore.add("Подготовить демо", time.time() + 900.0)
    code, res = execute_remote_deck_action(
        "/api/companion_life",
        {"action": "pulse_now", "force": True},
        data_dir=tmp_path,
    )
    assert code == 200 and res["ok"] is True
    assert res["event"]["kind"] == "reminder_soon"

    from tests.panel_source import panel_implementation_source

    src = panel_implementation_source()
    assert "proactive_dismiss_btn" in src
    assert "proactive_budget_chip" in src
    assert "_on_proactive_dnd_clicked" in src
    assert "_on_home_proactive_dismiss_clicked" in src
    assert 'for av_w in (self.avatar, getattr(self, "_avp_preview", None)):' in src

