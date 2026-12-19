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


def test_remote_personas_and_appgen_live_preview(tmp_path):
    """Веб-компаньон: /api/personas, /api/apps, /app/<slug>/ превью и Set-Cookie."""
    import socket
    from noah.actions import execute
    from noah.paths import set_data_dir_override
    from noah import personas as ps

    set_data_dir_override(str(tmp_path))
    ps.off()

    card_p = tmp_path / "card.json"
    card_p.write_text(json.dumps({"spec": "chara_card_v2", "data": {"name": "Мастер"}}), encoding="utf-8")
    ps.import_card(str(card_p))
    execute("appgen_generate", {"name": "PreviewApp", "description": "demo", "template": "landing"})

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
    try:
        # 1. Личности
        c1, p_data = _get(f"http://127.0.0.1:{port}/api/personas", tok)
        assert c1 == 200 and len(p_data["items"]) == 1
        slug = p_data["items"][0]["slug"]
        c2, p_set = _post(f"http://127.0.0.1:{port}/api/persona", {"action": "set", "slug": slug}, tok)
        assert c2 == 200 and p_set["ok"] is True and p_set["active"] == slug
        c3, p_off = _post(f"http://127.0.0.1:{port}/api/persona", {"action": "off"}, tok)
        assert c3 == 200 and p_off["active"] == ""

        # 2. Список приложений и live preview
        c4, apps_d = _get(f"http://127.0.0.1:{port}/api/apps", tok)
        assert c4 == 200 and any(a["slug"] == "previewapp" for a in apps_d["apps"])

        # Без токена и cookie -> 401
        c5, _ = _get(f"http://127.0.0.1:{port}/app/previewapp/index.html")
        assert c5 == 401

        # С токеном -> 200 + Set-Cookie; CSS по cookie -> 200
        req_idx = urllib.request.Request(f"http://127.0.0.1:{port}/app/previewapp/index.html?token={tok}")
        with urllib.request.urlopen(req_idx, timeout=5) as r:
            html = r.read().decode("utf-8")
            sc = r.headers.get("Set-Cookie", "")
        assert "PreviewApp" in html and f"noah_tok={tok}" in sc

        req_css = urllib.request.Request(f"http://127.0.0.1:{port}/app/previewapp/style.css")
        req_css.add_header("Cookie", f"noah_tok={tok}")
        with urllib.request.urlopen(req_css, timeout=5) as r2:
            css = r2.read().decode("utf-8")
        assert "--bg" in css

        # Path traversal заблокирован (404)
        c_trav, _ = _get(f"http://127.0.0.1:{port}/app/previewapp/../../secret.txt", tok)
        assert c_trav == 404
    finally:
        srv.stop()


def test_remote_openai_compat_and_pairdrop_share(tmp_path, monkeypatch):
    """OpenAI-совместимый API (/v1/models, /v1/chat/completions) + LAN PairDrop (/api/share)."""
    import base64
    import socket
    from noah.paths import set_data_dir_override

    set_data_dir_override(str(tmp_path))

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, tok = _start_server(port)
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
    try:
        # 1. Без токена -> 401
        c0, _ = _get(f"http://127.0.0.1:{port}/v1/models")
        assert c0 == 401

        # 2. Bearer token -> /v1/models + /v1/chat/completions
        req_m = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/models",
            headers={"Authorization": f"Bearer {tok}"},
        )
        with urllib.request.urlopen(req_m, timeout=5) as r:
            mods = json.loads(r.read().decode("utf-8"))
        assert mods["object"] == "list"
        assert any(m["id"] == "noah-local" for m in mods["data"])

        req_c = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "noah-local", "messages": [{"role": "user", "content": "привет"}]}).encode("utf-8"),
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_c, timeout=5) as r2:
            cmpl = json.loads(r2.read().decode("utf-8"))
        assert cmpl["object"] == "chat.completion"
        assert cmpl["choices"][0]["message"]["content"] == "echo:привет"

        # 3. PairDrop LAN-обмен (/api/share)
        c_bad, d_bad = _post(f"http://127.0.0.1:{port}/api/share/upload", {"name": "virus.exe", "text": "MZ"}, tok)
        assert c_bad == 400 and "запрещено" in d_bad["message"]

        payload_b64 = base64.b64encode(b"hello lan file").decode("ascii")
        c_up, d_up = _post(f"http://127.0.0.1:{port}/api/share/upload", {"name": "../notes_share.txt", "content_b64": payload_b64}, tok)
        assert c_up == 200 and d_up["ok"] is True and d_up["name"] == "notes_share.txt"

        c_ls, d_ls = _get(f"http://127.0.0.1:{port}/api/share", tok)
        assert c_ls == 200 and any(f["name"] == "notes_share.txt" and len(f["sha256"]) == 16 for f in d_ls["files"])

        req_dl = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/share/notes_share.txt",
            headers={"X-Noah-Token": tok},
        )
        with urllib.request.urlopen(req_dl, timeout=5) as r_dl:
            assert r_dl.read() == b"hello lan file"

        c_del, d_del = _post(f"http://127.0.0.1:{port}/api/share/delete", {"name": "notes_share.txt"}, tok)
        assert c_del == 200 and d_del["ok"] is True
    finally:
        srv.stop()




