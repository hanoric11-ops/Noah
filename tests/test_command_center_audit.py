"""Комплексная проверка блока «Командный центр» (Command Center).

Покрывает сквозную работу от написания текста до создания и проверки программ
через живые Hub + NoahCore + BusClient + локальный OpenAI-совместимый mock LLM,
а также контракты quick_palette, _quick_run, _select_tools_for_query и wiring в panel.py.
"""
from __future__ import annotations

import ast
import json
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

    # Естественный запрос на создание программы без слова «веб» или «python»
    selected = NoahCore._select_tools_for_query(all_tools, "Создай программу калькулятор")
    names = {(t.get("function") or {}).get("name") for t in (selected or [])}
    assert "appgen_generate" in names
    assert "sandbox_python" in names
    assert "code_agent" in names
    assert "files" in names
    assert NoahCore._detect_task_profile("Создай программу калькулятор") == "code"

    # Обычный запуск программы остаётся на базовом наборе без перегрузки инструментами
    open_sel = NoahCore._select_tools_for_query(all_tools, "Открой программу калькулятор")
    open_names = {(t.get("function") or {}).get("name") for t in (open_sel or [])}
    assert "start_program" in open_names
    assert "appgen_generate" not in open_names


def test_quick_palette_teach_and_appgen_contracts():
    from noah.quick_palette import BUILTIN_PALETTE_COMMANDS, search_palette_commands
    from noah.teach_overlay import BUILTIN_TEACH_RECIPES

    by_id = {c.id: c for c in BUILTIN_PALETTE_COMMANDS}
    assert "teach.start" in by_id
    teach_msg = by_id["teach.start"].payload.get("msg") or {}
    assert teach_msg.get("recipe") in BUILTIN_TEACH_RECIPES
    assert "nav.appgen" in by_id
    assert by_id["nav.appgen"].payload.get("page") == "PAGE_APPGEN"
    assert "nav.studio" in by_id

    calc = search_palette_commands("= 1920*1080")
    assert calc and calc[0]["id"] == "calc.result" and calc[0]["payload"]["text"] == "2073600"


def test_panel_home_wiring_static_and_crlf():
    panel_path = ROOT / "noah" / "ui" / "panel.py"
    raw = panel_path.read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0, "noah/ui/panel.py должен сохранять строгий CRLF"
    src = raw.decode("utf-8")
    tree = ast.parse(src, filename=str(panel_path))
    assert tree is not None

    # Проверяем наличие ключевых привязок Командного центра
    for marker in (
        'self._card_title("Быстрые действия", "home.quick_actions")',
        'self._card_title("Недавние диалоги", "home.recent_chats")',
        'self.PAGE_APPGEN',
        'self.PAGE_STUDIO',
        'self.bus.send({"type": "home.action", "action": "snapshot"})',
    ):
        assert marker in src


