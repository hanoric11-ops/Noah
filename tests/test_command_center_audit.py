"""Комплексная и стрессовая проверка блока «Командный центр» (Command Center).

Покрывает сквозную работу от написания текста до создания и запуска программ
через живые Hub + NoahCore + BusClient + локальный OpenAI-совместимый mock LLM,
все 24+ команды Quick Palette, все 14 быстрых действий, все 20+ поддействий home.action,
оффлайн-команды, отказ подтверждения, защиту от кеша при вызовах инструментов,
а также граничные/некорректные входные данные и строгий CRLF/AST контракт panel.py.
"""
from __future__ import annotations

import ast
import json
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_select_tools_for_program_creation_and_profile():
    from noah.actions import get_tools_schema
    from noah.core import NoahCore

    all_tools = get_tools_schema()

    selected = NoahCore._select_tools_for_query(all_tools, "Создай программу калькулятор")
    names = {(t.get("function") or {}).get("name") for t in (selected or [])}
    assert {"appgen_generate", "sandbox_python", "code_agent", "files"}.issubset(names)
    assert NoahCore._detect_task_profile("Создай программу калькулятор") == "code"

    open_sel = NoahCore._select_tools_for_query(all_tools, "Открой программу калькулятор")
    open_names = {(t.get("function") or {}).get("name") for t in (open_sel or [])}
    assert "start_program" in open_names
    assert "appgen_generate" not in open_names


def test_agent_pool_chat_facade_preserves_budget_and_status_contract():
    from types import SimpleNamespace

    from noah.core import NoahCore

    calls = []
    sent = []

    class _Pool:
        def run_task(self, goal, **kwargs):
            calls.append((goal, kwargs))
            return SimpleNamespace(
                task_id="task-1",
                status="done",
                steps=[SimpleNamespace(
                    status="done", role="researcher", goal="Find facts", output="Found them",
                )],
                final_answer="Plan result",
            )

        def status_snapshot(self, limit=0):
            return {"limit": limit, "active": 0}

    class _Bus:
        def send(self, payload):
            sent.append(payload)

    core = NoahCore.__new__(NoahCore)
    core._agent_pool = _Pool()
    core._bus = _Bus()

    reply = core._run_agent_pool_in_chat("Gather facts", profile="work", tier="owner")

    assert "task-1" in reply and "Plan result" in reply
    assert len(calls) == 1
    goal, kwargs = calls[0]
    assert goal == "Gather facts"
    assert kwargs["profile"] == "work" and kwargs["tier"] == "owner"
    assert kwargs["budget"].max_steps == 8
    assert kwargs["budget"].allow_confirm_actions is False
    assert kwargs["use_llm"] is True
    assert sent == [{"type": "agents.status", "ok": True, "pool": {"limit": 12, "active": 0}}]


def test_quick_palette_all_commands_and_7lang_i18n():
    from noah.i18n import strings as i18n_strings
    from noah.quick_palette import BUILTIN_PALETTE_COMMANDS, search_palette_commands
    from noah.teach_overlay import BUILTIN_TEACH_RECIPES

    from tests.panel_source import panel_implementation_source

    panel_src = panel_implementation_source()
    page_attrs = set(re.findall(r"\b(PAGE_[A-Z0-9_]+)\b", panel_src))
    ui_cmds_handled = set(re.findall(r'uc\s*==\s*"([a-z_]+)"', panel_src))

    by_id = {c.id: c for c in BUILTIN_PALETTE_COMMANDS}
    assert "teach.start" in by_id
    assert (by_id["teach.start"].payload.get("msg") or {}).get("recipe") in BUILTIN_TEACH_RECIPES
    assert "nav.appgen" in by_id and "nav.studio" in by_id

    for cmd in BUILTIN_PALETTE_COMMANDS:
        kind = cmd.payload.get("kind")
        assert kind in ("nav", "ui", "action", "bus", "copy", "chat")
        if kind == "nav":
            assert cmd.payload.get("page") in page_attrs, f"Несуществующая страница {cmd.payload}"
        elif kind == "ui":
            assert cmd.payload.get("cmd") in ui_cmds_handled, f"Необработанная ui-команда {cmd.payload}"
        elif kind == "bus":
            assert isinstance(cmd.payload.get("msg"), dict) and cmd.payload["msg"].get("type")

    calc = search_palette_commands("= 1920*1080")
    assert calc and calc[0]["id"] == "calc.result" and calc[0]["payload"]["text"] == "2073600"

    # Проверка 7 языков для ключей Командного центра и дока
    for lang in ("ru", "en", "de", "fr", "es", "uk", "kk"):
        table = i18n_strings.STRINGS[lang]
        for key in (
            "home.hero_sub", "home.new_chat", "home.chip_summary", "home.chip_pc",
            "home.chip_screen", "home.chip_plan", "home.proactive_title",
            "home.quick_actions", "home.recent_chats", "dock.dictate",
            "dock.translate", "dock.palette",
        ):
            assert str(table.get(key) or "").strip(), f"Пустой перевод {lang}:{key}"


