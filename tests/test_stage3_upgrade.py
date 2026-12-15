"""Комплексные тесты Этапа 3 (пункты 3.1–3.8 + core/panel интеграция).

Покрывает:
  3.1 — unlimited_heavy_mode, task_profile, loadguard, ipw, brain_adaptive_status / release_vram,
        автоопределение профиля задачи в core._detect_task_profile.
  3.2 — studio_book (.md / .fb2 / .docx / .pdf), discover_studio_engines, studio_gallery,
        www.gribuser.ru в ALLOWED_HOSTS.
  3.3 — appgen: appgen_generate (two-phase code review), appgen_branch, appgen_logs, appgen_autofix.
  3.4 — archmap: Python + JS/TS парсинг, _graph_from_description, SVG + оффлайновый HTML.
  3.5 — code_review: two_phase_code_review / code_review_gate, интеграция с code_action и evolution.
  3.6 — RAGFlow BM25+RRF + ingest_document, fileindex SQLite FTS5, browser_install,
        cli_hands/gui_agent/skill_forge, core._should_use_agent_pool.
  3.7 — n8n rules engine + remote /office, /api/office/{list,open,save}, /api/webhook/<id>.
  3.8 — finetune.py (SFT из диалогов + журнал/заметки, DLP-очистка, env check, dry_run)
        и brain_finetune_check / brain_finetune_run.
  UI/Bus — 7 страниц панели (13..19), Open-WebUI UX, сквозная шина ядра для всех новых типов.
"""
from __future__ import annotations

import io
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    req.exceptions.ConnectionError = _Exc
    req.exceptions.Timeout = _Exc
    req.get = lambda *a, **k: None
    req.post = lambda *a, **k: None
    req.request = lambda *a, **k: None
    sys.modules["requests"] = req

from noah.paths import set_data_dir_override  # noqa: E402


# --------------------------------------------------------------------------- 3.1

def test_31_adaptive_routing_unlimited_and_core_profile(tmp_path, monkeypatch):
    from noah import config as cfgmod, loadguard, ipw, core as coremod
    from noah.brains import Router
    from noah.actions import REGISTRY

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(json.dumps({
        "brains": {
            "route": "auto",
            "local_model": "qwen2.5:3b",
            "local_heavy_model": "qwen2.5:14b",
            "unlimited_heavy_mode": True,
            "vram_budget_gb": 5.5,
        }
    }), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_file)
    cfg = cfgmod.load()
    assert "unlimited_heavy_mode" in cfg["brains"]
    assert "task_models" in cfg["brains"] and "agent_pool_auto" in cfg["brains"]

    assert loadguard.is_unlimited_heavy_mode() is True
    ok_heavy, _reason = loadguard.can_run_heavy_task("appgen", unlimited=True)
    assert ok_heavy is True
    snap = ipw.get_tracker().summary(budget_gb=5.5)
    assert "avg_ipw" in snap and "vram" in snap

    prof_code = coremod.NoahCore._detect_task_profile("напиши python код и исправь баг")
    prof_plan = coremod.NoahCore._detect_task_profile("пошагово проанализируй и сравни архитектуру")
    assert prof_code == "code"
    assert prof_plan in ("planner", "reasoning")

    # Адаптивный роутинг под профиль при локальном конфиге
    router = Router(cfg.get("brains", {}), cfg.get("privacy", {}))
    sel = router.select_adaptive_backend(task_profile="code", query="напиши python функцию", unlimited=True)
    assert sel["profile"] == "code" and sel["unlimited"] is True

    # Действия brain_adaptive_status / brain_release_vram
    st_txt = REGISTRY["brain_adaptive_status"].func(profile="code", query="напиши python скрипт")
    assert "code" in st_txt.lower()
    rel_txt = REGISTRY["brain_release_vram"].func()
    assert "vram" in rel_txt.lower()


# --------------------------------------------------------------------------- 3.2