def test_command_center_e2e_widgets_text_and_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Живой сквозной тест Командного центра: виджеты, быстрые действия, текст и создание программ."""
    import noah as noah_pkg
    import noah.config as cfgmod
    import noah.hub as hubmod
    import noah.paths as pmod
    from noah.bus import BusClient
    from noah.core import NoahCore

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NOAH_SKIP_AUTO_DOWNLOAD", "1")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(noah_pkg, "DATA_DIR", tmp_path)
    pmod.set_data_dir_override(str(tmp_path))

    script_path = tmp_path / "cc_calc.py"
    captured_requests: list[dict] = []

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
            captured_requests.append(req)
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
                if "cc_calc.py" in str(last.get("content") or "") and len(tool_msgs) == 1 and "sandbox_python" in tool_names:
                    call_args = {"code": f"import sys; sys.path.insert(0, {str(tmp_path)!r}); import cc_calc; print('CALC=', cc_calc.add(17, 25))"}
                    if stream:
                        self._send_sse([
                            {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [{"index": 0, "id": "call_run", "type": "function", "function": {"name": "sandbox_python", "arguments": json.dumps(call_args)}}]}, "finish_reason": None}]},
                            {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                        ])
                        return
                out = f"Готово! Результат выполнения: {last.get('content')}"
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
            if "веб-приложен" in low_u and "appgen_generate" in tool_names:
                args = {"name": "cc-notes-app", "description": "Заметки из Командного центра", "kind": "web", "template": "dashboard"}
                tc = {"index": 0, "id": "call_app", "type": "function", "function": {"name": "appgen_generate", "arguments": json.dumps(args, ensure_ascii=False)}}
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return

            if "программу калькулятор" in low_u and {"files", "sandbox_python"}.issubset(tool_names):
                args = {
                    "action": "write",
                    "path": str(script_path),
                    "text": "def add(a, b):\n    return a + b\n",
                }
                tc = {"index": 0, "id": "call_write", "type": "function", "function": {"name": "files", "arguments": json.dumps(args, ensure_ascii=False)}}
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return

            # Ответ при написании обычного текста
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
                client_holder[0].send({"type": "action.confirm_response", "id": m["id"], "approved": True})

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
            raise TimeoutError(f"Timeout waiting {expect_type}")

        try:
            # 1. Задачи, заметки, Park & Resume, полка, таймеры, кофе-режим, телеметрия, очистка
            t1 = wait_ev({"type": "home.action", "action": "task_add", "title": "Проверить отчёт"}, "home.widgets", lambda e: e.get("action") == "task_add")
            assert t1["ok"] and t1["tasks_summary"] == "0 из 1"
            t2 = wait_ev({"type": "home.action", "action": "task_toggle", "id": t1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "task_toggle")
            assert t2["ok"] and t2["tasks_summary"] == "1 из 1"

            n1 = wait_ev({"type": "home.action", "action": "note_add", "text": "Заметка CC"}, "home.widgets", lambda e: e.get("action") == "note_add")
            assert n1["ok"] and n1["notes_total"] == 1

            p1 = wait_ev({"type": "home.action", "action": "park_task", "title": "Временная пауза"}, "home.widgets", lambda e: e.get("action") == "park_task")
            p2 = wait_ev({"type": "home.action", "action": "resume_task", "id": p1["item"]["id"]}, "home.widgets", lambda e: e.get("action") == "resume_task")
            assert p2["ok"] and p2["item"]["status"] == "resumed"

            tel = wait_ev({"type": "home.action", "action": "telemetry_sample"}, "home.widgets", lambda e: e.get("action") == "telemetry_sample")
            assert tel["ok"] and tel["telemetry"]["ram_total_gb"] > 0

            # 2. Быстрое действие quick.run: успешное и честно неуспешное
            q_ok = wait_ev({"type": "quick.run", "name": "cleanup_status"}, "action.executed", lambda e: e.get("action") == "cleanup_status")
            assert q_ok["ok"] is True and q_ok["quick"] is True

            q_miss = wait_ev({"type": "quick.run", "name": "start_program", "args": {"program": "nonexistent_noah_bin_xyz"}}, "action.executed", lambda e: e.get("action") == "start_program")
            assert q_miss["ok"] is False and q_miss["quick"] is True

            # 3. Диктовка и палитра команд
            dict_res = wait_ev({"type": "dictation.action", "action": "format_text", "text": "привет запятая тест точка"}, "dictation.result")
            assert dict_res["ok"] and dict_res["text"] == "Привет, тест."

            pal_res = wait_ev({"type": "palette.action", "action": "search", "query": "приложения"}, "palette.result")
            assert any(it["id"] == "nav.appgen" for it in pal_res["items"])

            # 4. Написание текста через чат Командного центра
            txt_reply = wait_ev({"type": "chat.user", "text": "Напиши короткое деловое письмо коллегам", "rid": "cc-txt"}, "chat.assistant")
            assert txt_reply["ok"] and "План задач согласован" in txt_reply["text"]

            # 5. Создание и запуск Python-программы по естественному запросу «Создай программу калькулятор»
            py_reply = wait_ev({"type": "chat.user", "text": "Создай программу калькулятор и проверь её", "rid": "cc-py"}, "chat.assistant")
            assert py_reply["ok"] and script_path.is_file()
            assert "CALC= 42" in py_reply["text"]

            # 6. Создание веб-приложения через appgen_generate
            app_reply = wait_ev({"type": "chat.user", "text": "Создай веб-приложение для заметок", "rid": "cc-web"}, "chat.assistant")
            assert app_reply["ok"] and (tmp_path / "apps" / "cc-notes-app" / "index.html").is_file()
            assert "cc-notes-app" in app_reply["text"]
        finally:
            client.stop()
            core.stop()
            stop_hub()
            pmod.set_data_dir_override(None)
    finally:
        srv.shutdown()