def test_panel_home_wiring_static_and_crlf():
    panel_path = ROOT / "noah" / "ui" / "panel.py"
    raw = panel_path.read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0, "noah/ui/panel.py должен сохранять строгий CRLF"
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    tree = ast.parse(src, filename=str(panel_path))
    assert tree is not None

    for marker in (
        'self._card_title("Быстрые действия", "home.quick_actions")',
        'self._card_title("Недавние диалоги", "home.recent_chats")',
        'self.PAGE_APPGEN',
        'self.PAGE_STUDIO',
        'self.bus.send({"type": "home.action", "action": "snapshot"})',
        'self.popup.clear()',
        'self._quick_ask_prompt(q)',
        'i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru"))',
        'lbl.setTextFormat(Qt.PlainText)',
    ):
        assert marker in src, f"Отсутствует обязательная привязка: {marker}"


def test_home_widgets_corrupt_json_and_adversarial(tmp_path: Path):
    from noah.home_widgets import HomeWidgetsStore

    bad = tmp_path / "home_widgets_default.json"
    bad.write_text("{corrupt_json!!!", encoding="utf-8")
    st = HomeWidgetsStore(data_dir=tmp_path, profile="default")
    snap = st.snapshot()
    assert snap["tasks"] == [] and snap["notes"] == [] and snap["parked"] == []

    assert st.add_task("   ")["ok"] is False
    assert st.add_note("")["ok"] is False
    assert st.park_task("  ")["ok"] is False
    assert st.delete_task("missing")["ok"] is False
    assert st.delete_note("missing")["ok"] is False
    assert st.delete_parked("missing")["ok"] is False


