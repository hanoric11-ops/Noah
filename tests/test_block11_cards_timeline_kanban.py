"""Тесты Блока 11: Таймлайн мыслей, Smart-карточки чата, Канбан-доска и Clean-Room аудит."""
from __future__ import annotations

import json
from pathlib import Path


def test_thought_timeline_collapse_and_xss_escape():
    from noah.chat_cards import build_thought_timeline, render_thought_timeline_html

    trace = {
        "tools": [
            {"name": "music_now_playing", "ok": True, "error": ""},
            {"name": "<script>alert(1)</script>", "ok": False, "error": "<img src=x onerror=1>"},
        ],
        "elapsed_ms": 420.5,
        "provider": "local",
        "model": "qwen2.5",
        "profile": "chat",
    }
    tl = build_thought_timeline(trace, "tr-1")
    assert tl is not None
    assert tl["steps_count"] == 2
    assert tl["ok_count"] == 1

    collapsed = render_thought_timeline_html(tl, expanded=False)
    assert "noah://trace/tr-1" in collapsed
    assert "<details" not in collapsed
    assert "▸ Ход мыслей" in collapsed
    assert "music_now_playing" not in collapsed

    expanded = render_thought_timeline_html(tl, expanded=True)
    assert "▾ Скрыть ход мыслей" in expanded
    assert "music_now_playing" in expanded
    assert "<script>" not in expanded
    assert "&lt;script&gt;" in expanded
    assert "<img " not in expanded


def test_smart_cards_extraction_and_safety():
    from noah.chat_cards import extract_smart_cards, render_smart_cards_html

    cards = extract_smart_cards(
        "Собран отчёт в docs/skills/chat-cards-kanban/SKILL.md и попытка ../secret.txt игнорируется.",
        trace={"tools": [{"name": "workflow_kanban", "ok": True}, {"name": "daily_digest", "ok": True}]},
        max_cards=4,
    )
    urls = [c["url"] for c in cards]
    assert "noah://nav/automation" in urls
    assert "noah://nav/memory" in urls
    assert any(u.startswith("noah://open/") and "SKILL.md" in u for u in urls)
    assert not any("secret.txt" in u for u in urls)

    html_out = render_smart_cards_html(cards)
    assert "noah://nav/automation" in html_out
    assert "SKILL.md" in html_out


def test_workflow_kanban_persistence_and_registry(tmp_path, monkeypatch):
    from noah.actions import REGISTRY
    import noah.actions.automation_pro as ap
    from noah.workflow_builder import WorkflowEngine

    eng = WorkflowEngine(tmp_path)
    wf = eng.create_from_template("dev_quick_audit", custom_name="Аудит")
    assert wf is not None

    r1 = eng.kanban_add("Настроить бэкап", column="idea", note="раз в неделю")
    assert r1["ok"] is True
    assert r1["counts"]["idea"] == 1
    cid = r1["card"]["id"]

    r2 = eng.kanban_move(cid, "doing")
    assert r2["ok"] is True
    assert r2["counts"]["idea"] == 0
    assert r2["counts"]["doing"] == 1

    bad = eng.kanban_move(cid, "invalid_col")
    assert bad["ok"] is False

    # Re-load from disk and ensure both workflows & kanban survived intact
    eng2 = WorkflowEngine(tmp_path)
    assert len(eng2.list_workflows()) == 1
    b2 = eng2.kanban_board()
    assert b2["counts"]["doing"] == 1

    assert eng2.kanban_delete(cid)["total"] == 0

    assert "workflow_kanban" in REGISTRY
    monkeypatch.setattr(ap, "DATA_DIR", tmp_path)
    added = json.loads(REGISTRY["workflow_kanban"].func(action="add", title="Проверить диски", column="plan"))
    assert added["counts"]["plan"] == 1


