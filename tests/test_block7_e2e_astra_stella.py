"""Финальный сквозной E2E-тест Блока 7: интеграция Блоков 1–6 (Astra/Stella Clean-Room)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_e2e_blocks_1_through_6_pipeline(tmp_path):
    from noah.code_agent import inspect_workspace
    from noah.companion_life import CompanionLifeEngine
    from noah.dictation import clean_dictation_text
    from noah.folder_rag import FolderRAGStore
    from noah.game_coach import GameCoachEngine
    from noah.home_widgets import HomeWidgetsStore
    from noah.knowledge_graph_view import compute_force_layout
    from noah.native_core import native_status
    from noah.quick_palette import search_palette_commands
    from noah.remote.pwa import build_remote_deck_snapshot, execute_remote_deck_action
    from noah.screen_translator import translate_text
    from noah.workflow_builder import WorkflowEngine

    # Блок 1: создаём задачу в Командном центре
    hw = HomeWidgetsStore(tmp_path)
    t_res = hw.add_task("Синхронизировать отчёт Блока 7")
    assert t_res["ok"] is True

    # Блок 2: диктовка + перевод
    spoken = clean_dictation_text("привет запятая запусти сценарий точка")
    assert "Привет," in spoken and spoken.endswith(".")

    class _MockTranslatorRouter:
        def chat(self, _msgs, tools=None, task_profile="simple"):
            return ("Сборка прошла успешно", None, "mock-llm")

    tr = translate_text("Build succeeded", target_lang="ru", router=_MockTranslatorRouter())
    assert tr["ok"] is True
    assert "Сборка" in tr["translated_text"]

    # Блок 3: Companion Life + Граф знаний
    life = CompanionLifeEngine(tmp_path)
    life.reset_today(now_ts=1000.0)
    ev = life.evaluate(metrics={"cpu_pct": 12.0, "ram_pct": 40.0}, now_ts=1100.0, force=True)
    assert ev is None or isinstance(ev, dict)

    g_nodes = [
        {"name": "Пользователь", "kind": "root"},
        {"name": "Алексей", "kind": "person"},
        {"name": "Ной", "kind": "project"},
    ]
    g_edges = [
        {"source": "Пользователь", "target": "Алексей", "relation": "коллега"},
        {"source": "Пользователь", "target": "Ной", "relation": "проект"},
    ]
    pos = compute_force_layout(g_nodes, g_edges)
    assert len(pos) == 3 and all(0.05 <= nd["x"] <= 0.95 for nd in pos)

    # Блок 4: Workflow Builder + Folder RAG + Code Agent
    wf_eng = WorkflowEngine(tmp_path)
    wf = wf_eng.save_workflow({
        "name": "Дневная проверка",
        "trigger": "manual",
        "steps": [{"title": "Уведомить", "kind": "notify", "args": {"message": "Готово"}}],
    })
    assert wf_eng.run_workflow(wf["id"])["ok"] is True

    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "plan.md").write_text("Архитектура Ноя включает граф знаний и локальный RAG.", encoding="utf-8")
    rag = FolderRAGStore(tmp_path / "rag.db")
    idx_res = rag.index_folder(docs_dir)
    assert idx_res["indexed_files"] >= 1
    q_res = rag.query("локальный RAG", top_k=3)
    assert q_res["hits"] and "plan.md" in q_res["hits"][0]["file_path"]

    insp = inspect_workspace(docs_dir)
    assert insp["ok"] is True

    nst = native_status()
    assert "io_loaded" in nst and "index_loaded" in nst and "game_loaded" in nst

    # Блок 5: Игровой коуч + Быстрая палитра команд
    coach = GameCoachEngine(tmp_path)
    c_out = coach.coach_from_screen(game_hint="Elden Ring", ocr_text="Vigor 20", router=None)
    assert c_out["ok"] is True and "Elden Ring" in c_out["advice"]

    pal = search_palette_commands("= 128 * 2")
    assert pal[0]["title"] == "= 256"

    # Блок 6: удалённый Mobile Deck видит всё состояние Блоков 1–5
    snap = build_remote_deck_snapshot(tmp_path)
    assert snap["ok"] is True
    assert len(snap["home"]["tasks"]) == 1
    assert len(snap["workflows"]) == 1
    code, run_out = execute_remote_deck_action("/api/workflows/run", {"id": wf["id"]}, data_dir=tmp_path)
    assert code == 200 and run_out["ok"] is True


def test_release_surface_counts_and_panel_crlf():
    import noah.actions as actions_pkg
    from noah.skills import SkillRegistry

    assert len(actions_pkg.REGISTRY) >= 158
    sr = SkillRegistry()
    assert len(sr.list_skills()) >= 415

    for sid in (
        "music-services",
        "voice-dictation",
        "screen-translator",
        "companion-life",
        "knowledge-graph",
        "window-perching",
        "workflow-builder",
        "folder-rag",
        "code-agent-cli",
        "game-coach",
        "quick-palette",
        "mobile-pwa-deck",
        "native-core",
    ):
        sk = sr.get_skill(sid)
        assert sk is not None, f"missing skill {sid}"
        assert sk.get("title"), f"missing title on {sid}"

    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0

    raw_qc = actions_pkg.REGISTRY["quick_command"].func(query="= 10 + 15")
    assert json.loads(raw_qc)[0]["title"] == "= 25"