def test_command_center_quick_palette_metrics_and_wiring_fixes(tmp_path: Path):
    from noah.home_widgets import format_system_mood
    from noah.quick_palette import safe_calc_expression, search_palette_commands

    # 1. Защита AST-калькулятора от OverflowError на inf / nan и невалидных лимитов
    assert safe_calc_expression("= 1e200 * 1e200") is None
    assert safe_calc_expression("= 1e309") is None
    assert safe_calc_expression("= 1 / 1e-310") is None
    assert safe_calc_expression("= 1920 * 1080") == "2073600"
    assert len(search_palette_commands("чат", limit=0)) == 1
    assert len(search_palette_commands("чат", limit=-1)) == 1

    # 2. Защита format_system_mood от NaN / Inf / нечисловых значений
    mood_txt = format_system_mood({
        "cpu_pct": "bad",
        "ram_pct": float("nan"),
        "disk_free_gb": float("inf"),
        "gpu_vram_pct": "oops",
    })
    assert isinstance(mood_txt, str) and mood_txt
    assert "nan" not in mood_txt.lower() and "inf" not in mood_txt.lower()

    # 3. Проверка отсутствия ошибочной передачи Path вместо include_gpu: bool
    for rel in ("noah/core.py", "noah/remote/pwa.py"):
        src_c = (ROOT / rel).read_text(encoding="utf-8")
        assert "collect_system_metrics(_data_dir)" not in src_c
        assert "collect_system_metrics(ddir)" not in src_c

    # 4. Проверка фиксов Командного центра и Палитры в panel.py
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert 'lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))' in panel_src
    assert 'self._translate_screen_clicked("ru")' not in panel_src
    assert 'if bmsg.get("type") == "teach.action" and not bmsg.get("lang"):' in panel_src
    assert 'if act_name == "reminder_done" and msg.get("ok"):' in panel_src
    assert 'self.bus.send({"type": "reminders.list"})' in panel_src
    assert 'msg.get("action") == "bug_hunters"' in panel_src
    assert 'if self.island is None and bool((self.cfg.get("ui") or {}).get("island_enabled", True)):' in panel_src

    # 5. Совместимость get_now_playing / control_media в media_control и /api/media в pwa.py
    from noah.media_control import control_media, get_now_playing
    from noah.remote.pwa import build_remote_deck_snapshot, execute_remote_deck_action

    np_st = get_now_playing()
    assert isinstance(np_st, dict) and np_st.get("status") in ("playing", "paused", "idle")
    ok_bad, err_bad = control_media("invalid_cmd_xyz")
    assert ok_bad is False and err_bad
    snap = build_remote_deck_snapshot(tmp_path)
    assert snap["ok"] is True and snap["media"].get("status") in ("playing", "paused", "idle")
    code_bad, res_bad = execute_remote_deck_action("/api/media", {"command": "invalid_cmd_xyz"}, data_dir=tmp_path)
    assert code_bad == 400 and res_bad["ok"] is False and "status" in res_bad["media"]