def test_32_studio_book_engines_and_gallery(tmp_path, monkeypatch):
    from noah.actions import studio as stmod
    from noah import supervisor as sup

    assert any(h == "www.gribuser.ru" for h, _ in sup.ALLOWED_HOSTS)
    set_data_dir_override(tmp_path)
    monkeypatch.setattr(stmod, "_books_dir", lambda: str(tmp_path / "studio" / "books"))
    monkeypatch.setattr(stmod, "_history_dir", lambda: str(tmp_path / "studio"))
    monkeypatch.setattr(stmod, "_engines_dir", lambda: str(tmp_path / "engines"))
    # Предсказуемый генератор глав без реального LLM
    monkeypatch.setattr(
        stmod,
        "_book_chat",
        lambda prompt, system="", unlimited=True: (True, f"Текст главы по теме: {prompt[:40]}"),
    )

    for fmt in ("md", "fb2", "docx", "pdf"):
        out = stmod.studio_book(
            topic="Путешествие сквозь облака",
            title=f"Книга_{fmt}",
            chapters=2,
            words_per_chapter=120,
            fmt=fmt,
            author="Тестер",
        )
        assert "✅" in out or "сохранен" in out.lower() or fmt in out.lower(), f"fmt={fmt}: {out}"

    books_dir = tmp_path / "studio" / "books"
    assert books_dir.is_dir()
    exts = {p.suffix.lower() for p in books_dir.iterdir()}
    assert ".md" in exts and ".fb2" in exts and ".docx" in exts and ".pdf" in exts

    eng = stmod.discover_studio_engines()
    assert "comfyui" in eng and "moneyprinter" in eng

    gal = stmod.studio_gallery(limit=10)
    assert "галере" in gal.lower() or "студи" in gal.lower() or "файлов" in gal.lower()


# --------------------------------------------------------------------------- 3.3

def test_33_appgen_branches_logs_autofix_and_review(tmp_path, monkeypatch):
    from noah.actions import appgen

    set_data_dir_override(tmp_path)
    apps_root = tmp_path / "apps"
    monkeypatch.setattr(appgen, "_apps_dir", lambda: str(apps_root))

    steps_seen: list[tuple[int, str]] = []
    res = appgen.appgen_generate(
        name="demo_notes",
        description="Трекер заметок и задач",
        kind="web",
        template="dashboard",
        use_llm=False,
        progress_cb=lambda pct, note: steps_seen.append((pct, note)),
    )
    assert "demo_notes" in res.lower()
    assert len(steps_seen) >= 2 and steps_seen[-1][0] == 100

    # Ветка дизайна: сохранение, список, переключение
    br_save = appgen.appgen_branch("demo_notes", action="save", branch="ocean-ui", theme="ocean")
    assert "ocean-ui" in br_save
    br_list = appgen.appgen_branch("demo_notes", action="list")
    assert "ocean-ui" in br_list
    br_chk = appgen.appgen_branch("demo_notes", action="switch", branch="ocean-ui")
    assert "ocean-ui" in br_chk

    # Логи и autofix без активного процесса
    logs = appgen.appgen_logs("demo_notes", tail=20)
    assert isinstance(logs, str)
    fix_res = appgen.appgen_autofix("demo_notes", error_log="ReferenceError: x is not defined")
    assert isinstance(fix_res, str) and len(fix_res) > 0


# --------------------------------------------------------------------------- 3.4

def test_34_archmap_multilang_description_and_offline_html(tmp_path, monkeypatch):
    from noah.actions import archmap

    set_data_dir_override(tmp_path)
    repo = tmp_path / "sample_repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "api.py").write_text("import json\nfrom src import db\n", encoding="utf-8")
    (repo / "src" / "db.py").write_text("def query():\n    return []\n", encoding="utf-8")
    (repo / "src" / "ui.tsx").write_text("import { api } from './client';\nexport const App = () => null;\n", encoding="utf-8")
    (repo / "src" / "client.ts").write_text("export const api = {};\n", encoding="utf-8")

    out_dir = tmp_path / "arch"
    monkeypatch.setattr(archmap, "_out_dir", lambda: str(out_dir))

    res_repo = archmap.archmap_generate(fmt="svg", repo_path=str(repo))
    assert "svg" in res_repo.lower() and "html" in res_repo.lower()
    html_files = list(out_dir.glob("*.html"))
    svg_files = list(out_dir.glob("*.svg"))
    assert html_files and svg_files
    html_txt = html_files[0].read_text(encoding="utf-8")
    assert "<svg" in html_txt.lower() and "src.api" in html_txt

    # Граф из текстового описания с экранированием XSS
    res_desc = archmap.archmap_generate(
        fmt="svg",
        description="Gateway -> Auth <script>alert(1)</script> -> DB\nWorker -> Redis",
    )
    assert "html" in res_desc.lower()
    latest_html = sorted(out_dir.glob("*.html"))[-1].read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in latest_html


# --------------------------------------------------------------------------- 3.5