def test_generated_api_key_works_for_openai_clients_and_is_scoped(tmp_path, monkeypatch):
    import socket
    from noah import api_keys, journal
    from noah.paths import set_data_dir_override

    activity_events = []
    monkeypatch.setattr(journal, "log", lambda where, action, detail="", **kw:
                        activity_events.append((str(where), str(action), str(detail))))
    set_data_dir_override(str(tmp_path))
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "private_api_keys.json")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    srv, admin_token = _start_server(port)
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
    usage_events = []
    srv.state.record_usage = lambda kind, detail="": usage_events.append((kind, detail)) or {"ok": True}
    from noah.remote import _Handler
    class _FakeConfiguredModel:
        provider = "fake"
        requires_api_key = False
        def chat(self, messages, tools=None, on_delta=None, temperature=None):
            answer = "direct:" + str(messages[-1]["content"])
            if on_delta:
                for part in ("direct:", str(messages[-1]["content"])):
                    on_delta(part)
            return (answer, [])
    class _FakeCloudModel:
        provider = "fake-cloud"
        model = "upstream-model-id"
        base_url = "https://api.example.test/v1"
        requires_api_key = True
        def _headers(self):
            return {"Authorization": "Bearer upstream-secret"}
    monkeypatch.setattr(_Handler, "_openai_provider_map", lambda self: (None, {
        "fake-cloud": _FakeCloudModel(), "fake-model": _FakeConfiguredModel()
    }))
    try:
        created = _post(f"http://127.0.0.1:{port}/api/keys", {
            "action": "create", "name": "Test client", "scopes": ["models:read", "chat:complete"], "models": ["noah-local", "fake-model", "fake-cloud"]
        }, admin_token)
        assert created[0] == 201
        token = created[1]["key"]["key"]
        req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/models", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=5) as response:
            models = json.loads(response.read().decode("utf-8"))
        assert [m["id"] for m in models["data"]] == ["noah-local", "fake-cloud", "fake-model"]

        bad_auth_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/models",
            headers={"Authorization": "Bearer noah_invalid_credential_value"})
        try:
            urllib.request.urlopen(bad_auth_req, timeout=5)
            assert False, "expected OpenAI-shaped authentication error"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
            error = json.loads(exc.read().decode())["error"]
            assert error["type"] == "authentication_error"
            assert error["code"] == "invalid_api_key"

        malformed_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions", data=b"{",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(malformed_req, timeout=5)
            assert False, "expected OpenAI-shaped JSON parse error"
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
            assert json.loads(exc.read().decode())["error"]["type"] == "invalid_request_error"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "noah-local", "messages": [{"role": "user", "content": "hello"}]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as response:
            answer = json.loads(response.read().decode())
        assert answer["choices"][0]["message"]["content"] == "echo:hello"

        direct_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "fake-model", "messages": [
                {"role": "user", "content": "selected route"}
            ]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(direct_req, timeout=5) as response:
            direct = json.loads(response.read().decode())
        assert direct["choices"][0]["message"]["content"] == "direct:selected route"

        direct_stream_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "fake-model", "stream": True, "messages": [
                {"role": "user", "content": "stream route"}
            ]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(direct_stream_req, timeout=5) as response:
            direct_lines = []
            while True:
                line = response.readline().decode()
                direct_lines.append(line)
                if line.strip() == "data: [DONE]":
                    break
            direct_sse = "".join(direct_lines)
        assert '"content": "direct:"' in direct_sse
        assert '"content": "stream route"' in direct_sse
        assert "data: [DONE]" in direct_sse

        import requests as requests_module
        class _UpstreamStream:
            status_code = 200
            def iter_lines(self, decode_unicode=True):
                for payload in (
                    {"choices": [{"delta": {"content": "cloud-"}}]},
                    {"choices": [{"delta": {"content": "token"}}]},
                ):
                    yield ("data: " + json.dumps(payload)).encode()
                yield b"data: [DONE]"
            def close(self):
                pass
        seen = {}
        def _fake_post(url, **kwargs):
            seen.update(url=url, **kwargs)
            return _UpstreamStream()
        monkeypatch.setattr(requests_module, "post", _fake_post)
        from noah import supervisor
        monkeypatch.setattr(supervisor, "guard_outbound_url", lambda *a, **kw: (True, "ok"))
        cloud_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "fake-cloud", "stream": True, "messages": [
                {"role": "user", "content": "upstream request"}
            ]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(cloud_req, timeout=5) as response:
            cloud_lines = []
            while True:
                line = response.readline().decode()
                cloud_lines.append(line)
                if line.strip() == "data: [DONE]":
                    break
        cloud_sse = "".join(cloud_lines)
        assert seen["url"] == "https://api.example.test/v1/chat/completions"
        assert seen["json"]["model"] == "upstream-model-id"
        assert '"content": "cloud-"' in cloud_sse and '"content": "token"' in cloud_sse

        history_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "noah-local", "messages": [
                {"role": "user", "content": "Earlier question"},
                {"role": "assistant", "content": "Earlier answer"},
                {"role": "user", "content": "Now continue"},
            ]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(history_req, timeout=5) as response:
            history = json.loads(response.read().decode())
        assert "Earlier question" in history["choices"][0]["message"]["content"]
        assert "Now continue" in history["choices"][0]["message"]["content"]

        stream_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "noah-local", "stream": True, "messages": [
                {"role": "user", "content": "stream me"}
            ]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(stream_req, timeout=5) as response:
            sse = response.read().decode()
            assert response.headers.get("Content-Type", "").startswith("text/event-stream")
        assert "data: [DONE]" in sse

        bad_model = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            data=json.dumps({"model": "not-allowed", "messages": [{"role": "user", "content": "hello"}]}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(bad_model, timeout=5)
            assert False, "expected model scope rejection"
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        assert any(where == "api_activity" and action == "models.list" for where, action, _ in activity_events)
        assert any(where == "api_activity" and action == "chat.complete" for where, action, _ in activity_events)
        _audit_text = " ".join(detail for _, _, detail in activity_events)
        for _private in (token, "hello", "selected route", "stream route", "upstream request", "Earlier question", "Now continue"):
            assert _private not in _audit_text
        _usage_text = " ".join(detail for _, detail in usage_events)
        for _private in ("hello", "selected route", "stream route", "upstream request", "Earlier question", "Now continue"):
            assert _private not in _usage_text
        assert all("model=" in detail for _, detail in usage_events)

        # Personal use must not be blocked by a hidden per-minute cap.
        for _ in range(61):
            burst_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/models",
                headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(burst_req, timeout=5) as response:
                assert response.status == 200

        oversized_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/chat/completions",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                     "Content-Length": str(2 * 1024 * 1024 + 1)}, method="POST")
        try:
            urllib.request.urlopen(oversized_req, timeout=5)
            assert False, "expected OpenAI body-size limit"
        except urllib.error.HTTPError as exc:
            assert exc.code == 413
            payload = json.loads(exc.read().decode())
            assert payload["error"]["type"] == "request_too_large"
            assert payload["error"]["code"] == "request_too_large"

        revoked = _post(f"http://127.0.0.1:{port}/api/keys", {"action": "revoke", "id": created[1]["key"]["id"]}, admin_token)
        assert revoked[0] == 200
        try:
            urllib.request.urlopen(req, timeout=5)
            assert False, "expected revoked key rejection"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
    finally:
        srv.stop()