def test_command_center_e2e_exhaustive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Сквозной аудит Командного центра: виджеты, ошибки ввода, оффлайн, текст и программы."""
    import noah as noah_pkg
    import noah.config as cfgmod
    import noah.hub as hubmod
    import noah.paths as pmod
    from noah.bus import BusClient
    from noah.core import NoahCore
    from noah.quick_palette import BUILTIN_PALETTE_COMMANDS

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NOAH_SKIP_AUTO_DOWNLOAD", "1")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(noah_pkg, "DATA_DIR", tmp_path)
    pmod.set_data_dir_override(str(tmp_path))

    script_path = tmp_path / "cc_calc.py"
    run_counter = {"calc": 0}
    deny_flag = {"active": False}

    class _MockSSELLM(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if self.path.startswith("/v1/models"):
                body = json.dumps({"object": "list", "data": [{"id": "mock-cc-llm", "object": "model"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def _send_sse(self, chunks: list[dict]):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for ch in chunks:
                self.wfile.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0") or 0)
            req = json.loads(self.rfile.read(n).decode("utf-8", errors="ignore") or "{}")
            stream = bool(req.get("stream", False))
            msgs = req.get("messages") or []
            tools = req.get("tools") or []
            tool_names = {(t.get("function") or {}).get("name") for t in tools}
            last = msgs[-1] if msgs else {}
            user_txt = ""
            for m in reversed(msgs):
                if m.get("role") == "user":
                    user_txt = str(m.get("content") or "")
                    break

            if last.get("role") == "tool":
                tool_msgs = [m for m in msgs if m.get("role") == "tool"]
                tool_s = str(last.get("content") or "")
                if ("cc_calc.py" in tool_s or "cc_calc_v2.py" in tool_s) and len(tool_msgs) == 1 and "sandbox_python" in tool_names:
                    mod_name = "cc_calc_v2" if "cc_calc_v2.py" in tool_s else "cc_calc"
                    call_args = {"code": f"import sys; sys.path.insert(0, {str(tmp_path)!r}); import {mod_name} as m; print('CALC=', m.add(17, 25))"}
                    self._send_sse([
                        {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [{"index": 0, "id": "call_run", "type": "function", "function": {"name": "sandbox_python", "arguments": json.dumps(call_args)}}]}, "finish_reason": None}]},
                        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                    ])
                    return
                out = f"Готово! Вызов #{run_counter['calc']}: {last.get('content')}"
                if stream:
                    self._send_sse([
                        {"choices": [{"index": 0, "delta": {"role": "assistant", "content": out[:16]}, "finish_reason": None}]},
                        {"choices": [{"index": 0, "delta": {"content": out[16:]}, "finish_reason": "stop"}]},
                    ])
                    return
                body = json.dumps({"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": out}}]}, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            low_u = user_txt.lower()
            if "секретный-проект" in low_u and "appgen_generate" in tool_names:
                args = {"name": "denied-app", "description": "Не должен создаться", "kind": "web", "template": "dashboard"}
                tc = {"index": 0, "id": "call_deny", "type": "function", "function": {"name": "appgen_generate", "arguments": json.dumps(args, ensure_ascii=False)}}
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return

            if "веб-приложен" in low_u and "appgen_generate" in tool_names:
                args = {"name": "cc-notes-app", "description": "Заметки из Командного центра", "kind": "web", "template": "dashboard"}
                tc = {"index": 0, "id": "call_app", "type": "function", "function": {"name": "appgen_generate", "arguments": json.dumps(args, ensure_ascii=False)}}
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return

            if "программу калькулятор" in low_u and {"files", "sandbox_python"}.issubset(tool_names):
                run_counter["calc"] += 1
                target_p = script_path if run_counter["calc"] == 1 else (tmp_path / "cc_calc_v2.py")
                args = {
                    "action": "write",
                    "path": str(target_p),
                    "text": f"# run={run_counter['calc']}\ndef add(a, b):\n    return a + b\n",
                }
                tc = {"index": 0, "id": f"call_write_{run_counter['calc']}", "type": "function", "function": {"name": "files", "arguments": json.dumps(args, ensure_ascii=False)}}
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return

            text_out = "Уважаемые коллеги, добрый день! План задач согласован и готов к запуску."
            if stream:
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "content": text_out[:24]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {"content": text_out[24:]}, "finish_reason": "stop"}]},
                ])
                return
            body = json.dumps({"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text_out}}]}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockSSELLM)
    llm_port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        cfg = cfgmod.load()
        cfg["brains"] = {
            "route_mode": "local_only",
            "local": {
                "provider": "llamacpp",
                "base_url": f"http://127.0.0.1:{llm_port}/v1",
                "model": "mock-cc-llm",
                "api_key": "",
            },
        }
        cfg.setdefault("voice", {})["wake_enabled"] = False
        cfg.setdefault("screensense", {})["enabled"] = False
        cfg.setdefault("files", {})["index_enabled"] = False
        cfg.setdefault("profiles", {})["wizard_on_start"] = False
        cfg.setdefault("profiles", {})["ask_on_start"] = False
        cfg.setdefault("ui", {})["show_avatar"] = False
        cfgmod.save(cfg)

        hubmod._TOKEN = hubmod._load_or_create_token()
        bus_port = _free_port()
        stop_hub = hubmod.start_in_thread(bus_port)
        time.sleep(0.3)

        core = NoahCore(port=bus_port)
        core.start()
        deadline = time.time() + 10.0
        while time.time() < deadline:
            b = getattr(core, "_bus", None)
            if b is not None and b.connected:
                break
            time.sleep(0.05)

        events: list[dict] = []
        ev_lock = threading.Lock()
        client_holder: list[BusClient] = []

        def _on_msg(m: dict):
            with ev_lock:
                events.append(m)
            if m.get("type") == "action.confirm_request" and client_holder:
                client_holder[0].send({
                    "type": "action.confirm_response",
                    "id": m["id"],
                    "approved": not deny_flag["active"],
                })

        client = BusClient(f"ws://127.0.0.1:{bus_port}", origin="ui", on_message=_on_msg)
        client_holder.append(client)
        client.start()
        t0 = time.time()
        while not client.connected and time.time() - t0 < 5.0:
            time.sleep(0.03)
        assert client.connected

        def wait_ev(msg: dict, expect_type: str, match=None, timeout: float = 12.0) -> dict:
            with ev_lock:
                idx = len(events)
            client.send(msg)
            end = time.time() + timeout
            while time.time() < end:
                with ev_lock:
                    sl = events[idx:]
                for e in sl:
                    if e.get("type") == expect_type and (match is None or match(e)):
                        return e
                time.sleep(0.03)
            raise TimeoutError(f"Timeout waiting {expect_type} for {msg}")

        try:
            # 1. Полный цикл всех home.action
            t1 = wait_ev({"type": "home.action", "action": "task_add", "title": "Проверить отчёт"}, "home.widgets", lambda e: e.get("action") == "task_add")
            assert t1["ok"] and t1["tasks_summary"] == "0 из 1"
            wait_ev({"type": "home.action", "action": "task_toggle", "id": t1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "task_toggle")
            t_clr = wait_ev({"type": "home.action", "action": "tasks_clear_done"}, "home.widgets", lambda e: e.get("action") == "tasks_clear_done")
            assert t_clr["ok"] and t_clr["tasks_total"] == 0

            n1 = wait_ev({"type": "home.action", "action": "note_add", "text": "Заметка CC"}, "home.widgets", lambda e: e.get("action") == "note_add")
            wait_ev({"type": "home.action", "action": "note_toggle", "id": n1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "note_toggle")
            n_del = wait_ev({"type": "home.action", "action": "note_delete", "id": n1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "note_delete")
            assert n_del["ok"] and n_del["notes_total"] == 0

            p1 = wait_ev({"type": "home.action", "action": "park_task", "title": "Временная пауза"}, "home.widgets", lambda e: e.get("action") == "park_task")
            p2 = wait_ev({"type": "home.action", "action": "resume_task", "id": p1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "resume_task")
            assert p2["ok"] and p2["item"]["status"] == "resumed"
            wait_ev({"type": "home.action", "action": "delete_parked", "id": p1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "delete_parked")

            shelf_f = tmp_path / "shelf_doc.txt"
            shelf_f.write_text("shelf", encoding="utf-8")
            sh1 = wait_ev({"type": "home.action", "action": "shelf_add", "path": str(shelf_f)}, "home.widgets", lambda e: e.get("action") == "shelf_add")
            assert sh1["ok"] and len(sh1["shelf"]) == 1
            sh2 = wait_ev({"type": "home.action", "action": "shelf_clear"}, "home.widgets", lambda e: e.get("action") == "shelf_clear")
            assert sh2["ok"] and len(sh2["shelf"]) == 0

            tm1 = wait_ev({"type": "home.action", "action": "timer_start", "minutes": 5, "label": "Фокус"}, "home.widgets", lambda e: e.get("action") == "timer_start")
            wait_ev({"type": "home.action", "action": "timer_toggle", "id": tm1["timer"]["id"]}, "home.widgets", lambda e: e.get("action") == "timer_toggle")
            wait_ev({"type": "home.action", "action": "timer_delete", "id": tm1["timer"]["id"]}, "home.widgets", lambda e: e.get("action") == "timer_delete")

            ka1 = wait_ev({"type": "home.action", "action": "keep_awake", "toggle": True, "duration_min": 20}, "home.widgets", lambda e: e.get("action") == "keep_awake")
            assert ka1["enabled"] is True
            ka2 = wait_ev({"type": "home.action", "action": "keep_awake", "enabled": False}, "home.widgets", lambda e: e.get("action") == "keep_awake")
            assert ka2["enabled"] is False

            tel = wait_ev({"type": "home.action", "action": "telemetry_sample"}, "home.widgets", lambda e: e.get("action") == "telemetry_sample")
            assert tel["ok"] and tel["telemetry"]["ram_total_gb"] > 0

            # 2. Некорректные / граничные входные данные — ни одного необработанного падения
            bad_cases = [
                {"type": "home.action", "action": "reminder_done", "id": "not-an-int"},
                {"type": "home.action", "action": "volume_step", "delta": "bad"},
                {"type": "home.action", "action": "brightness_step", "delta": "bad"},
                {"type": "home.action", "action": "keep_awake", "duration_min": "bad"},
                {"type": "home.action", "action": "timer_start", "minutes": "bad"},
                {"type": "home.action", "action": "clipboard_list", "limit": "bad"},
                {"type": "home.action", "action": "unknown_cc_action"},
            ]
            for bc in bad_cases:
                res = wait_ev(bc, "home.widgets", lambda e, a=bc["action"]: e.get("action") == a)
                assert isinstance(res, dict) and "action" in res

            # 3. Оффлайн-команды из Командного центра + синхронизация home.widgets
            off_park = wait_ev({"type": "chat.user", "text": "запаркуй задачу оффлайн аудит", "rid": "off-park"}, "home.widgets", lambda e: e.get("action") == "offline_park_task")
            assert off_park.get("parked_total", 0) >= 1 and off_park["parked"][0]["title"] == "оффлайн аудит"
            off_res = wait_ev({"type": "chat.user", "text": "верни отложенное", "rid": "off-res"}, "home.widgets", lambda e: e.get("action") == "offline_resume_task")
            assert off_res["parked"][0]["status"] == "resumed"

            # 4. Все bus/action команды из палитры BUILTIN_PALETTE_COMMANDS
            for pc in BUILTIN_PALETTE_COMMANDS:
                kind = pc.payload.get("kind")
                if kind == "action":
                    r_act = wait_ev(
                        {"type": "quick.run", "name": pc.payload["name"], "args": pc.payload.get("args") or {}},
                        "action.executed",
                        lambda e, nm=pc.payload["name"]: e.get("action") == nm,
                    )
                    assert "ok" in r_act and r_act["quick"] is True
                elif kind == "bus":
                    bmsg = pc.payload["msg"]
                    expected_t = {
                        "companion_life.action": "companion_life.result",
                        "teach.action": "teach.state",
                        "home.action": "home.widgets",
                    }.get(bmsg["type"])
                    if expected_t:
                        r_bus = wait_ev(bmsg, expected_t)
                        assert r_bus.get("ok") is True

            # 5. Честный ok=False на ошибочных quick.run и защита не-dict args
            q_miss = wait_ev({"type": "quick.run", "name": "start_program", "args": {"program": "nonexistent_noah_bin_xyz"}}, "action.executed", lambda e: e.get("action") == "start_program")
            assert q_miss["ok"] is False and q_miss["quick"] is True
            q_bad_args = wait_ev({"type": "quick.run", "name": "cleanup_status", "args": "not_a_dict"}, "action.executed", lambda e: e.get("action") == "cleanup_status")
            assert q_bad_args["ok"] is True

            # 6. Диктовка, переводчик, поиск палитры
            dict_res = wait_ev({"type": "dictation.action", "action": "format_text", "text": "привет запятая тест точка"}, "dictation.result")
            assert dict_res["ok"] and dict_res["text"] == "Привет, тест."

            pal_res = wait_ev({"type": "palette.action", "action": "search", "query": "приложения"}, "palette.result")
            assert any(it["id"] == "nav.appgen" for it in pal_res["items"])

            # 7. Написание текста через чат
            txt_reply = wait_ev({"type": "chat.user", "text": "Напиши короткое деловое письмо коллегам", "rid": "cc-txt"}, "chat.assistant")
            assert txt_reply["ok"] and "План задач согласован" in txt_reply["text"]

            # 8. Создание и повторный запуск Python-программы (проверяем отсутствие ложного кеша!)
            py_reply_1 = wait_ev({"type": "chat.user", "text": "Создай программу калькулятор и проверь её", "rid": "cc-py-1"}, "chat.assistant")
            assert py_reply_1["ok"] and script_path.is_file()
            assert "Вызов #1:" in py_reply_1["text"] and "CALC= 42" in py_reply_1["text"]

            py_reply_2 = wait_ev({"type": "chat.user", "text": "Создай программу калькулятор и проверь её", "rid": "cc-py-2"}, "chat.assistant")
            assert py_reply_2["ok"] and "Вызов #2:" in py_reply_2["text"] and "# run=2" in (tmp_path / "cc_calc_v2.py").read_text(encoding="utf-8")

            # 9. Создание веб-приложения и отказ подтверждения
            app_reply = wait_ev({"type": "chat.user", "text": "Создай веб-приложение для заметок", "rid": "cc-web"}, "chat.assistant")
            assert app_reply["ok"] and (tmp_path / "apps" / "cc-notes-app" / "index.html").is_file()

            deny_flag["active"] = True
            denied_reply = wait_ev({"type": "chat.user", "text": "Создай веб-приложение секретный-проект", "rid": "cc-deny"}, "chat.assistant")
            assert any(w in denied_reply["text"].lower() for w in ("отклонил", "подтверж", "отменено"))
            assert not (tmp_path / "apps" / "denied-app").exists()
        finally:
            client.stop()
            core.stop()
            stop_hub()
            pmod.set_data_dir_override(None)
    finally:
        srv.shutdown()


def test_command_center_audit_round3_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Регрессионные тесты 3-го раунда аудита Командного центра, Палитры и PWA."""
    from noah.home_widgets import (
        HomeWidgetsStore,
        build_home_snapshot,
        collect_system_metrics,
        scan_cleanup_summary,
    )
    from noah.quick_palette import search_palette_commands
    from noah.remote.pwa import execute_remote_deck_action

    # 1. build_home_snapshot с внешним store возвращает фактический profile этого store
    st_work = HomeWidgetsStore(data_dir=tmp_path, profile="work")
    st_work.add_task("Сдать отчёт")
    snap = build_home_snapshot(store=st_work, include_system=False)
    assert snap["profile"] == "work" and snap["tasks_total"] == 1

    # 2. scan_cleanup_summary учитывает max_age_days в ключе кэша
    s7 = scan_cleanup_summary(max_age_days=7, force=True)
    s30 = scan_cleanup_summary(max_age_days=30, force=False)
    assert s7["max_age_days"] == 7 and s30["max_age_days"] == 30

    # 3. collect_system_metrics при util_pct=None сохраняет gpu_util_pct=None вместо 0.0
    import noah.home_widgets as hw_mod
    monkeypatch.setattr(
        hw_mod,
        "_read_gpu_cached",
        lambda: ("TestGPU", {"util_pct": None, "vram_used_mb": 1024.0, "vram_total_mb": 8192.0}),
    )
    met = collect_system_metrics(include_gpu=True, include_disk=False)
    assert met["gpu_name"] == "TestGPU" and met["gpu_util_pct"] is None and met["gpu_vram_pct"] == 12.5

    # 4. search_palette_commands не перекрывает команды на одиночных числах ('25', '60')
    res_num = search_palette_commands("25")
    assert all(it["id"] != "calc.result" for it in res_num)
    res_eq = search_palette_commands("= 25")
    assert res_eq and res_eq[0]["id"] == "calc.result" and res_eq[0]["payload"]["text"] == "25"

    # 5. PWA execute_remote_deck_action: строковый boolean и невалидный set_dnd -> 400
    c_bad, r_bad = execute_remote_deck_action("/api/companion_life", {"action": "set_dnd", "minutes": "bad"}, data_dir=tmp_path)
    assert c_bad == 400 and r_bad["ok"] is False
    c_fb, r_fb = execute_remote_deck_action("/api/companion_life", {"action": "feedback", "kind": "break", "accepted": "false"}, data_dir=tmp_path)
    assert c_fb == 200 and r_fb["ok"] is True

    # 6. Panel.py + home-island runtime: сохранение Companion Life и закрытие ClipStore
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    for marker in (
        "self.cb_companion_life",
        "self.cb_proactive_followups",
        "self.cb_proactive_avatar",
        'i18nmod.tr("home.proactive_idle_t", _lang)',
        'self.bus.send({"type": "home.action", "action": "snapshot"})',
    ):
        assert marker in panel_src
    home_src = (ROOT / "noah" / "core_home_island.py").read_text(encoding="utf-8")
    assert "st.close()" in home_src


