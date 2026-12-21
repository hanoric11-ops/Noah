"""Регрессионные тесты аудита Хабов 20 (Персонаж/Студия/Appgen), 9 (Инструменты), 12 (Разум/Щит) и 6 (Система)."""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _fake_core(tmp_path: Path):
    return SimpleNamespace(
        _config={"remote": {"port": 8765}},
        _mind=None,
        _remote_server=None,
        _profile="default",
        _get_fileindex=lambda: SimpleNamespace(search_content=lambda q, limit=15: []),
        reload_runtime_config=lambda: None,
    )


def test_studio_empty_prompt_skips_network_and_status_reports_installed_dirs(tmp_path, monkeypatch):
    from noah.actions import studio as studio_mod
    from noah.paths import set_data_dir_override

    set_data_dir_override(tmp_path)
    calls: list[str] = []

    def _boom_is_up(*_a, **_kw):
        calls.append("is_up")
        return False

    def _boom_mp_up(*_a, **_kw):
        calls.append("mp_up")
        return False

    monkeypatch.setattr(studio_mod, "_is_up", _boom_is_up)
    monkeypatch.setattr(studio_mod, "_mp_up", _boom_mp_up)

    assert "пустой промпт" in studio_mod.studio_generate_image("   ").lower()
    assert "пустой промпт" in studio_mod.studio_video("").lower()
    assert "пустой промпт" in studio_mod.studio_movie(None).lower()  # type: ignore[arg-type]
    assert calls == []

    comfy_dir = tmp_path / "ComfyUI"
    mp_dir = tmp_path / "MoneyPrinterTurbo"
    comfy_dir.mkdir()
    mp_dir.mkdir()
    monkeypatch.setattr(studio_mod, "_api", lambda *_a, **_kw: (False, {"error": "refused"}))
    monkeypatch.setattr(
        studio_mod,
        "_find_installed_engine_dir",
        lambda kind: str(comfy_dir) if kind == "comfyui" else str(mp_dir),
    )
    st = studio_mod.studio_status()
    assert str(comfy_dir) in st and "▶ ComfyUI" in st
    assert str(mp_dir) in st and "▶ MoneyPrinter" in st


