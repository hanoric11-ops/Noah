"""Тесты Блока 3: Window Perching, Companion Life, Граф знаний и действия."""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.actions import REGISTRY
from noah.companion_life import CompanionLifeConfig, CompanionLifeEngine, is_quiet_hour
from noah.knowledge_graph_view import (
    collect_graph_snapshot,
    compute_force_layout,
    sync_personal_to_graph,
)
from noah.mind.memory import KnowledgeStore
from noah.personal import PersonalStore
from noah.ui.window_perch import (
    DesktopWindow,
    ScreenBounds,
    _is_ignored_window,
    is_fullscreen_app_active,
    select_perch_spot,
)


def test_window_perch_spot_and_fullscreen():
    screen = ScreenBounds(0, 0, 1920, 1040)
    fg = DesktopWindow(
        hwnd=101,
        title="Visual Studio Code",
        left=300,
        top=260,
        right=1500,
        bottom=960,
        is_foreground=True,
    )
    bg = DesktopWindow(
        hwnd=102,
        title="Chrome",
        left=100,
        top=180,
        right=1100,
        bottom=900,
        is_foreground=False,
    )
    assert not is_fullscreen_app_active([fg, bg], screen)
    spot = select_perch_spot([bg, fg], screen, avatar_w=160, avatar_h=160, cur_pos=(1700, 860))
    assert spot is not None
    tx, ty, wtitle = spot
    assert wtitle == "Visual Studio Code"
    # Сидит на верхней кромке активного окна, не наезжая на кнопки закрытия справа
    assert ty == 260 - int(round(160 * 0.78))
    assert 300 + 28 <= tx <= 1500 - 160 - 165

    # Полноэкранное окно блокирует perching и детектируется корректно
    game = DesktopWindow(
        hwnd=201,
        title="Cyberpunk 2077",
        left=0,
        top=0,
        right=1920,
        bottom=1040,
        is_foreground=True,
    )
    assert is_fullscreen_app_active([game], screen)
    assert select_perch_spot([game], screen, 160, 160) is None

    # Системные и собственные окна отсеиваются
    assert _is_ignored_window("", "Progman")
    assert _is_ignored_window("Островок Ноя", "")
    assert _is_ignored_window("Панель управления Ной", "", exclude_titles=("Ной",))


def test_companion_life_budget_quiet_hours_and_dnd():
    assert is_quiet_hour(23, 23, 8)
    assert is_quiet_hour(2, 23, 8)
    assert not is_quiet_hour(8, 23, 8)
    assert not is_quiet_hour(15, 23, 8)

    with tempfile.TemporaryDirectory() as td:
        cfg = CompanionLifeConfig(
            enabled=True,
            quiet_start_hour=23,
            quiet_end_hour=8,
            min_cooldown_min=30,
            break_interval_min=60,
            daily_limit=3,
        )
        eng = CompanionLifeEngine(td, profile="tester", config=cfg)

        t_morning = datetime(2026, 12, 8, 9, 15, 0).timestamp()
        # Тихий час ночью не пропускает фоновое событие
        assert eng.evaluate(now_ts=t_morning, local_hour=1, force=False) is None
        # В игре / полноэкранном фильме тоже молчит
        assert eng.evaluate(now_ts=t_morning, local_hour=9, fullscreen_active=True, force=False) is None
        assert eng.evaluate(now_ts=t_morning, local_hour=9, game_active=True, force=False) is None

        # Утреннее приветствие проходит 1 раз
        ev1 = eng.evaluate(now_ts=t_morning, local_hour=9, pending_reminders=2, force=False)
        assert ev1 is not None
        assert ev1["kind"] == "morning_greeting"
        assert "2" in ev1["text"]

        # Кулдаун блокирует слишком частые события
        assert eng.evaluate(now_ts=t_morning + 10 * 60, local_hour=9, force=False) is None

        # Через 70 минут при высокой RAM срабатывает уведомление о памяти
        ev2 = eng.evaluate(
            now_ts=t_morning + 70 * 60,
            local_hour=10,
            metrics={"ram_pct": 94.0, "disk_free_gb": 50.0, "cpu_pct": 25.0},
            force=False,
        )
        assert ev2 is not None
        assert ev2["kind"] == "ram_high"

        # DND на 60 минут блокирует нефорсированные события
        eng.set_dnd(60, now_ts=t_morning + 75 * 60)
        assert eng.evaluate(now_ts=t_morning + 120 * 60, local_hour=11, force=False) is None
        eng.set_dnd(0, now_ts=t_morning + 121 * 60)

        # Третье событие — напоминание о перерыве (прошло 130 > 60 мин), затем дневной лимит 3 исчерпан
        ev3 = eng.evaluate(now_ts=t_morning + 130 * 60, local_hour=20, force=False)
        assert ev3 is not None
        assert ev3["kind"] == "break_reminder"
        assert eng.evaluate(now_ts=t_morning + 190 * 60, local_hour=21, force=False) is None

        st = eng.status(now_ts=t_morning + 190 * 60)
        assert st["count_today"] == 3
        assert len(st["history"]) == 3

        # Отдельно проверим вечернюю сводку при большом интервале перерыва
        eng2 = CompanionLifeEngine(
            td,
            profile="evening_tester",
            config=CompanionLifeConfig(break_interval_min=480, daily_limit=4),
        )
        t_eve = datetime(2026, 12, 8, 20, 10, 0).timestamp()
        eng2.reset_today(now_ts=t_eve - 600)
        ev_eve = eng2.evaluate(now_ts=t_eve, local_hour=20, pending_reminders=1, force=False)
        assert ev_eve is not None and ev_eve["kind"] == "evening_wrap"