def test_core_bus_kanban_and_trace_return(tmp_path, monkeypatch):
    from noah.core import NoahCore, _process_bus_message
    import noah.core as core_mod

    monkeypatch.setattr(core_mod, "DATA_DIR", tmp_path, raising=False)
    # _process_bus_message imports DATA_DIR from noah inside automation.action
    import noah as noah_pkg
    monkeypatch.setattr(noah_pkg, "DATA_DIR", tmp_path)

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

    _process_bus_message(core, _FakeBus(), {"type": "automation.action", "action": "wf_kanban_add", "title": "Тест доски", "column": "idea"})
    assert sent and sent[-1]["type"] == "automation.result"
    assert sent[-1]["kanban"]["counts"]["idea"] == 1
    cid = sent[-1]["kanban"]["cards"][0]["id"]

    _process_bus_message(core, _FakeBus(), {"type": "automation.action", "action": "wf_kanban_move", "card_id": cid, "column": "done"})
    assert sent[-1]["kanban"]["counts"]["done"] == 1

    # Проверяем avatar_beat -> audio.beat
    _process_bus_message(core, _FakeBus(), {"type": "home.action", "action": "avatar_beat", "level": 0.65})
    assert any(m.get("type") == "audio.beat" and abs(float(m.get("level", 0.0)) - 0.65) < 1e-6 for m in sent)


def test_do_chat_emits_trace_payload():
    import threading
    from noah.core import NoahCore

    core = object.__new__(NoahCore)
    core._stopped = False
    core._config = {"brains": {}, "security": {}}
    core._profile = "default"
    core._mind = None
    core._reminders = None
    core._journal_file = None
    core._chat_cancel_event = threading.Event()
    core._tools_schema = []
    core._active_language = lambda: "ru"
    core._answer_cache_get = lambda *_a, **_kw: None
    core._answer_cache_put = lambda *_a, **_kw: None
    core._detect_task_profile = lambda _q: "chat"
    core._select_tools_for_query = lambda tools, *_a, **_kw: tools

    class _FakeRouter:
        routes = None

        def info(self):
            return {"chat_model": "fake-qwen"}

        def chat(self, messages=None, **_kw):
            if len(messages or []) == 1:
                return ("", [{"id": "c1", "name": "workflow_kanban", "args": {"action": "board"}}], "local")
            return ("Привет! Всё проверено.", [], "local")

    core._router = _FakeRouter()
    core._action_execute = lambda name, args: '{"ok": true, "total": 0}'
    core._bus = None
    core._guardian_risk = lambda _name: "safe"
    out = core._do_chat([{"role": "user", "content": "Привет"}], bypass_cache=True)
    assert out["content"] == "Привет! Всё проверено."
    assert out["trace"]["model"] == "fake-qwen"
    assert out["trace"]["provider"] == "local"
    assert out["trace"]["elapsed_ms"] >= 0.0
    assert out["trace"]["tools"] == [{"name": "workflow_kanban", "ok": True, "error": ""}]


def test_clean_room_license_and_crlf_audit():
    # Проверка отсутствия заимствованных copyleft-заголовков или внешних импортов конкурентов
    forbidden_markers = ("GNU GENERAL PUBLIC LICENSE", "AGPL", "desktop_buddy", "RazerAVA", "from sumi", "import sumi")
    for folder in ("noah", "native"):
        for p in Path(folder).rglob("*"):
            if p.suffix not in (".py", ".js", ".cpp", ".hpp", ".h"):
                continue
            if "vendor" in p.parts:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for m in forbidden_markers:
                assert m not in txt, f"Найден недопустимый маркер '{m}' в {p}"

    # Проверка строгого CRLF в noah/ui/panel.py и горячих клавиш палитры команд
    panel_path = Path("noah/ui/panel.py")
    raw_panel = panel_path.read_bytes()
    assert raw_panel.replace(b"\r\n", b"").count(b"\n") == 0
    from tests.panel_source import panel_implementation_source
    panel_txt = panel_implementation_source()
    assert 'QKeySequence("Ctrl+Shift+Space")' in panel_txt
    assert 'QKeySequence("Alt+Space")' in panel_txt

    from noah.quick_palette import search_palette_commands
    assert any(it["id"] == "teach.start" for it in search_palette_commands("teach"))
    assert any(it["id"] == "nav.automation" for it in search_palette_commands("канбан"))
