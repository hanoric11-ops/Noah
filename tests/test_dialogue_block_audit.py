"""Регрессионные тесты глубокого аудита блока Диалога (чат, сессии, память, мозги, remote, UI)."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _make_stub_core(tmp_path: Path, monkeypatch):
    from noah import config as cfgmod
    from noah.core import NoahCore
    from noah.memory import Memory

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_file)

    core = NoahCore.__new__(NoahCore)
    core._config = {
        "memory": {"context_messages": 14},
        "brains": {"local": {"fast": True, "model": "qwen2.5:7b"}},
        "ui": {"language": "ru"},
        "profiles": {"active": "default", "known": ["default"], "data": {"default": {}}},
    }
    core._memory = Memory(tmp_path / "mem.db", profile="default")
    core._personal = None
    core._personal_path = tmp_path / "personal.db"
    core._reminders = None
    core._reminders_path = tmp_path / "reminders.db"
    core._mind = None
    core._scoped_mem = None
    core._profile = "default"
    core._context_compressor = None
    core._chat_cancel_event = threading.Event()
    core._chat_seq = 0
    core._answer_cache = {}
    core._answer_cache_lock = threading.Lock()
    core._ui_bus_seen = False
    core._skills = None
    core._tools_schema = []
    core._action_execute = None
    core._journal_file = None
    core._stopped = False
    core._bus = None
    core._set_bg_active = lambda _v=True: None
    core._router = SimpleNamespace(
        routes=None,
        info=lambda: {"chat_model": "qwen2.5:7b", "local_model": "qwen2.5:7b"},
        chat=lambda *a, **kw: ("ok", [], "local"),
    )
    return core, cfgmod


def test_open_session_switch_and_cross_profile_isolation(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, _ = _make_stub_core(tmp_path, monkeypatch)
    sent: list[dict] = []

    class _Bus:
        def send(self, m):
            sent.append(m)

    bus = _Bus()

    # Создаём две сессии в default и одну сессию в чужом профиле alice
    core._memory.session = "sess-old"
    core._memory.add("user", "Старый вопрос")
    core._memory.add("assistant", "Старый ответ", brain="main")

    core._memory.profile = "alice"
    core._memory.session = "sess-alice"
    core._memory.add("user", "Секрет Алисы")
    core._memory.add("assistant", "Ответ Алисе", brain="main")

    core._memory.profile = "default"
    core._memory.session = "sess-new"

    # Переключение на sess-old со switch=True меняет core._memory.session
    _process_bus_message(core, bus, {"type": "chat.open_session", "session": "sess-old", "switch": True})
    assert core._memory.session == "sess-old"
    hist_pkt = [m for m in sent if m.get("type") == "memory.history"][-1]
    assert len(hist_pkt["items"]) == 2

    # Попытка переключиться на чужую сессию sess-alice блокируется
    sent.clear()
    _process_bus_message(core, bus, {"type": "chat.open_session", "session": "sess-alice", "switch": True})
    assert core._memory.session == "sess-old"
    hist_alice = [m for m in sent if m.get("type") == "memory.history"][-1]
    assert hist_alice["items"] == []

    # list_sessions фильтрует заголовок строго по profile
    sessions = core._memory.list_sessions()
    assert all(s["session"] != "sess-alice" for s in sessions)
    assert any(s["session"] == "sess-old" and "Старый вопрос" in s["title"] for s in sessions)

    # Panel _open_session_by_id обязан отправлять switch=True
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert '"type": "chat.open_session", "session": sid, "switch": True' in panel_src
    core._memory.close()


def test_session_pinning_protects_against_mid_request_session_switch(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, _ = _make_stub_core(tmp_path, monkeypatch)
    sent: list[dict] = []

    class _Bus:
        def send(self, m):
            sent.append(m)

    bus = _Bus()
    core._memory.session = "sess-1"

    def _switch_during_chat(messages, **_kw):
        # Пользователь переключил сессию пока LLM думала
        core._memory.session = "sess-2"
        return {"role": "assistant", "content": "Ответ строго в первую сессию."}

    core._do_chat = _switch_during_chat  # type: ignore[method-assign]
    _process_bus_message(core, bus, {"type": "chat.user", "text": "Вопрос 1", "rid": "r-pin-1"})

    assert core._memory.pinned is None
    assert core._memory.session == "sess-2"
    h1 = core._memory.get_history("sess-1")
    h2 = core._memory.get_history("sess-2")
    assert [m["content"] for m in h1] == ["Вопрос 1", "Ответ строго в первую сессию."]
    assert h2 == []
    asst = [m for m in sent if m.get("type") == "chat.assistant"][-1]
    assert asst["session"] == "sess-1"

    # В таблице messages не должно быть лишней дублирующей строки с role='response'
    rows = core._memory._conn.execute(
        "SELECT role FROM messages WHERE session = ?", ("sess-1",)
    ).fetchall()
    assert [r[0] for r in rows] == ["user", "assistant"]

    # Теперь проверяем pin() в chat.regen при переключении сессии посередине регенерации
    core._memory.session = "sess-1"

    def _switch_during_regen(messages, **_kw):
        core._memory.session = "sess-other"
        return {"role": "assistant", "content": "Альтернатива строго в sess-1."}

    core._do_chat = _switch_during_regen  # type: ignore[method-assign]
    _process_bus_message(core, bus, {
        "type": "chat.regen",
        "text": "Вопрос 1",
        "previous_answers": ["Ответ строго в первую сессию."],
        "variant": 2,
        "rid": "regen-pin",
    })
    assert core._memory.pinned is None
    h1_after = core._memory.get_history("sess-1")
    assert h1_after[-1]["content"] == "Альтернатива строго в sess-1."
    assert core._memory.get_history("sess-other") == []
    reg_pkt = [m for m in sent if m.get("type") == "chat.assistant"][-1]
    assert reg_pkt["session"] == "sess-1"
    core._memory.close()


def test_errors_and_cancellations_are_not_saved_into_history(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, _ = _make_stub_core(tmp_path, monkeypatch)
    sent: list[dict] = []

    class _Bus:
        def send(self, m):
            sent.append(m)

    bus = _Bus()
    core._memory.session = "sess-clean"

    # Ошибка [ОШИБКА] не попадает в SQLite-память и помечает ok=False
    core._do_chat = lambda *a, **kw: {"role": "assistant", "content": "[ОШИБКА] Модель не отвечает", "ok": False}  # type: ignore[method-assign]
    _process_bus_message(core, bus, {"type": "chat.user", "text": "Привет, вопрос", "rid": "r-err"})
    asst_err = [m for m in sent if m.get("type") == "chat.assistant"][-1]
    assert asst_err["ok"] is False
    assert core._memory.get_history("sess-clean") == []

    # Отмена не попадает в SQLite-память
    core._do_chat = lambda *a, **kw: {"role": "assistant", "content": "Генерация остановлена пользователем.", "cancelled": True}  # type: ignore[method-assign]
    _process_bus_message(core, bus, {"type": "chat.user", "text": "Отменённый вопрос", "rid": "r-can"})
    assert core._memory.get_history("sess-clean") == []

    # chat.regen с [ОШИБКА] тоже ставит ok=False и не пишет мусор в память
    core._do_chat = lambda *a, **kw: {"role": "assistant", "content": "[ОШИБКА] Сбой генерации", "ok": False}  # type: ignore[method-assign]
    _process_bus_message(core, bus, {"type": "chat.regen", "text": "Повтор", "variant": 2, "rid": "reg-err"})
    reg_err = [m for m in sent if m.get("type") == "chat.assistant"][-1]
    assert reg_err["ok"] is False
    assert core._memory.get_history("sess-clean") == []
    core._memory.close()


def test_model_switch_auto_and_session_lifecycle_and_profile_reset(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, cfgmod = _make_stub_core(tmp_path, monkeypatch)
    sent: list[dict] = []

    class _Bus:
        def send(self, m):
            sent.append(m)

    bus = _Bus()
    cfgmod.save({"brains": {"local": {"model": "qwen3:8b", "preferred_model": "qwen3:8b"}}})
    core.reload_runtime_config = lambda: None  # type: ignore[method-assign]

    # Выбор "auto" из chat_model_cb шлёт model="", это сбрасывает модель в "auto"
    _process_bus_message(core, bus, {"type": "chat.model_switch", "model": ""})
    saved_cfg = cfgmod.load()
    assert saved_cfg["brains"]["local"]["preferred_model"] == "auto"
    assert saved_cfg["brains"]["local"]["model"] == "auto"

    # chat.new_session с явным session устанавливает именно его
    _process_bus_message(core, bus, {"type": "chat.new_session", "session": "web-sid-42"})
    assert core._memory.session == "web-sid-42"

    # Удаление текущей активной сессии переводит на новый id, а не оставляет удалённый id
    core._memory.add("user", "временно")
    _process_bus_message(core, bus, {"type": "memory.session.delete", "session": "web-sid-42"})
    assert core._memory.session != "web-sid-42"

    # memory.clear также создаёт свежий id сессии
    sid_before_clear = core._memory.session
    _process_bus_message(core, bus, {"type": "memory.clear"})
    assert core._memory.session != sid_before_clear

    # mind_pro.action unlimited_toggle тоже шлёт core.info для синхронизации UI
    sent.clear()
    core._config["brains"]["unlimited_heavy_mode"] = True
    _process_bus_message(core, bus, {"type": "mind_pro.action", "action": "unlimited_toggle", "unlimited": True})
    assert any(m.get("type") == "core.info" for m in sent)

    # _reopen_stores при смене профиля создаёт новую сессию нового профиля
    sid_default = core._memory.session
    core._reopen_stores("bob")
    assert core._memory.profile == "bob"
    assert core._memory.session != sid_default
    core._memory.close()


def test_regen_uses_context_compressor_and_mind_and_persona(tmp_path, monkeypatch):
    from noah.context_manager import ContextCompressor
    from noah.core import _process_bus_message

    core, _ = _make_stub_core(tmp_path, monkeypatch)
    core._config["brains"]["local"]["num_ctx"] = 1024
    core._context_compressor = ContextCompressor(keep_recent=2)
    core._mind_context = lambda q: f"ФАКТ_ИЗ_ПАМЯТИ для {q}"  # type: ignore[assignment]
    core._memory.session = "sess-ctx"
    for i in range(6):
        core._memory.add("user", f"Старое сообщение {i} " + ("текст " * 120))
        core._memory.add("assistant", f"Старый ответ {i} " + ("детали " * 120), brain="main")

    captured: list[list[dict]] = []
    core._do_chat = lambda msgs, **_kw: captured.append(list(msgs)) or {"role": "assistant", "content": "Новый вариант ответа."}  # type: ignore[method-assign]

    sent: list[dict] = []

    class _Bus:
        def send(self, m):
            sent.append(m)

    _process_bus_message(core, _Bus(), {
        "type": "chat.regen",
        "text": "Итоговый вопрос",
        "previous_answers": ["Предыдущий вариант"],
        "variant": 2,
        "rid": "reg-ctx",
    })
    assert captured
    sys_contents = "\n".join(str(m.get("content", "")) for m in captured[0] if m.get("role") == "system")
    assert "Предыдущий вариант" in captured[0][0]["content"]
    assert "ФАКТ_ИЗ_ПАМЯТИ" in sys_contents
    # С учётом num_ctx=4096 (default) ContextCompressor сжал историю
    assert len(captured[0]) < 14
    core._memory.close()


def test_brains_streaming_and_switchyard_and_tool_loop_delta_reset(tmp_path, monkeypatch):
    from noah.brains import Router
    from noah.brains.llamacpp import LlamaCppProvider
    from noah.brains.ollama_local import FallbackNeeded, OllamaProvider
    from noah.context_manager import ContextCompressor

    # 1. ContextCompressor экстремальное сжатие убирает лишнюю сводку old_part
    comp = ContextCompressor(keep_recent=2)
    huge_msgs = [
        {"role": "system", "content": "Системный промпт."},
        {"role": "user", "content": "Старый вопрос " + ("слова " * 300)},
        {"role": "assistant", "content": "Старый ответ " + ("текст " * 300)},
        {"role": "user", "content": "Текущий огромный запрос " + ("задача " * 400)},
    ]
    out_msgs, stats = comp.prepare(huge_msgs, num_ctx=1024, num_predict=256, query="Текущий")
    assert stats["compressed"] is True
    assert out_msgs[-1]["role"] == "user"

    # 2. OllamaProvider._post_stream при HTTP 400 с tools повторяет без tools
    import noah.brains.ollama_local as ol_mod

    calls_pl: list[dict] = []

    class _Resp:
        def __init__(self, status_code, text="", lines=None):
            self.status_code = status_code
            self.text = text
            self._lines = lines or []

        def iter_lines(self):
            return iter(self._lines)

        def close(self):
            pass

    def _fake_post(url, json=None, **_kw):
        calls_pl.append(dict(json or {}))
        if len(calls_pl) == 1:
            return _Resp(400, text="model does not support tools")
        return _Resp(200, lines=[
            '{"message":{"content":"Привет!"},"done":true,"done_reason":"stop"}'.encode("utf-8")
        ])

    monkeypatch.setattr(ol_mod, "requests", SimpleNamespace(
        post=_fake_post,
        exceptions=SimpleNamespace(ConnectionError=ConnectionError, Timeout=TimeoutError),
    ))
    ol = OllamaProvider("http://127.0.0.1:11434", "tiny-model")
    ol._resolved_model = "tiny-model"
    deltas: list[str | None] = []
    txt, tcs = ol.chat(
        [{"role": "user", "content": "Привет"}],
        tools=[{"type": "function", "function": {"name": "get_weather"}}],
        on_delta=lambda d: deltas.append(d),
    )
    assert txt == "Привет!" and tcs == []
    assert len(calls_pl) == 2
    assert "tools" in calls_pl[0] and "tools" not in calls_pl[1]
    assert ol._tools_ok is False

    # 3. OllamaProvider.chat не повторяет non-stream при ошибке переполнения контекста из стрима
    ol2 = OllamaProvider("http://127.0.0.1:11434", "tiny-model")
    ol2._resolved_model = "tiny-model"
    non_stream_called = []
    monkeypatch.setattr(ol2, "_post_stream", lambda *a, **k: (_ for _ in ()).throw(
        FallbackNeeded("Контекст переполнен — автопродолжение не удалось.")
    ))
    monkeypatch.setattr(ol2, "_post", lambda *a, **k: non_stream_called.append(1))
    try:
        ol2.chat([{"role": "user", "content": "x"}], tools=None, on_delta=lambda _: None)
        assert False, "expected FallbackNeeded"
    except FallbackNeeded as exc:
        assert "переполнен" in str(exc)
    assert non_stream_called == []

    # 4. LlamaCppProvider._stream_chat сбрасывает прежний текст через on_delta(None) при tool_calls
    import noah.brains.llamacpp as lc_mod

    sse_lines = [
        'data: {"choices":[{"delta":{"content":"Сейчас проверю..."}}]}'.encode("utf-8"),
        b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1","function":{"name":"get_weather","arguments":"{\\"city\\":\\"Moscow\\"}"}}]}}]}',
        b'data: [DONE]',
    ]

    class _LcResp:
        status_code = 200
        encoding = "utf-8"

        def iter_lines(self, decode_unicode=False):
            return iter(sse_lines)

        def close(self):
            pass

    monkeypatch.setattr(lc_mod, "requests", SimpleNamespace(
        post=lambda *a, **k: _LcResp(),
        exceptions=SimpleNamespace(RequestException=OSError),
    ))
    lc = LlamaCppProvider(base_url="http://127.0.0.1:8080/v1", model="qwen3.gguf")
    lc_deltas: list[str | None] = []
    _txt_lc, tcs_lc = lc.chat(
        [{"role": "user", "content": "погода"}],
        tools=[{"type": "function", "function": {"name": "get_weather"}}],
        on_delta=lambda c: lc_deltas.append(c),
    )
    assert lc_deltas == ["Сейчас проверю...", None]
    assert tcs_lc and tcs_lc[0]["name"] == "get_weather"

    # 5. Router.chat при Switchyard-эскалации пробрасывает cancel_event и temperature в cloud.chat
    router = Router({"local": {"enabled": False}, "cloud": {"enabled": False}})
    cloud_kwargs: list[dict] = []
    eff_prov = SimpleNamespace(
        label=lambda: "local",
        model="small",
        chat=lambda msgs, tools, **kw: ("возможно", [], ),
    )
    cap_prov = SimpleNamespace(
        label=lambda: "cloud",
        model="big",
        chat=lambda msgs, tools, cancel_event=None, temperature=None: cloud_kwargs.append(
            {"cancel_event": cancel_event, "temperature": temperature}
        ) or ("Уверенный ответ", []),
    )
    router.local = eff_prov  # type: ignore[assignment]
    router.cloud = cap_prov  # type: ignore[assignment]
    router.switchyard_cfg = {"enabled": True, "strategy": "stage_router", "confidence_threshold": 0.99}
    monkeypatch.setattr("noah.helix.switchyard.should_escalate_stage", lambda *a, **k: (True, 0.2))
    router._order = lambda *a, **k: [eff_prov]  # type: ignore[method-assign]
    router.switchyard_decide = lambda *a, **k: SimpleNamespace(tier="efficient", escalate_if_low_confidence=True)  # type: ignore[method-assign]
    ev_c = threading.Event()
    c_out, _, lbl = router.chat([{"role": "user", "content": "сложно"}], tools=None, cancel_event=ev_c, temperature=0.42)
    assert c_out == "Уверенный ответ"
    assert "escalated" in lbl
    assert cloud_kwargs == [{"cancel_event": ev_c, "temperature": 0.42}]

    # 6. _do_chat в tool-loop между раундами сбрасывает поток (reset=True) и отделяет [Прикреплённые файлы]
    core, _ = _make_stub_core(tmp_path, monkeypatch)
    core._tools_schema = [{"type": "function", "function": {"name": "ping_tool", "parameters": {}}}]
    core._action_execute = lambda name, args: "ok"
    bus_ev: list[dict] = []
    core._bus = SimpleNamespace(send=lambda m: bus_ev.append(m))
    seen_profiles: list[str] = []
    core._detect_task_profile = lambda q: seen_profiles.append(q) or "chat"  # type: ignore[method-assign]
    round_n = [0]

    def _tool_router_chat(messages=None, tools=None, role="main", on_delta=None, **_kw):
        round_n[0] += 1
        if round_n[0] == 1:
            if on_delta:
                on_delta("Прелюдия...")
            return ("", [{"id": "c1", "name": "ping_tool", "args": {}}], "local")
        if on_delta:
            on_delta("Финал.")
        return ("Финал.", [], "local")

    core._router = SimpleNamespace(routes=None, info=lambda: {"chat_model": "m"}, chat=_tool_router_chat)
    res_att = core._do_chat(
        [{"role": "user", "content": "скажи кратко\n\n[Прикреплённые файлы]\nкод на python class Foo bug error"}],
        has_attachments=True,
        bypass_cache=True,
    )
    assert res_att["content"] == "Финал."
    assert seen_profiles == ["скажи кратко"]
    resets = [m for m in bus_ev if m.get("type") == "chat.delta" and m.get("reset") is True]
    assert len(resets) >= 1
    core._memory.close()


def test_remote_ask_chat_error_propagation_and_session_new_sync(tmp_path, monkeypatch):
    import http.client
    import socket
    from noah.remote import RemoteServer

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()

    srv = RemoteServer(port=port, token="tok-dlg")
    srv.start()
    try:
        sent: list[dict] = []
        srv.state.bus.send = lambda m: sent.append(m) or True
        srv.state.bus._ws = object()  # type: ignore[attr-defined]

        # 1) ask_chat возвращает ok=False при ok=False / cancelled=True / [ОШИБКА]
        for rid_case, payload in (
            ("r-bad", {"type": "chat.assistant", "text": "Сбой", "ok": False, "rid": "r-bad"}),
            ("r-can", {"type": "chat.assistant", "text": "Отмена", "cancelled": True, "rid": "r-can"}),
            ("r-err", {"type": "chat.assistant", "text": "[ОШИБКА] тайм-аут", "ok": True, "rid": "r-err"}),
        ):
            holder: dict = {}

            def _run(rc=rid_case):
                holder["out"] = srv.state.ask_chat("тест", rc, session_id="sid-m")

            th = threading.Thread(target=_run, daemon=True)
            th.start()
            for _ in range(50):
                if rid_case in srv.state._pending:
                    break
                threading.Event().wait(0.02)
            srv.state._on_bus(payload)
            th.join(timeout=2.0)
            assert holder["out"]["ok"] is False

        # В последнем chat.user должен быть передан session="sid-m"
        user_pkts = [m for m in sent if m.get("type") == "chat.user"]
        assert user_pkts and user_pkts[-1].get("session") == "sid-m"

        # 2) POST /api/sessions {"action": "new"} передаёт созданный session в chat.new_session
        sent.clear()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request(
            "POST",
            "/api/sessions",
            body=json.dumps({"action": "new"}),
            headers={"X-Noah-Token": "tok-dlg", "Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        assert resp.status == 200 and data["ok"] is True
        new_msgs = [m for m in sent if m.get("type") == "chat.new_session"]
        assert new_msgs and new_msgs[-1].get("session") == data["session"]
    finally:
        srv.stop()


def test_panel_dialogue_rendering_anchor_and_stale_filtering(tmp_path):
    from PySide6.QtCore import QUrl as RealQUrl

    # Проверяем реальный QtCore QUrl.FullyEncoded до подмены PySide6
    assert RealQUrl("noah://open/C%3A%5Ca%2520b.txt").path(RealQUrl.FullyEncoded) == "/C%3A%5Ca%2520b.txt"

    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_panel_without_qt import stub_qt_panel

    with stub_qt_panel() as pmod:
        Panel = pmod.Panel

        # 1) _esc поддерживает пробел после языка и языки вроде c++
        html_code = Panel._esc("```python \nprint(1)\n```\n```c++\nint x=1;\n```")
        assert "<pre " in html_code
        assert "python" in html_code and "c++" in html_code
        assert "```" not in html_code

        # 2) _update_artifact_from_text не открывает артефакт на простом упоминании <html>
        class _FakeView:
            def __init__(self):
                self.html = ""
                self.plain = ""
                self.cleared = False

            def setHtml(self, h):
                self.html = h

            def setPlainText(self, t):
                self.plain = t

            def clear(self):
                self.cleared = True

        class _FakePanelWidget:
            def __init__(self):
                self.visible = False

            def setVisible(self, v):
                self.visible = bool(v)

        stub = Panel.__new__(Panel)
        stub.artifact_view = _FakeView()
        stub._aurora_artifact_empty = None
        stub.artifact_panel = _FakePanelWidget()
        stub._last_artifact_raw = ""

        stub._update_artifact_from_text("Тег <html> открывает документ, а <svg> рисует графику.")
        assert stub.artifact_panel.visible is False
        stub._update_artifact_from_text("```html \n<div>Hi</div>\n```")
        assert stub.artifact_panel.visible is True and stub.artifact_view.plain == "<div>Hi</div>"
        stub._update_artifact_from_text("```html\n<html><body>Hi</body></html>\n```")
        assert stub.artifact_view.html == "<html><body>Hi</body></html>"

        # 3) _on_chat_anchor_clicked не портит имена файлов с %20 через двойной unquote
        opened_paths: list[str] = []
        from noah.ui import panel_chat_render_mixin as conversation_mod
        old_open = conversation_mod.QDesktopServices.openUrl
        old_qurl = conversation_mod.QUrl
        try:
            conversation_mod.QUrl = RealQUrl
            conversation_mod.QDesktopServices.openUrl = staticmethod(lambda q: opened_paths.append(q.toLocalFile()))
            pct_file = tmp_path / "a%20b.txt"
            pct_file.write_text("ok", encoding="utf-8")
            from urllib.parse import quote
            u = RealQUrl(f"noah://open/{quote(str(pct_file), safe='')}")
            stub._on_chat_anchor_clicked(u)
            assert len(opened_paths) == 1 and Path(opened_paths[0]).name == "a%20b.txt"
        finally:
            conversation_mod.QDesktopServices.openUrl = old_open
            conversation_mod.QUrl = old_qurl

        # 4) _on_bus фильтрует устаревший ответ при переключённом диалоге или сброшенном rid
        class _FakeCombo:
            def __init__(self):
                self._items: list[str] = []
                self._cur = ""

            def blockSignals(self, _b):
                pass

            def clear(self):
                self._items.clear()
                self._cur = ""

            def addItem(self, x):
                self._items.append(x)
                if not self._cur:
                    self._cur = x

            def addItems(self, xs):
                for x in xs:
                    self.addItem(x)

            def currentText(self):
                return self._cur

            def findText(self, x):
                return self._items.index(x) if x in self._items else -1

            def setCurrentIndex(self, idx):
                if 0 <= idx < len(self._items):
                    self._cur = self._items[idx]

            def setCurrentText(self, val):
                if val in self._items:
                    self._cur = val

            def count(self):
                return len(self._items)

        class _FakeCheck:
            def __init__(self):
                self._checked = False

            def blockSignals(self, _b):
                pass

            def setChecked(self, v):
                self._checked = bool(v)

            def isChecked(self):
                return self._checked

        stub.cfg = {"voice": {"engine": "off"}}
        stub.bus = SimpleNamespace(send=lambda *_a, **_k: None)
        stub.speaker = None
        stub.avatar = None
        stub._sessions_refresh = SimpleNamespace(start=lambda: None)
        stub._set_status = lambda *a, **k: None
        stub._set_chat_followups = lambda *a, **k: None
        stub._apply_mood_state = lambda *a, **k: None
        stub._append_bubble = lambda *a, **k: stub._appended.append((a, k))
        stub._appended = []
        stub._bubbles = []
        stub._chat_records = []
        stub._expanded_traces = set()
        stub._stream_text = None
        stub._await_stream = True
        stub._voice_stream_active = False
        stub._voice_stream_pos = 0
        stub._voice_stream_spoken = False
        stub._flush_pending = False
        stub._current_session = "sess-current"
        stub._active_chat_rid = "ui-200"
        stub._seen_chat_rids = []
        stub._regen_answers = []

        # Ответ от старой сессии игнорируется (даже если rid совпал с ожидаемым)
        stub._active_chat_rid = "ui-199"
        stub._on_bus({"type": "chat.assistant", "text": "чужой ответ", "rid": "ui-199", "session": "sess-old"})
        assert stub._appended == []
        # Ответ от сброшенного/старого ui-rid игнорируется
        stub._active_chat_rid = "ui-200"
        stub._on_bus({"type": "chat.assistant", "text": "старый rid", "rid": "ui-100", "session": "sess-current"})
        assert stub._appended == []
        # Актуальный ответ принимается
        stub._on_bus({"type": "chat.assistant", "text": "свой ответ", "rid": "ui-200", "session": "sess-current"})
        assert len(stub._appended) == 1
        assert stub._regen_answers == ["свой ответ"]

        # Ответ с ok=False не перезаписывает _regen_answers и не открывает артефакт
        stub.artifact_panel.visible = False
        stub._active_chat_rid = "ui-201"
        stub._on_bus({
            "type": "chat.assistant",
            "text": "```html\n<html><body>Err</body></html>\n```",
            "ok": False,
            "rid": "ui-201",
            "session": "sess-current",
        })
        assert stub._regen_answers == ["свой ответ"]
        assert stub.artifact_panel.visible is False

        # 5) core.info синхронизирует список моделей и чекбоксы безлимита
        stub.cb_model = _FakeCombo()
        stub.cb_model.addItems(["auto", "qwen3:8b", "llama3:8b"])
        stub.cb_model.setCurrentText("qwen3:8b")
        stub.chat_model_cb = _FakeCombo()
        stub.chat_model_cb.addItem("auto")
        stub.chat_unlimited_cb = _FakeCheck()
        stub.mp_unlimited = _FakeCheck()
        stub.brain_label = SimpleNamespace(setText=lambda *a: None)
        stub.status_label = SimpleNamespace(text=lambda: "Готов")
        stub._set_profile = lambda *a, **k: None
        stub._maybe_ask_profile = lambda *a, **k: None
        stub._maybe_offer_wizard = lambda *a, **k: None

        stub._on_bus({
            "type": "core.info",
            "models": ["auto", "qwen3:8b", "llama3:8b"],
            "local_model": "llama3:8b",
            "route_mode": "local_first",
            "unlimited_heavy_mode": True,
        })
        # Runtime chat model updates must not replace the Settings selection.
        assert stub.cb_model.currentText() == "qwen3:8b"
        assert stub.chat_model_cb.count() == 3
        assert stub.chat_model_cb.currentText() == "llama3:8b"
        assert stub.chat_unlimited_cb.isChecked() is True
        assert stub.mp_unlimited.isChecked() is True

        # _on_mp_unlimited_toggled синхронизирует chat_unlimited_cb обратно
        mp_sent: list[dict] = []
        stub.bus = SimpleNamespace(send=lambda m: mp_sent.append(m))
        stub._on_mp_unlimited_toggled(False)
        assert stub.chat_unlimited_cb.isChecked() is False
        assert mp_sent and mp_sent[-1]["action"] == "unlimited_toggle" and mp_sent[-1]["unlimited"] is False

        # 6) profile.changed очищает _current_session вместе с окном чата
        stub._current_session = "sess-old-profile"
        stub._profile_v = "alice"
        stub._profiles_known = ["default", "alice"]
        stub.chat_view = SimpleNamespace(clear=lambda: None)
        stub.cb_profile = _FakeCombo()
        stub.ed_user_name = SimpleNamespace(blockSignals=lambda *a: None, setText=lambda *a: None)
        stub.cmb_ui_lang = SimpleNamespace(findData=lambda *a: -1)
        stub.cmb_voice = _FakeCombo()
        stub.cmb_avatar_style = SimpleNamespace(findData=lambda *a: -1)
        stub.home_weather_city = SimpleNamespace(setText=lambda *a: None)
        stub._apply_ui_language = lambda *a: None
        stub._sync_avatar_preview = lambda *a: None
        stub._rebuild_avatar_gallery = lambda *a: None
        stub._update_avatar_lib_label = lambda *a: None
        stub._refresh_users = lambda *a: None
        old_cfg_load = pmod.cfgmod.load
        try:
            pmod.cfgmod.load = lambda: {"profiles": {"active": "alice", "data": {"alice": {}}}}
            stub._on_bus({"type": "profile.changed", "profile": "alice", "known": ["default", "alice"]})
        finally:
            pmod.cfgmod.load = old_cfg_load
        assert stub._current_session == ""

        # 7) chat.delta от чужой сессии или устаревшего ui-rid игнорируется
        stub._current_session = "sess-cur"
        stub._active_chat_rid = "ui-900"
        stub._await_stream = True
        stub._stream_text = ""
        stub._flush_pending = False
        stub._on_bus({"type": "chat.delta", "text": "чужое ", "session": "sess-other", "rid": "ui-900"})
        stub._on_bus({"type": "chat.delta", "text": "старое ", "session": "sess-cur", "rid": "ui-111"})
        stub._on_bus({"type": "chat.delta", "text": "актуально", "session": "sess-cur", "rid": "ui-900"})
        assert stub._stream_text == "актуально"


def test_answer_cache_isolation_and_invalidation(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, cfgmod = _make_stub_core(tmp_path, monkeypatch)
    core._chat_lock = threading.Lock()
    core.reload_runtime_config = lambda: None  # type: ignore[method-assign]
    model_name = ["model-a"]
    calls: list[str] = []

    def _chat(messages=None, tools=None, role="main", **_kw):
        calls.append(model_name[0])
        return (f"Ответ-{model_name[0]}-{len(calls)}", [], "local")

    core._router = SimpleNamespace(
        routes=None,
        info=lambda: {"chat_model": model_name[0], "local_model": model_name[0]},
        chat=_chat,
    )

    # Длинные (>200 символов) запросы с одинаковым началом не должны сталкиваться в кеше
    prefix = "Разбери очень подробно ситуацию: " * 8
    r1 = core._do_chat([{"role": "user", "content": prefix + "вариант альфа"}])
    r2 = core._do_chat([{"role": "user", "content": prefix + "вариант бета"}])
    assert r1["content"] != r2["content"]
    assert len(calls) == 2

    # Контекстно-зависимый запрос после разного предыдущего ответа не берет чужой кэш
    r_ctx1 = core._do_chat([
        {"role": "assistant", "content": "Мы говорили о Python."},
        {"role": "user", "content": "Расскажи подробнее"},
    ])
    r_ctx2 = core._do_chat([
        {"role": "assistant", "content": "Мы говорили о SQL."},
        {"role": "user", "content": "Расскажи подробнее"},
    ])
    assert r_ctx1["content"] != r_ctx2["content"]

    # Смена модели (chat.model_switch) сбрасывает кеш и ключ учитывает модель
    r_same = core._do_chat([{"role": "user", "content": "Что такое REST API простыми словами?"}])
    assert len(calls) == 5
    r_cached = core._do_chat([{"role": "user", "content": "Что такое REST API простыми словами?"}])
    assert r_cached["content"] == r_same["content"] and len(calls) == 5

    class _Bus:
        def send(self, _m):
            pass

    model_name[0] = "model-b"
    _process_bus_message(core, _Bus(), {"type": "chat.model_switch", "model": "model-b"})
    assert core._answer_cache == {}
    r_new_m = core._do_chat([{"role": "user", "content": "Что такое REST API простыми словами?"}])
    assert r_new_m["content"] != r_same["content"] and len(calls) == 6
    core._memory.close()


def test_answer_cache_ttl_eviction_and_clock_injection(monkeypatch):
    import noah.core as core_mod
    from noah.core import NoahCore

    now = [100.0]
    monkeypatch.setattr(core_mod, "time", SimpleNamespace(time=lambda: now[0]))

    class _SmallCacheCore(NoahCore):
        _ANSWER_CACHE_MAX = 2
        _ANSWER_CACHE_TTL = 30

    core = _SmallCacheCore.__new__(_SmallCacheCore)
    core._answer_cache = {}

    core._answer_cache_put("oldest", "A")
    now[0] += 1
    core._answer_cache_put("middle", "B")
    now[0] += 1
    core._answer_cache_put("newest", "C")
    assert set(core._answer_cache) == {"middle", "newest"}

    now[0] += 30
    assert core._answer_cache_get("middle") is None
    assert core._answer_cache_get("newest") == "C"
    core._clear_answer_cache()
    assert core._answer_cache == {}


def test_concurrent_chat_user_lock_and_delta_tagging(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, _ = _make_stub_core(tmp_path, monkeypatch)
    core._chat_lock = threading.Lock()
    sent: list[dict] = []
    send_lock = threading.Lock()

    class _Bus:
        def send(self, m):
            with send_lock:
                sent.append(m)

    bus = _Bus()
    core._bus = bus

    overlap_detected = []
    in_flight = [0]
    in_flight_lock = threading.Lock()
    entered_first = threading.Event()
    release_first = threading.Event()

    def _chat_fn(messages=None, tools=None, role="main", on_delta=None, **_kw):
        with in_flight_lock:
            in_flight[0] += 1
            if in_flight[0] > 1:
                overlap_detected.append(True)
        try:
            u = [m["content"] for m in (messages or []) if m.get("role") == "user"][-1]
            if "первый" in u:
                entered_first.set()
                release_first.wait(timeout=2.0)
            if on_delta:
                on_delta(f"часть:{u}")
            return (f"готово:{u}", [], "local")
        finally:
            with in_flight_lock:
                in_flight[0] -= 1

    core._router = SimpleNamespace(routes=None, info=lambda: {"chat_model": "m"}, chat=_chat_fn)

    t1 = threading.Thread(
        target=_process_bus_message,
        args=(core, bus, {"type": "chat.user", "text": "первый запрос длинный", "rid": "ui-1", "session": "s-one"}),
    )
    t1.start()
    assert entered_first.wait(timeout=2.0)

    # Второй запрос приходит, пока первый ещё работает — он ждёт _chat_lock и не ломает первый
    t2 = threading.Thread(
        target=_process_bus_message,
        args=(core, bus, {"type": "chat.user", "text": "второй запрос длинный", "rid": "ui-2", "session": "s-two"}),
    )
    t2.start()
    threading.Event().wait(0.05)
    release_first.set()
    t1.join(timeout=3.0)
    t2.join(timeout=3.0)

    assert overlap_detected == []
    assert core._memory.pinned is None
    assert [m["content"] for m in core._memory.get_history("s-one")] == [
        "первый запрос длинный", "готово:первый запрос длинный"
    ]
    assert [m["content"] for m in core._memory.get_history("s-two")] == [
        "второй запрос длинный", "готово:второй запрос длинный"
    ]
    deltas = [m for m in sent if m.get("type") == "chat.delta"]
    assert any(d.get("rid") == "ui-1" and d.get("session") == "s-one" for d in deltas)
    assert any(d.get("rid") == "ui-2" and d.get("session") == "s-two" for d in deltas)
    core._memory.close()


def test_all_query_types_language_code_cjk_quick_reply_and_tool_limit(tmp_path, monkeypatch):
    """Регрессия по типам диалоговых запросов: код, латиница, CJK, _quick_reply в диалоге,
    бинарные вложения, изоляция гостей на оффлайн-командах, пустые/multimodal запросы, 3+ шага tools."""
    import noah.core as core_mod
    from noah.core import NoahCore, _needs_russian_retry, _quick_reply
    from noah.memory import Memory

    # 1) _needs_russian_retry: код в fenced-блоках, вопросы на английском и явный CJK не портятся
    code_reply = "Код:\n```python\ndef quicksort(arr):\n    return sorted(arr)\n```"
    assert _needs_russian_retry(code_reply, "напиши функцию quicksort на python", "ru") is False
    assert _needs_russian_retry(
        "TCP uses a three-way handshake: SYN, SYN-ACK, and ACK.",
        "How does TCP handshake work?",
        "ru",
    ) is False
    assert _needs_russian_retry("Guten Tag! Das ist die Antwort.", "переведи на немецкий: добрый день", "ru") is False
    assert _needs_russian_retry("你好！", "переведи на китайский слово привет", "ru") is False
    assert _needs_russian_retry("这是一个错误的中文回复。", "какая сегодня погода", "ru") is True

    # Legacy core-level patch seams still feed the extracted implementation.
    class _AlwaysCjk:
        def search(self, _text):
            return True

    with monkeypatch.context() as patch:
        patch.setattr(core_mod, "_CJK_RE_CORE", _AlwaysCjk())
        patch.setattr(core_mod, "_user_asked_cjk", lambda _text: True)
        assert _needs_russian_retry(
            "A sufficiently long English answer with many letters.",
            "какой-то русский вопрос",
            "ru",
        ) is False

    # 2) _quick_reply: "привет, Ной" срабатывает; "да"/"нет"/"ок" после реплики ассистента не заглушаются
    assert _quick_reply("привет ной") is not None
    assert _quick_reply("да", has_prev_assistant=False) == "Понял."
    assert _quick_reply("да", has_prev_assistant=True) is None
    assert _quick_reply("нет", has_prev_assistant=True) is None
    assert _quick_reply("хорошо", has_prev_assistant=True) is None

    # 3) _do_chat и handle_message на реальном NoahCore-экземпляре
    core = NoahCore.__new__(NoahCore)
    core._stopped = False
    core._profile = "default"
    core._config = {
        "ui": {"language": "ru"},
        "memory": {"context_messages": 10},
        "brains": {"local": {"fast": True, "num_ctx": 4096}, "unlimited_heavy_mode": False},
        "profiles": {"data": {"default": {"name": "Владелец"}}},
        "helix": {"trace_enabled": False, "guardrails_mode": "off"},
    }
    core._memory = Memory(tmp_path / "mem.db", profile="default")
    core._bus = None
    core._mind = None
    core._skills = None
    core._personal = None
    core._scoped_mem = None
    core._context_compressor = None
    core._agent_pool = None
    core._home_widgets_dir = tmp_path
    core._journal_file = None
    core._chat_cancel_event = threading.Event()
    core._ui_bus_seen = False
    core._confirm_timeout_s = 0.2
    core._answer_cache = {}
    core._action_execute = lambda name, args: f"ok:{name}"
    core._tools_schema = [
        {"type": "function", "function": {"name": f"tool_{i}", "parameters": {}}}
        for i in range(26)
    ]

    llm_calls: list[dict] = []

    def _mock_chat(messages, tools=None, role="main", on_delta=None, **kw):
        llm_calls.append({"messages": list(messages), "tools": tools})
        last_u = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        if "китайск" in str(last_u).lower():
            return ("你好世界", [], "local")
        if "пустой-сбой" in str(last_u).lower():
            return ("", [], "local")
        if "цепочка-инструментов" in str(last_u).lower():
            if tools is not None:
                return ("", [{"id": f"c{len(llm_calls)}", "name": "tool_0", "args": {}}], "local")
            return ("Итог по всем 3 шагам инструментов готов.", [], "local")
        return ("Ответ модели на запрос.", [], "local")

    core._router = SimpleNamespace(routes=None, info=lambda: {"chat_model": "m"}, chat=_mock_chat)

    # 3a) CJK сохраняется при явном запросе китайского
    r_cjk = core._do_chat([{"role": "user", "content": "переведи на китайский слово привет"}])
    assert "你好世界" in r_cjk["content"]

    # 3b) В середине диалога "да" доходит до LLM (не перехватывается _quick_reply)
    calls_before = len(llm_calls)
    r_yes = core._do_chat([
        {"role": "user", "content": "помоги"},
        {"role": "assistant", "content": "Создать файл config.yaml?"},
        {"role": "user", "content": "да"},
    ])
    assert len(llm_calls) == calls_before + 1 and r_yes["content"] == "Ответ модели на запрос."

    # 3c) Гость (unverified) НЕ может запускать оффлайн-команды ("список секретов" / "vault list")
    r_guest = core._do_chat(
        [{"role": "user", "content": "список секретов"}],
        scope_tier="unverified",
        scope_profile="guest_anon",
    )
    assert "Среды сейфа" not in r_guest["content"] and r_guest["content"] == "Ответ модели на запрос."

    # 3d) Лимит 3 кругов safe-инструментов делает финальный синтез вместо ложного "требуется подтверждение"
    r_tools = core._do_chat([{"role": "user", "content": "цепочка-инструментов"}])
    assert "требуется подтверждение" not in r_tools["content"].lower()
    assert "Итог по всем 3 шагам" in r_tools["content"]

    # 3e) Пустой ответ модели -> ok=False и понятное сообщение
    r_empty_model = core._do_chat([{"role": "user", "content": "пустой-сбой"}])
    assert r_empty_model.get("ok") is False and r_empty_model["content"]

    # 3f) Пустое сообщение пользователя -> ok=False и ничего не пишется в Memory
    r_blank = core.handle_message({"type": "chat", "content": "   "})
    assert r_blank.get("ok") is False
    assert core._memory.context(limit=20) == []

    # 3g) Мультимодальный list content в handle_message и Memory.add(None / list)
    r_mm = core.handle_message({
        "type": "chat",
        "content": [{"type": "text", "text": "Привет из мультимодального блока"}],
    })
    assert r_mm["content"] == "Ответ модели на запрос."
    core._memory.add("user", None)  # type: ignore[arg-type]
    core._memory.add("user", [{"type": "text", "text": "блок памяти"}])  # type: ignore[arg-type]

    # 3h) Бинарный файл с неизвестным расширением < 512KB не декодируется как latin-1 мусор
    bin_path = tmp_path / "payload.bin"
    bin_path.write_bytes(b"\x7fELF\x00\x01\x02\xff\xfe\xfd" * 20)
    att_txt, att_lbl = core._extract_attachments_context([{"path": str(bin_path), "name": "payload.bin"}])
    assert "payload.bin" in att_lbl
    assert "Вложен бинарный файл" in att_txt

    # 3i) Вложение с вопросом "мои проекты" не проваливается в заглушку без чтения вложений
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("Содержимое секретного документа 42", encoding="utf-8")
    core._personal = SimpleNamespace(
        projects_list=lambda profile="default": [],
        prefs_context_block=lambda profile="default": "",
    )
    r_att = core.handle_message({
        "type": "chat",
        "content": "мои проекты",
        "attachments": [{"path": str(txt_file), "name": "notes.txt"}],
    })
    assert r_att["content"] == "Ответ модели на запрос."
    core._memory.close()
    assert hasattr(core_mod, "_user_asked_cjk")


def test_chat_language_policy_uses_legacy_core_monkeypatch_seams(tmp_path, monkeypatch):
    import noah.core as core_mod

    core, _cfgmod = _make_stub_core(tmp_path, monkeypatch)
    core._config.setdefault("helix", {})["trace_enabled"] = False
    calls = {"retry": [], "asked_cjk": []}

    class _AlwaysCjk:
        def search(self, _text):
            return True

        def sub(self, _pattern, _text):
            return ""

    def _retry(reply, user_text, want_lang):
        calls["retry"].append((reply, user_text, want_lang))
        return False

    def _asked_cjk(user_text):
        calls["asked_cjk"].append(user_text)
        return False

    with monkeypatch.context() as patch:
        patch.setattr(core_mod, "_needs_russian_retry", _retry)
        patch.setattr(core_mod, "_user_asked_cjk", _asked_cjk)
        patch.setattr(core_mod, "_CJK_RE_CORE", _AlwaysCjk())
        result = core._do_chat(
            [{"role": "user", "content": "Проверь точки подмены языковой защиты"}],
            scope_profile="guest",
            scope_tier="verified",
            bypass_cache=True,
        )

    assert result["content"] == "Готов помочь — уточните запрос по-русски."
    assert calls["retry"] == [("ok", "проверь точки подмены языковой защиты", "ru")]
    assert calls["asked_cjk"] == ["проверь точки подмены языковой защиты"]
    core._memory.close()


def test_chat_error_recovery_uses_legacy_journal_hook_and_keeps_guardian_block(tmp_path, monkeypatch):
    import noah.core as core_mod
    import noah.supervisor as supervisor_mod

    core, _cfgmod = _make_stub_core(tmp_path, monkeypatch)
    # Isolate overflow handling from ambient guardian policy state. The
    # explicit guardian-block assertion below covers that path separately.
    monkeypatch.setattr(supervisor_mod, "find_whitelist_block_in_exception", lambda _exc: None)
    core._config.setdefault("helix", {})["trace_enabled"] = False
    core._journal_file = "journal.log"
    logged = []
    monkeypatch.setattr(
        core_mod,
        "journal_log",
        lambda *args, **kwargs: logged.append((args, kwargs)),
    )

    def _overflow(*_args, **_kwargs):
        raise RuntimeError("Контекст переполнен")

    core._router.chat = _overflow
    response = core._do_chat(
        [{"role": "user", "content": "Проверь отображение ошибки переполнения контекста"}],
        scope_profile="guest",
        scope_tier="verified",
        bypass_cache=True,
    )
    assert response["ok"] is False
    assert "num_ctx) = 4096" in response["content"]
    assert len(logged) == 1
    assert logged[0][0] == ("ядро", "error_router_chat")
    assert logged[0][1]["detail"].endswith("RuntimeError: Контекст переполнен")

    def _guardian_error(*_args, **_kwargs):
        raise RuntimeError("tool not in the guardian whitelist")

    core._router.chat = _guardian_error
    with monkeypatch.context() as patch:
        patch.setattr(
            supervisor_mod,
            "find_whitelist_block_in_exception",
            lambda _exc: "Заблокировано Надзирателем",
        )
        blocked = core._do_chat(
            [{"role": "user", "content": "Проверь границу политики Надзирателя"}],
            scope_profile="guest",
            scope_tier="verified",
            bypass_cache=True,
        )
    assert blocked == {"role": "assistant", "content": "Заблокировано Надзирателем"}
    assert len(logged) == 1
    core._memory.close()


def test_mind_preprocess_idea_id_and_ollama_json_tool_filter(tmp_path):
    """Проверка Mind preprocess выбора точного номера идеи и фильтра _json_tool_calls в Ollama."""
    from noah.mind import Mind
    from noah.brains.ollama_local import OllamaProvider

    m = Mind(tmp_path / "mind", cfg={})
    approved_ids: list[int] = []
    m.evolution.idea_approve = lambda num, by="пользователь": approved_ids.append(num) or {"status": "ok"}  # type: ignore[method-assign]
    out = m.preprocess("в 2 клика принять идею № 5")
    assert out and "№5" in out
    assert approved_ids == [5]

    # Пользовательский пример JSON с "name"+"parameters" не становится фейковым tool_call
    sample_json = '```json\n{"name": "user_profile", "parameters": {"age": 30}}\n```'
    txt_keep, tcs_keep = OllamaProvider._json_tool_calls(sample_json, allowed_names={"get_weather", "web_search"})
    assert txt_keep == sample_json and tcs_keep == []

    # При пустых allowed_names (tools=None) даже совпавший JSON остаётся текстом
    real_json = '{"name": "get_weather", "arguments": {"city": "Москва"}}'
    txt_notools, tcs_notools = OllamaProvider._json_tool_calls(real_json, allowed_names=set())
    assert txt_notools == real_json and tcs_notools == []

    # При наличии в allowed_names реальный JSON-вызов распознаётся
    txt_ok, tcs_ok = OllamaProvider._json_tool_calls(real_json, allowed_names={"get_weather"})
    assert txt_ok == "" and len(tcs_ok) == 1 and tcs_ok[0]["name"] == "get_weather"


def test_remote_openai_multimodal_and_sse_stream(monkeypatch):
    """/v1/chat/completions поддерживает list content (multimodal) и stream=True SSE."""
    import http.client
    import socket
    from noah.remote import RemoteServer

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()

    srv = RemoteServer(port=port, token="tok-oai")
    srv.start()
    try:
        from types import SimpleNamespace
        from noah.remote import _Handler

        def echo(messages, tools=None, on_delta=None, temperature=None):
            text = "echo:" + "\n".join(message["content"] for message in messages)
            if on_delta:
                on_delta(text)
            return text, []

        monkeypatch.setattr(_Handler, "_openai_local_alias", lambda self: SimpleNamespace(chat=echo))
        def reject_dialogue(*args):
            raise AssertionError("External API must not enter the dialogue bus")

        srv.state.ask_chat = reject_dialogue
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        body = {
            "model": "noah-local",
            "stream": True,
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": "Привет OpenAI"}]},
            ],
        }
        conn.request(
            "POST",
            "/v1/chat/completions",
            body=json.dumps(body),
            headers={"Authorization": "Bearer tok-oai", "Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        assert resp.status == 200
        assert "text/event-stream" in (resp.getheader("Content-Type") or "")
        raw = resp.read().decode("utf-8")
        conn.close()
        assert "echo:Привет OpenAI" in raw
        assert "data: [DONE]" in raw
    finally:
        srv.stop()


def test_round2_dialogue_providers_context_panel_regen_and_telegram(tmp_path, monkeypatch):
    """Round-2 диалоги: Ollama/OpenAI multimodal+None, orphan tool trim, chat.regen reset,
    Panel reset & ok=False/empty fallback, split_telegram_text + Gateway polling."""
    from pathlib import Path
    from types import SimpleNamespace
    import noah.core as core_mod
    from noah.actions.telegram import split_telegram_text
    from noah.brains.ollama_local import OllamaProvider
    from noah.brains.openai_cloud import OpenAICompatProvider
    from noah.context_manager import ContextBudget, ContextCompressor
    from noah.core import NoahCore
    from noah.gateway import GatewayRouter

    # 1) _personal_chat_fast: сложные инструкции с файлом НЕ перехватываются локально
    tmp_core = NoahCore.__new__(NoahCore)
    tmp_core._config = {}
    assert tmp_core._personal_chat_fast("открой файл report.txt и объясни ошибки") is None
    assert tmp_core._personal_chat_fast("найди файл app.py и исправь баг") is None

    # 2) OllamaProvider & OpenAICloudProvider: _convert_messages безопасно нормализует None/list
    msgs = [
        {"role": "system", "content": None},
        {"role": "user", "content": [{"type": "text", "text": "строка 1"}, {"type": "image_url", "url": "x"}]},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "name": "t", "args": {}}]},
        {"role": "tool", "tool_call_id": "c1", "content": [{"text": "ok"}]},
    ]
    op = OllamaProvider(base_url="http://127.0.0.1:11434", model="qwen3:8b", fast=True)
    conv_ol = op._convert_messages(msgs)
    assert conv_ol[0]["content"] == ""
    assert conv_ol[1]["content"] == "строка 1"
    assert conv_ol[2]["content"] == ""
    payload = op._build_payload(msgs, None, stream=False)
    assert "/no_think" in payload["messages"][0]["content"]

    cp = OpenAICompatProvider("openai", api_key="k", model="gpt-4o-mini")
    conv_oa = cp._convert_messages(msgs)
    assert conv_oa[0]["content"] == ""
    assert conv_oa[1]["content"] == "строка 1"
    assert conv_oa[2]["content"] == ""
    assert conv_oa[3]["content"] == "ok"

    # 3) ContextCompressor: при сдвиге recent_part не оставляет осиротевших tool-ходов
    cc = ContextCompressor(keep_recent=4)
    budget = ContextBudget(num_ctx=1024, reserve_output=512, tools_overhead=0)  # input_tokens = 512
    hist = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "x " * 300},
        {"role": "assistant", "content": "call fn", "tool_calls": [{"id": "tc1", "name": "fn", "args": {}}]},
        {"role": "tool", "tool_call_id": "tc1", "content": "res " * 300},
        {"role": "user", "content": "финальный короткий вопрос"},
    ]
    comp, _meta = cc.prepare_with_budget(hist, budget=budget, query="финальный короткий вопрос")
    assert comp[0]["role"] == "system"
    roles = [m.get("role") for m in comp]
    for i, r in enumerate(roles):
        if r == "tool":
            assert i > 0 and roles[i - 1] in ("assistant", "tool")
    assert comp[-1]["content"] == "финальный короткий вопрос"

    # 4) Panel._on_bus: reset=True очищает _stream_text, ok=False без текста показывает фолбэк
    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_panel_without_qt import stub_qt_panel
    with stub_qt_panel() as pmod:
        Panel = pmod.Panel
        p = Panel.__new__(Panel)
        p._seen_chat_rids = []
        p._current_session = "s1"
        p._active_chat_rid = "ui-1"
        p._await_stream = True
        p._stream_text = "старый черновик"
        p._voice_stream_active = False
        p._voice_stream_pos = 10
        p._voice_stream_spoken = True
        p._flush_pending = True
        p._last_user_prompt = "hi"
        p._regen_answers = []
        p._bubbles = []
        p._chat_records = []
        p.avatar = None
        p.speaker = SimpleNamespace(stop=lambda: None, say=lambda *a, **kw: None)
        p.cfg = {"voice": {"engine": "off"}}
        p._sessions_refresh = SimpleNamespace(start=lambda: None)
        p._set_status = lambda *a, **kw: None
        p._set_chat_followups = lambda *a, **kw: None
        p._update_artifact_from_text = lambda *a, **kw: None
        p._flush_chat = lambda: None
        p._pump_voice_stream = lambda: None
        appended = []
        p._append_bubble = lambda who, text, brain="", **kw: appended.append((who, text, brain))

        Panel._on_bus(p, {"type": "chat.delta", "rid": "ui-1", "session": "s1", "text": "", "reset": True})
        assert p._stream_text == ""
        assert p._voice_stream_pos == 0 and p._voice_stream_spoken is False

        Panel._on_bus(p, {"type": "chat.assistant", "rid": "ui-1", "session": "s1", "ok": False, "text": ""})
        assert appended and appended[-1][0] == "noah"
        assert "Не удалось" in appended[-1][1]

    # 5) chat.regen при ретрае посылает {"type": "chat.delta", "reset": True}
    from noah.memory import Memory
    core = NoahCore.__new__(NoahCore)
    core._stopped = False
    core._profile = "default"
    core._config = {"ui": {"language": "ru"}}
    core._agent_mode = False
    core._tools = None
    core._tools_schema = []
    core._memory = Memory(str(tmp_path / "regen_reset.db"))
    core._memory.session = "s1"
    core._memory.add("user", "объясни ошибку", session="s1")
    core._memory.add("assistant", "Дубль первого ответа.", session="s1")
    core._followups_for = lambda *a, **kw: []
    core._mood_payload = lambda: {}
    core._profile_user_name = lambda: ""
    core._personal_context_block = lambda *a, **kw: ""
    core._mind = None
    core._personal = None
    core._reminders = None
    core._chat_lock = core_mod.threading.Lock()
    core._cancel_event = core_mod.threading.Event()
    core._chat_cancel = core_mod.threading.Event()
    core._chat_cancel_event = core._chat_cancel
    core._chat_seq = 0
    core._answer_cache = {}
    calls = [0]

    def _retry_chat(messages=None, tools=None, role="main", on_delta=None, **_kw):
        calls[0] += 1
        if calls[0] == 1:
            if on_delta:
                on_delta("Дубль первого ответа.")
            return ("Дубль первого ответа.", [], "m1")
        if on_delta:
            on_delta("Совершенно новый вариант")
        return ("Совершенно новый вариант ответа готов.", [], "m1")

    core._router = SimpleNamespace(routes=None, chat=_retry_chat)
    sent_bus = []
    bus = SimpleNamespace(send=lambda m: sent_bus.append(dict(m)))
    core._bus = bus
    from noah.core import _process_bus_message
    _process_bus_message(core, bus, {
        "type": "chat.regen",
        "text": "объясни ошибку",
        "previous_answers": ["Дубль первого ответа."],
        "rid": "regen-1",
        "variant": 2,
    })
    reset_deltas = [m for m in sent_bus if m.get("type") == "chat.delta" and m.get("reset") is True]
    assert len(reset_deltas) >= 1 and reset_deltas[0].get("rid") == "regen-1", sent_bus
    core._memory.close()

    # 6) split_telegram_text: режет длинный текст <= 4000 и закрывает/открывает fenced code block ```python
    long_code = "```python\n" + "\n".join(f"print({i})  # line padding for chunking test" for i in range(250)) + "\n```"
    chunks = split_telegram_text(long_code, max_len=1200)
    assert len(chunks) >= 3
    assert all(len(c) <= 1200 for c in chunks)
    assert chunks[0].rstrip().endswith("```")
    assert chunks[1].startswith("```python\n")

    # GatewayRouter.poll_telegram_once отправляет все чанки длинного ответа вместо обрезки [:4000]
    import noah.actions.telegram as tg_mod
    sent_tg = []
    monkeypatch.setattr(tg_mod, "_cfg", lambda: {"token": "tok:123", "chat_id": "42", "base": "https://api.telegram.org", "timeout": 5})

    def _fake_tg_api(cfg, method, path, **kw):
        if "getUpdates" in path:
            return True, {"ok": True, "result": [{"update_id": 10, "message": {"from": {"id": 42}, "chat": {"id": 42}, "text": "расскажи длинно"}}]}
        sent_tg.append((kw.get("json") or {}).get("text", ""))
        return True, {"ok": True, "result": {}}

    monkeypatch.setattr(tg_mod, "_api", _fake_tg_api)
    gw = GatewayRouter(data_dir=tmp_path)
    fake_core = SimpleNamespace(handle_message=lambda req: {"content": ("длинная строка теста " * 320)})
    res_poll = gw.poll_telegram_once(core=fake_core, reply_back=True)
    assert res_poll["ok"] and len(sent_tg) >= 2
    assert all(len(x) <= 4000 for x in sent_tg)