def test_knowledge_graph_sync_and_force_layout():
    with tempfile.TemporaryDirectory() as td:
        tp = Path(td)
        ks = KnowledgeStore(tp / "knowledge.db")
        ps = PersonalStore(tp / "personal.db")
        try:
            ks.remember("Меня зовут Кирилл. Проект Ной использует Python.", source="тест")
            ps.prefs_add("музыка", "Кино")
            ps.projects_add("NoahApp", str(tp / "NoahApp"))
            ps.contacts_add("Иван", phone="+79001112233")

            sync_res = sync_personal_to_graph(ks, personal=ps)
            assert sync_res["added_edges"] >= 4

            # Повторный sync не должен дублировать существующие рёбра
            sync_res2 = sync_personal_to_graph(ks, personal=ps)
            assert sync_res2["added_edges"] == 0

            snap = collect_graph_snapshot(ks, personal=ps, max_nodes=30)
            assert snap["stats"]["total_nodes"] >= 5
            assert snap["stats"]["shown_edges"] >= 4
            for nd in snap["nodes"]:
                assert 0.0 <= nd["x"] <= 1.0
                assert 0.0 <= nd["y"] <= 1.0

            # Детерминизм укладки с одинаковым seed
            laid_a = compute_force_layout(snap["nodes"], snap["edges"], seed=42)
            laid_b = compute_force_layout(snap["nodes"], snap["edges"], seed=42)
            assert [(n["x"], n["y"]) for n in laid_a] == [(n["x"], n["y"]) for n in laid_b]

            # Поиск вокруг узла
            sub = collect_graph_snapshot(ks, query="NoahApp")
            names = {n["name"] for n in sub["nodes"]}
            assert "NoahApp" in names
            assert "Пользователь" in names
        finally:
            ks.close()
            ps.close()


def test_block3_actions_registered_and_work(tmp_path, monkeypatch):
    import noah.actions.companion as comp_mod

    assert "companion_life_status" in REGISTRY
    assert "knowledge_graph" in REGISTRY

    monkeypatch.setattr(comp_mod, "DATA_DIR", tmp_path)
    (tmp_path / "mind").mkdir(parents=True, exist_ok=True)

    st_raw = REGISTRY["companion_life_status"].func(action="status")
    st = json.loads(st_raw)
    assert "daily_limit" in st

    ev_txt = REGISTRY["companion_life_status"].func(action="evaluate")
    assert ":" in ev_txt

    link_res = REGISTRY["knowledge_graph"].func(
        action="link", src="Ной", dst="Python", relation="написан_на"
    )
    assert "Ной" in link_res

    q_res = REGISTRY["knowledge_graph"].func(action="query", query="Ной")
    q_obj = json.loads(q_res)
    assert q_obj["name"] == "Ной"


def test_block3_bus_roundtrip(tmp_path):
    from types import SimpleNamespace
    from noah.core import NoahCore, _process_bus_message

    class _FakeBus:
        def __init__(self):
            self.sent: list[dict] = []

        def send(self, payload: dict):
            self.sent.append(payload)

    ks = KnowledgeStore(tmp_path / "knowledge.db")
    ks.remember("Проект Ной написан на Python.", source="тест")
    ps = PersonalStore(tmp_path / "personal.db")
    ps.projects_add("Noah", str(tmp_path / "Noah"))

    core = NoahCore.__new__(NoahCore)
    core._config = {"companion_life": {"enabled": True}}
    core._reminders = None
    core._personal = ps
    core._mind = SimpleNamespace(knowledge=ks, semantic=None)
    core._active_profile = lambda: "default"

    bus = _FakeBus()
    try:
        _process_bus_message(core, bus, {"type": "companion_life.action", "action": "status"})
        _process_bus_message(
            core, bus, {"type": "companion_life.action", "action": "evaluate", "force": True}
        )
        _process_bus_message(core, bus, {"type": "mind.action", "action": "graph_sync"})
        _process_bus_message(core, bus, {"type": "mind.action", "action": "graph_snapshot"})
        types_sent = [m.get("type") for m in bus.sent]
        assert "companion_life.result" in types_sent
        assert "mind.result" in types_sent
        mind_msgs = [m for m in bus.sent if m.get("type") == "mind.result"]
        assert any(m.get("action") == "graph_snapshot" and m.get("ok") for m in mind_msgs)
    finally:
        ks.close()
        ps.close()