def test_command_center_audit_round4_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Регрессионные тесты 4-го раунда аудита Companion Life, Music actions, PWA и Panel."""
    from noah.actions import music as music_act
    from noah.companion_life import CompanionLifeConfig, CompanionLifeEngine, MoodState
    from noah.core import NoahCore, _process_bus_message
    from noah.remote.pwa import execute_remote_deck_action

    # 1. CompanionLife устойчив к None / NaN / строкам в конфиге, метриках, напоминаниях и DND
    ms = MoodState.from_dict({"energy": None, "warmth": float("nan"), "focus": "bad"})
    assert (ms.energy, ms.warmth, ms.focus) == (82, 78, 76)
    cfg = CompanionLifeConfig.from_dict({"quiet_start_hour": "nan", "daily_limit": None})
    assert cfg.quiet_start_hour == 23 and cfg.daily_limit == 6

    eng = CompanionLifeEngine(tmp_path)
    st_dnd = eng.set_dnd(True)
    assert st_dnd["dnd_active"] is False
    ev = eng.evaluate(
        metrics={"cpu_pct": float("nan"), "ram_pct": "bad", "disk_free_gb": 2.0},
        upcoming_reminder={"id": "r1", "text": "Созвон", "due_ts": "bad"},
        peak_hour="bad",
        force=True,
    )
    assert ev is not None and ev["kind"] == "disk_low"
    mood_out = eng.update_mood_from_interaction("норм", metrics={"cpu_pct": float("nan"), "ram_pct": None})
    assert 0 <= mood_out["energy"] <= 100

    # 2. music_control / set_brightness_action не падают на volume_only без volume и некорректных числах
    assert "Укажите уровень" in music_act.music_control(command="volume_only", volume=None)
    assert "Некорректная громкость" in music_act.music_control(command="volume_only", volume="bad")
    assert "Некорректная громкость" in music_act.music_control(command="volume_only", volume=float("nan"))
    assert "Некорректный уровень" in music_act.set_brightness_action(level="bad")
    assert "Некорректное смещение" in music_act.set_brightness_action(delta=float("nan"))

    # 3. PWA set_dnd отклоняет boolean minutes=true (400), а core translator.action отбрасывает битый region
    c_bool, r_bool = execute_remote_deck_action("/api/companion_life", {"action": "set_dnd", "minutes": True}, data_dir=tmp_path)
    assert c_bool == 400 and r_bool["ok"] is False

    seen_regions: list = []
    from noah import screen_translator as st_mod
    monkeypatch.setattr(
        st_mod,
        "translate_screen",
        lambda **kw: (seen_regions.append(kw.get("region")), {"ok": False, "error": "ocr empty", "source_text": "", "translated_text": ""})[1],
    )
    core = NoahCore.__new__(NoahCore)
    core._config = {}
    core._router = None
    sent_msgs: list[dict] = []
    bus = type("_B", (), {"send": lambda _s, m: sent_msgs.append(dict(m))})()
    _process_bus_message(
        core,
        bus,
        {"type": "translator.action", "action": "capture_translate", "region": ["bad", 0, 100, 100]},
    )
    assert seen_regions == [] and sent_msgs[-1]["type"] == "translator.result"
    assert not sent_msgs[-1]["ok"] and "снимок не сделан" in sent_msgs[-1]["error"]

    # 4. Контракты panel.py и remote/__init__.py
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    for marker in (
        'QTimer.singleShot(450, lambda: self.setWindowOpacity(1.0))',
        'not getattr(self.island, "_user_hidden", False)',
        '_dmsg = str(msg.get("message") or msg.get("error") or "").strip()',
        'd_tot = sys_m.get("disk_total_gb")',
    ):
        assert marker in panel_src
    rem_src = (ROOT / "noah" / "remote" / "__init__.py").read_text(encoding="utf-8")
    assert "Тихий режим выключен" in rem_src and "r.ok === false" in rem_src


