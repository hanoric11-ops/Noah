"""Тесты Блока 4: Workflow Builder, Folder RAG, Code Agent и шина automation/search_agents."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.actions import REGISTRY
from noah.code_agent import build_unified_diff, inspect_workspace, plan_coding_task, run_workspace_checks
from noah.core import NoahCore, _process_bus_message
from noah.folder_rag import FolderRAGStore
from noah.workflow_builder import WorkflowEngine


def test_workflow_builder_templates_steps_triggers_and_n8n(tmp_path):
    calls: list[tuple[str, dict]] = []

    def _exec(action_name: str, args: dict, safe_only: bool):
        calls.append((action_name, args))
        if action_name == "cleanup_status":
            return True, "Диск C: свободно 42.5 ГБ"
        return True, f"executed:{action_name}"

    eng = WorkflowEngine(tmp_path, executor=_exec)
    wf = eng.create_from_template("system_health_watch", custom_name="Диск Монитор")
    assert wf is not None
    assert wf["name"] == "Диск Монитор"
    assert len(wf["steps"]) == 2

    # Добавление условного шага с {{prev.output}}
    wf2 = eng.add_step(
        wf["id"],
        title="Печать итога",
        kind="notify",
        args={"title": "Готово", "message": "Ответ: {{prev.output}}"},
        condition_contains="42.5",
    )
    assert wf2 is not None and len(wf2["steps"]) == 3

    res = eng.run_workflow(wf["id"], safe_only=True)
    assert res["ok"] is True
    assert res["steps_done"] == 3
    assert "42.5" in res["step_results"][2]["output"]

    # Экспорт в n8n JSON
    n8n_doc = eng.export_n8n_json(wf["id"])
    assert n8n_doc is not None
    assert len(n8n_doc["nodes"]) == 4  # trigger + 3 steps
    assert n8n_doc["connections"]

    # Проверка срабатывания триггера по системной метрике и file_changed
    watch_file = tmp_path / "watched.txt"
    watch_file.write_text("v1", encoding="utf-8")
    f_wf = eng.save_workflow({
        "name": "File Watcher",
        "trigger_type": "file_changed",
        "trigger_config": {"path": str(watch_file)},
        "steps": [{"title": "Ок", "kind": "notify", "args": {"message": "changed"}}],
    })
    # Первый опрос регистрирует базовый mtime
    assert eng.poll_triggers(now_ts=time.time() + 4000) == []
    # Меняем mtime вперёд — должен сработать
    st_mtime = watch_file.stat().st_mtime + 10.0
    watch_file.write_text("v2", encoding="utf-8")
    os.utime(watch_file, (st_mtime, st_mtime))
    triggered = eng.poll_triggers(now_ts=time.time() + 4010)
    assert any(r["wf_id"] == f_wf["id"] and r["ok"] for r in triggered)


def test_folder_rag_incremental_index_and_citations(tmp_path):
    docs_dir = tmp_path / "workspace"
    (docs_dir / "src").mkdir(parents=True)
    (docs_dir / ".git").mkdir()
    (docs_dir / ".git" / "ignored.py").write_text("secret_git_token_never_index", encoding="utf-8")

    py_file = docs_dir / "src" / "engine.py"
    py_file.write_text(
        "\n".join([
            "def compute_orbital_trajectory(mass, velocity):",
            "    # Точный расчёт орбиты",
            "    return mass * velocity * 0.5",
        ]),
        encoding="utf-8",
    )
    md_file = docs_dir / "README.md"
    md_file.write_text("# Архитектура\n\nСистема хранит орбитальные расчёты в src/engine.py.\n", encoding="utf-8")

    store = FolderRAGStore(tmp_path / "rag.db")
    try:
        res1 = store.index_folder(docs_dir)
        assert res1["ok"] is True
        assert res1["indexed_files"] == 2
        assert res1["chunks_added"] >= 2

        # Повторный скан без изменений пропускает файлы
        res2 = store.index_folder(docs_dir)
        assert res2["indexed_files"] == 0
        assert res2["skipped_unchanged"] == 2

        # Поиск с цитированием
        q = store.query("compute_orbital_trajectory расчёт орбиты")
        assert q["hits"]
        top = q["hits"][0]
        assert top["file_name"] == "engine.py"
        assert top["line_start"] == 1
        assert "engine.py:" in top["citation"]

        # Исключённый .git не попал
        q_sec = store.query("secret_git_token_never_index")
        assert q_sec["hits"] == []

        # Удаление файла с диска чистит индекс при sync
        md_file.unlink()
        res3 = store.index_folder(docs_dir)
        assert res3["removed_files"] == 1
    finally:
        store.close()


def test_code_agent_inspect_plan_diff_and_checks(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "test_app.py").write_text("def test_ok():\n    assert 1 == 1\n", encoding="utf-8")

    info = inspect_workspace(tmp_path)
    assert info["ok"] is True
    assert "python" in info["stacks"]
    assert info["has_tests"] is True

    plan = plan_coding_task(tmp_path, "Добавить логирование")
    assert plan["ok"] is True
    assert len(plan["steps"]) == 4

    diff = build_unified_diff("x = 1\n", "x = 2\n", file_label="app.py")
    assert "-x = 1" in diff and "+x = 2" in diff

    chk = run_workspace_checks(tmp_path, checks=("python_version",))
    assert chk["ok"] is True and chk["results"][0]["check"] == "python_version"


def test_block4_actions_and_bus(tmp_path, monkeypatch):
    import noah.actions.automation_pro as ap_mod

    for nm in ("workflow_builder", "folder_rag", "code_agent"):
        assert nm in REGISTRY

    monkeypatch.setattr(ap_mod, "DATA_DIR", tmp_path)
    tpls = json.loads(REGISTRY["workflow_builder"].func(action="templates"))
    assert len(tpls) >= 3

    sample_dir = tmp_path / "notes"
    sample_dir.mkdir()
    (sample_dir / "guide.md").write_text("# Гид\nУникальныйКлюч42 для RAG теста.\n", encoding="utf-8")
    idx_out = json.loads(REGISTRY["folder_rag"].func(action="add_folder", folder_path=str(sample_dir)))
    assert idx_out["ok"] is True

    q_out = json.loads(REGISTRY["folder_rag"].func(action="query", query="УникальныйКлюч42"))
    assert q_out["hits"]

    ca_out = json.loads(REGISTRY["code_agent"].func(action="inspect", root_path=str(sample_dir)))
    assert ca_out["ok"] is True

    # Проверка шины automation.action + search_agents.action
    class _FakeBus:
        def __init__(self):
            self.sent: list[dict] = []

        def send(self, payload: dict):
            self.sent.append(payload)

    core = NoahCore.__new__(NoahCore)
    core._config = {}
    bus = _FakeBus()

    import noah as noah_mod
    monkeypatch.setattr(noah_mod, "DATA_DIR", tmp_path)

    _process_bus_message(
        core, bus, {"type": "automation.action", "action": "wf_create_template", "template_id": "dev_quick_audit"}
    )
    assert bus.sent[-1]["type"] == "automation.result"
    assert bus.sent[-1]["active_workflow"]["name"]

    _process_bus_message(
        core, bus, {"type": "search_agents.action", "action": "rag_add_folder", "path": str(sample_dir)}
    )
    assert bus.sent[-1]["type"] == "search_agents.result"
    assert "indexed_files" in bus.sent[-1]["message"]
