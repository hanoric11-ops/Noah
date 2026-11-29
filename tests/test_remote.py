"""Тесты пульта с телефона (t3code — интеграция «пульт с телефона»).

Проверяем локальный web-пульт:
- сервер стартует на заданном порту (0.0.0.0);
- токенная аутентификация (без токена — 401);
- /api/status, /api/actions;
- выполнение действия из registry (с подтверждением для confirm);
- чат через заглушку (ask_chat);
- честный отказ для confirm без confirmed.
"""
import json
import sys
import threading
import types
import urllib.request

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

from noah.remote import RemoteServer  # noqa: E402


def _get(url: str, token: str | None = None):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-Noah-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def _post(url: str, body: dict, token: str | None = None):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    if token:
        req.add_header("X-Noah-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def _start_server(port: int) -> tuple[RemoteServer, str]:
    srv = RemoteServer(port=port, token="test-token-123")
    out = srv.start()
    assert "Пульт запущен" in out or "не удалось" not in out
    return srv, "test-token-123"


def test_remote_start_and_status():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _get(f"http://127.0.0.1:{port}/api/status", tok)
        assert code == 200 and body["ok"] is True
        assert body["version"]
        assert "actions" in body
    finally:
        srv.stop()


def test_remote_token_required():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, _ = _start_server(port)
    try:
        code, body = _get(f"http://127.0.0.1:{port}/api/status")
        assert code == 401
        code, body = _get(f"http://127.0.0.1:{port}/api/status", "wrong-token")
        assert code == 401
        # главная страница без токена — тоже 401
        code, body = _get(f"http://127.0.0.1:{port}/")
        assert code == 401
    finally:
        srv.stop()


def test_remote_index_with_token():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/?token={tok}")
        with urllib.request.urlopen(req, timeout=5) as r:
            html = r.read().decode("utf-8")
        assert "Ассистент Ной" in html and tok in html
    finally:
        srv.stop()


def test_remote_actions_list():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _get(f"http://127.0.0.1:{port}/api/actions", tok)
        assert code == 200
        names = [a["name"] for a in body["actions"]]
        assert "sandbox_status" in names or "reminders_list" in names
    finally:
        srv.stop()


def test_remote_action_safe_runs():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _post(f"http://127.0.0.1:{port}/api/action",
                           {"name": "office", "args": {"action": "status"}}, tok)
        assert code == 200 and "Office-действия" in body["result"]
    finally:
        srv.stop()


def test_remote_confirm_needs_confirmed():
    """Confirm-действие без confirmed — честный отказ; с confirmed — выполнение."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        # без confirmed — отказ
        code, body = _post(f"http://127.0.0.1:{port}/api/action",
                           {"name": "sandbox_run", "args": {"command": []}}, tok)
        assert "подтверждения" in body["result"]
        # с confirmed — выполнение (пустая команда — честный пропуск от сами действия)
        code, body = _post(f"http://127.0.0.1:{port}/api/action",
                           {"name": "sandbox_run", "args": {"command": []},
                            "confirmed": True}, tok)
        assert "пустая команда" in body["result"]
    finally:
        srv.stop()


def test_remote_unknown_action():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _post(f"http://127.0.0.1:{port}/api/action",
                           {"name": "__no_such_action__", "args": {}}, tok)
        assert "Неизвестное действие" in body["result"]
    finally:
        srv.stop()


def test_remote_ask_chat_without_hub():
    """Без запущенного хаба — честный ответ (не зависает)."""
    import socket
    from noah.remote import _RemoteState

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        st = srv.state
        # укорачиваем ожидание для теста
        import noah.remote as remote_mod
        old = remote_mod.CHAT_WAIT_S
        remote_mod.CHAT_WAIT_S = 0.5
        try:
            r = st.ask_chat("привет", "r1")
            assert r["ok"] is False and "не ответил" in r["answer"]
        finally:
            remote_mod.CHAT_WAIT_S = old
    finally:
        srv.stop()


def test_remote_main_module_runs():
    """python -m noah.remote --help не падает (структура)."""
    import subprocess
    out = subprocess.run([sys.executable, "-m", "noah.remote", "--help"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr


def test_remote_hardware_adaptation():
    """/api/hardware — адаптация под железо (телефон → краткий режим)."""
    import socket
    from urllib.parse import quote
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile"
        code, body = _get(
            f"http://127.0.0.1:{port}/api/hardware?token={tok}&ua={quote(ua)}&width=390",
            tok)
        assert code == 200 and body["ok"] is True
        prof = body["profile"]
        assert prof["device"] == "phone"
        assert prof["concise"] is True
        assert prof["max_chars"] < 2000
        # десктоп → полный режим
        ua2 = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome"
        code, body = _get(
            f"http://127.0.0.1:{port}/api/hardware?token={tok}&ua={quote(ua2)}&width=1920",
            tok)
        assert body["profile"]["device"] == "desktop"
        assert body["profile"]["concise"] is False
    finally:
        srv.stop()


def test_remote_quick_commands():
    """/api/quick — быстрые команды ассистента."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _get(f"http://127.0.0.1:{port}/api/quick?token={tok}", tok)
        assert code == 200
        assert "напомнить" in body["quick"]
    finally:
        srv.stop()


def test_remote_shared_memory():
    """/api/memory — общая память (факты/размышления из data/mind)."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _get(f"http://127.0.0.1:{port}/api/memory?token={tok}", tok)
        assert code == 200 and body["ok"] is True
        assert "facts" in body["memory"] or "note" in body["memory"]
    finally:
        srv.stop()


def test_remote_usage_tracking():
    """/api/usage — привычки телефона → отчёт (в общую память)."""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        code, body = _post(f"http://127.0.0.1:{port}/api/usage",
                           {"kind": "chat", "detail": "погода"}, tok)
        assert code == 200
        # либо уже сброшен (ok), либо в буфере — честно
        assert body.get("ok") or "buffered" in body
    finally:
        srv.stop()


def test_remote_chat_channel_is_mobile():
    """Чат ассистента идёт с channel=mobile (ядро подставит краткий режим)."""
    from noah.remote import _RemoteState
    st = _RemoteState("ws://127.0.0.1:1", "t")
    sent = []
    st.bus.send = lambda msg: sent.append(msg) or True
    # ask_chat без хаба — но сообщение должно уйти с channel=mobile
    import noah.remote as remote_mod
    old = remote_mod.CHAT_WAIT_S
    remote_mod.CHAT_WAIT_S = 0.3
    try:
        st.ask_chat("привет", "r9")
    finally:
        remote_mod.CHAT_WAIT_S = old
    assert sent, "сообщение не ушло"
    assert sent[0].get("channel") == "mobile"


def test_adaptive_device_profile():
    """Профилировщик устройства (adaptive.py)."""
    from noah.remote.adaptive import device_profile
    assert device_profile("iPhone Mobile", 390)["device"] == "phone"
    assert device_profile("iPad", 800)["device"] == "tablet"
    assert device_profile("Windows Chrome", 1920)["device"] == "desktop"
    phone = device_profile("iPhone", 390)
    assert phone["concise"] and phone["voice"]