def test_35_two_phase_code_review_and_gates(tmp_path):
    from noah.actions.code_review import two_phase_code_review, code_review_gate
    from noah import code_action
    from noah.mind.evolution import EvolutionEngine

    bad_code = (
        "import subprocess\n"
        "API_KEY = 'sk-" + "1234567890abcdef1234567890'\n"
        "def run(cmd):\n"
        "    return subprocess.run(cmd, shell=True)\n"
    )
    rep = two_phase_code_review(code=bad_code, path="bad.py", use_llm=False)
    assert rep["verdict"] in ("warn", "block")
    assert rep["issues"]

    good_code = "def add(a: int, b: int) -> int:\n    return a + b\n"
    rep_ok = two_phase_code_review(code=good_code, path="good.py", use_llm=False)
    assert rep_ok["ok"] is True and rep_ok["verdict"] == "clean"

    # Проверка code_action.validate_code_ast и gate-инструмента
    f = tmp_path / "sample.py"
    f.write_text(good_code, encoding="utf-8")
    gate_txt = code_review_gate(path=str(f), use_llm=False)
    assert "clean" in gate_txt.lower()
    assert code_action.validate_code_ast(good_code)[0] is True

    # EvolutionEngine.verify_proposal_in_sandbox блокирует опасные патчи (DLP/секреты)
    bad_patch = EvolutionEngine.verify_proposal_in_sandbox(
        patch_files={"noah/sample.py": bad_code},
        run_selftest=False,
        run_code_review=True,
    )
    assert bad_patch["ok"] is False


# --------------------------------------------------------------------------- 3.6

def test_36_ragflow_fts5_browser_install_and_agent_pool_chat(tmp_path, monkeypatch):
    from noah.mind.knowledge import KnowledgeStore, SemanticLayer
    from noah.fileindex import FileIndex
    from noah.actions import browser_use
    from noah import core as coremod

    # 3.6a: KnowledgeStore + SemanticLayer BM25 + RRF + ingest_document
    store = KnowledgeStore(tmp_path / "mind" / "knowledge.db")
    sem = SemanticLayer(store)
    doc = tmp_path / "guide.md"
    doc.write_text(
        "# Архитектура Ноя\n\n"
        "Ной использует векторный и лексический поиск BM25 с объединением RRF.\n\n"
        "## Интеграция памяти\n\n"
        "Все заметки защищены надзирателем и хранятся локально в SQLite.",
        encoding="utf-8",
    )
    ing = sem.ingest_document(str(doc), topic="архитектура")
    assert ing.get("chunks", 0) >= 1 and ing.get("status") != "empty"
    found = sem.retrieve("BM25 RRF поиск", top_k=5)
    hits_sem = found.get("notes", []) if isinstance(found, dict) else found
    assert any("BM25" in str(it.get("content", "")) for it in hits_sem)
    store.close()

    # 3.6b: FileIndex FTS5 content indexing
    work = tmp_path / "docs"
    work.mkdir()
    (work / "readme_test.txt").write_text("УникальныйМаркерПоискFTS5 для проверки индекса", encoding="utf-8")
    fidx = FileIndex(db_path=tmp_path / "files.db", cfg={"index_enabled": True})
    added = fidx.scan_folder(work)
    assert added >= 1
    hits = fidx.search_content("УникальныйМаркерПоискFTS5", limit=5)
    assert len(hits) >= 1 and "readme_test.txt" in hits[0]["name"]
    fidx.close()

    # 3.6c: browser_install (через мок subprocess.run)
    import subprocess
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    inst_res = browser_use.browser_install()
    assert len(calls) >= 1 and ("установлен" in inst_res.lower() or "ok" in inst_res.lower())

    # 3.6d: _should_use_agent_pool
    assert coremod.NoahCore._should_use_agent_pool("/agent собери отчёт")[0] is True
    assert coremod.NoahCore._should_use_agent_pool("обычный привет")[0] is False
    assert coremod.NoahCore._should_use_agent_pool("обычный привет", {"agent_mode": True})[0] is True


# --------------------------------------------------------------------------- 3.7

def test_37_n8n_rules_and_remote_office_webhook(tmp_path, monkeypatch):
    from noah.actions import n8n
    from noah import remote as rmod

    set_data_dir_override(tmp_path)
    monkeypatch.setattr(n8n, "_rules_path", lambda: tmp_path / "n8n_rules.json")

    add_msg = n8n.n8n(action="add_rule", name_or_id="check-rule", trigger="webhook:ping", action_name="brain_info")
    assert "check-rule" in add_msg
    rules_msg = n8n.n8n(action="rules")
    assert "check-rule" in rules_msg

    # Мок execute внутри trigger_local_rule чтобы проверить срабатывание правила
    monkeypatch.setattr("noah.actions.execute", lambda name, args=None, confirmed=False: f"RAN:{name}")
    trig = n8n.trigger_local_rule("ping", payload={"src": "test"})
    assert trig["ok"] is True and trig["triggered"] >= 1 and trig["results"][0]["ok"] is True

    # Проверка remote /office, /api/office/{list,open,save} и /api/webhook/<id>
    work_dir = tmp_path / "office_docs"
    work_dir.mkdir()
    monkeypatch.setattr(rmod, "list_office_files", lambda: [{"name": "notes.md", "path": str(work_dir / "notes.md")}])
    monkeypatch.setattr(rmod, "read_office_document", lambda p: {"ok": True, "path": p, "kind": "text", "text": "hello"})
    monkeypatch.setattr(rmod, "save_office_document", lambda p, **kw: {"ok": True, "path": p})

    class _FakeState:
        _token = "tok123"
        bus = types.SimpleNamespace(connected=True)
        _profile = {"device": "desktop"}

    def _call_get(path: str):
        buf = io.BytesIO()
        h = rmod._Handler.__new__(rmod._Handler)
        h.path = path
        h.headers = {"X-Noah-Token": "tok123"}
        h.state = _FakeState()
        h.wfile = buf
        h._codes = []
        h.send_response = lambda c: h._codes.append(c)
        h.send_header = lambda k, v: None
        h.end_headers = lambda: None
        h.do_GET()
        return h._codes[0], buf.getvalue().decode("utf-8")

    code, html_office = _call_get("/office")
    assert code == 200 and "office-tab" in html_office
    code, lst_json = _call_get("/api/office/list")
    assert code == 200 and "notes.md" in lst_json
    code, wh_json = _call_get("/api/webhook/ping")
    assert code == 200 and json.loads(wh_json)["ok"] is True