def test_appgen_theme_frozen_web_start_immediate_crash_and_empty_slug_guard(tmp_path, monkeypatch):
    from noah.actions import appgen as ag
    from noah.core import _process_bus_message
    from noah.paths import set_data_dir_override

    set_data_dir_override(tmp_path)
    monkeypatch.setattr(ag, "_apps_dir", lambda: str(tmp_path / "apps"))

    bus = SimpleNamespace(sent=[], send=lambda m: bus.sent.append(m))
    core = _fake_core(tmp_path)

    # 1) Empty slug on existing-app actions fails cleanly without normalizing to "app"
    for act in ("start", "stop", "logs", "autofix", "branch", "style", "files"):
        bus.sent.clear()
        _process_bus_message(core, bus, {"type": "appgen.action", "action": act, "slug": ""})
        res = bus.sent[-1]
        assert res["ok"] is False, f"{act} should reject empty slug"
        assert "приложение" in res["message"].lower()

    # 2) theme passed to appgen.action generate applies palette immediately
    bus.sent.clear()
    _process_bus_message(
        core,
        bus,
        {
            "type": "appgen.action",
            "action": "generate",
            "name": "Emerald App",
            "description": "Note organizer",
            "kind": "web",
            "template": "default",
            "theme": "emerald",
        },
    )
    gen_res = bus.sent[-1]
    assert gen_res["ok"] is True
    css = (Path(gen_res["app_dir"]) / "style.css").read_text(encoding="utf-8")
    assert ag._THEMES["emerald"]["acc"] in css

    # 3) Frozen build web app start uses _EmbeddedHttpRunner instead of spawning Noah.exe
    app_slug = gen_res["slug"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(ag.shutil, "which", lambda _cmd: None)
    st_web = ag.appgen_start(app_slug, port=ag._pick_free_port(18420))
    try:
        assert st_web["ok"] is True and st_web["url"].startswith("http://127.0.0.1:")
        with urllib.request.urlopen(st_web["url"] + "/index.html", timeout=2.0) as resp:
            assert resp.status == 200
            assert "Emerald App" in resp.read().decode("utf-8")
        assert "127.0.0.1" in ag.appgen_logs(app_slug)
    finally:
        ag.appgen_stop(app_slug)

    # 4) Frozen build python app without system python reports honest error
    ag.appgen_generate(name="cli_tool", description="cli", kind="python", use_llm=False)
    py_slug = ag._slug("cli_tool")
    st_py = ag.appgen_start(py_slug)
    assert st_py["ok"] is False and "python" in st_py["message"].lower()

    # 5) Non-frozen child process that crashes immediately returns ok=False
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    (Path(ag._path(py_slug)) / "main.py").write_text("import sys; print('boom'); sys.exit(2)\n", encoding="utf-8")
    st_crash = ag.appgen_start(py_slug)
    assert st_crash["ok"] is False and "boom" in st_crash["message"] and "2" in st_crash["message"]


def test_automation_search_agents_archmap_and_mind_pro_core_fixes(tmp_path, monkeypatch):
    from noah.core import _process_bus_message
    from noah.paths import set_data_dir_override
    from noah.actions import n8n as n8n_mod, archmap as arch_mod
    from noah.workflow_builder import WorkflowEngine

    set_data_dir_override(tmp_path)
    monkeypatch.setattr("noah.DATA_DIR", tmp_path, raising=False)
    monkeypatch.setattr(n8n_mod, "format_n8n_status", lambda: "Сервер n8n: ok\nЛокальный движок правил: 0")

    eng = WorkflowEngine(tmp_path)
    eng.create_from_template("dev_quick_audit", custom_name="Мой аудит")
    eng.kanban_add("Идея 1", column="idea")

    bus = SimpleNamespace(sent=[], send=lambda m: bus.sent.append(m))
    core = _fake_core(tmp_path)

    # 1) automation.action status returns workflows + kanban for auto-populating UI
    _process_bus_message(core, bus, {"type": "automation.action", "action": "status"})
    auto_res = bus.sent[-1]
    assert auto_res["active_workflow"]["name"] == "Мой аудит"
    assert auto_res["kanban"]["total"] == 1

    # 2) automation.action office_url reports a closed port deterministically.
    # Self-hosted Windows runners may already have a service bound to 8765, so
    # isolate this probe instead of depending on the runner's loopback state.
    import socket

    bus.sent.clear()

    def _connection_refused(*_args, **_kwargs):
        raise ConnectionRefusedError("closed-port test fixture")

    with monkeypatch.context() as mp:
        mp.setattr(socket, "create_connection", _connection_refused)
        _process_bus_message(core, bus, {"type": "automation.action", "action": "office_url"})
    off_res = bus.sent[-1]
    assert off_res["office_ready"] is False
    assert "не запущен" in off_res["message"].lower()

    # 3) search_agents.action fixes: empty fts_search, ingest_doc errors, file path for code_inspect
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "search_agents.action", "action": "fts_search", "query": ""})
    assert bus.sent[-1]["ok"] is False

    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "search_agents.action", "action": "ingest_doc", "path": str(tmp_path / "missing.md")})
    assert bus.sent[-1]["ok"] is False and "не найден" in bus.sent[-1]["message"].lower()

    proj = tmp_path / "proj"
    proj.mkdir()
    sample_py = proj / "mod.py"
    sample_py.write_text("x = 1\n", encoding="utf-8")
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "search_agents.action", "action": "code_inspect", "path": str(sample_py)})
    assert '"ok": true' in bus.sent[-1]["message"]

    # 4) archmap.action error sets ok=False
    monkeypatch.setattr(arch_mod, "archmap_generate", lambda **_kw: "Карта архитектуры: ошибка построения — bad")
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "archmap.action", "action": "generate", "repo_path": str(proj)})
    assert bus.sent[-1]["ok"] is False

    # 5) mind_pro.action code_review & finetune_launch report ok=False on missing files
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "mind_pro.action", "action": "code_review", "path": str(tmp_path / "nope.py")})
    assert bus.sent[-1]["ok"] is False

    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "mind_pro.action", "action": "finetune_launch", "script_path": str(tmp_path / "nope_train.py"), "dry_run": True})
    assert bus.sent[-1]["ok"] is False


def test_panel_contracts_for_studio_appgen_avatar_tools_mind_pro_and_log():
    from tests.panel_source import panel_implementation_source
    ptxt = panel_implementation_source()
    assert 'if p and p.startswith(("http://", "https://")):' in ptxt
    assert 'if action in ("start", "stop", "logs", "autofix", "style", "branch", "files", "revision_diff", "preview") and not slug:' in ptxt
    assert 'if msg.get("action") == "stop" and hasattr(self, "appgen_open_url_btn"):' in ptxt
    assert 'if act in ("rag_query", "rag_add_folder", "rag_remove"):' in ptxt
    assert "self._active_wf_name" in ptxt
    assert "elif idx == self.PAGE_LOG:" in ptxt
    assert 'any(tok in Path(self.mp_review_path.text().strip()).name.lower()' in ptxt
    assert 'advice = str(msg.get("message") or msg.get("error") or "")' in ptxt

    # Ensure _avatar_install_done_ui binds profile avatar before cfgmod.save
    idx_fn = ptxt.index("def _avatar_install_done_ui(")
    chunk = ptxt[idx_fn:idx_fn + 1600]
    assert chunk.index("alib.bind_profile_avatar(fresh_cfg") < chunk.index("cfgmod.save(fresh_cfg)")