# --------------------------------------------------------------------------- 3.8

def test_38_finetune_sft_journal_env_and_dry_run(tmp_path):
    from noah.mind import finetune as ft
    from noah.mind.knowledge import KnowledgeStore
    from noah.actions import REGISTRY

    set_data_dir_override(tmp_path)
    mind_dir = tmp_path / "mind"
    mind_dir.mkdir(parents=True)
    kb = KnowledgeStore(mind_dir / "knowledge.db")
    kb.remember("Хозяин любит Python и чистую архитектуру", topic="предпочтения")
    kb.remember("Тестовый ключ sk-1234567890abcdef12345678 должен быть вырезан", topic="секрет")
    kb.close()

    # Добавим журнал
    jlog = tmp_path / "journal.log"
    jlog.write_text("2026-12-05 [i] ядро: тест журнала обучения\n", encoding="utf-8")

    env_info = ft.check_finetune_environment()
    assert "os" in env_info and "packages" in env_info and "ready_mode" in env_info

    prep = ft.export_sft_dataset(
        data_dir=tmp_path,
        include_journal=True,
        include_skills=False,
        vram_gb=5.5,
    )
    assert prep.get("accepted", 0) >= 1 and Path(prep["dataset_path"]).is_file()
    ds_text = Path(prep["dataset_path"]).read_text(encoding="utf-8")
    assert "Python" in ds_text
    assert "sk-1234567890abcdef" not in ds_text

    run_dry = ft.launch_finetune(script_path=prep["script_path"], dry_run=True)
    assert run_dry["ok"] is True and run_dry["dry_run"] is True

    chk_txt = REGISTRY["brain_finetune_check"].func()
    assert "unsloth" in chk_txt.lower() or "окружен" in chk_txt.lower()


# --------------------------------------------------------------------------- Core + UI bus contract

def test_stage3_core_bus_and_panel_constants(tmp_path, monkeypatch):
    from noah import config as cfgmod
    from noah.core import NoahCore, _KNOWN_TYPES, _process_bus_message

    for t in (
        "chat.regen", "chat.model_switch",
        "studio.action", "appgen.action", "archmap.action",
        "security.action", "automation.action", "search_agents.action", "mind_pro.action",
    ):
        assert t in _KNOWN_TYPES

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_file)
    set_data_dir_override(tmp_path)

    sent = []

    class _Bus:
        def send(self, msg):
            sent.append(msg)

    core = NoahCore(port=0)
    try:
        for req in (
            {"type": "studio.action", "action": "status"},
            {"type": "appgen.action", "action": "list"},
            {"type": "archmap.action", "action": "status"},
            {"type": "security.action", "action": "status"},
            {"type": "automation.action", "action": "status"},
            {"type": "search_agents.action", "action": "browser_status"},
            {"type": "mind_pro.action", "action": "status"},
            {"type": "chat.model_switch", "unlimited": True},
        ):
            _process_bus_message(core, _Bus(), req)
        types_out = {m.get("type") for m in sent}
        assert {
            "studio.result", "appgen.result", "archmap.result",
            "security.result", "automation.result", "search_agents.result",
            "mind_pro.result", "core.info",
        }.issubset(types_out)
    finally:
        core.stop()

    from tests.panel_source import panel_implementation_source

    panel_src = panel_implementation_source()
    for pconst in (
        "PAGE_STUDIO", "PAGE_APPGEN", "PAGE_ARCHMAP", "PAGE_SECURITY",
        "PAGE_AUTOMATION", "PAGE_SEARCH_AGENTS", "PAGE_MIND_PRO",
    ):
        assert pconst in panel_src
