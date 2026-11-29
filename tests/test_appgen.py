"""Тесты генератора приложений (требование №2).

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- generate создаёт файлы в data/apps/<slug>;
- list отображает приложения;
- повторная генерация — честный пропуск;
- slug-sanitize (кириллица/XSS-имя);
- path-traversal не позволяет уйти за пределы data/apps.
"""
import os
import sys
import types
import tempfile

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402


def test_appgen_actions_registered():
    for n in ("appgen_status", "appgen_generate", "appgen_list", "appgen_open"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"


def test_appgen_risk_levels():
    assert A.REGISTRY["appgen_status"].risk_for({}) == "safe"
    assert A.REGISTRY["appgen_list"].risk_for({}) == "safe"
    assert A.REGISTRY["appgen_generate"].risk_for({}) == "confirm"
    assert A.REGISTRY["appgen_open"].risk_for({}) == "confirm"


def test_generate_and_list(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("appgen_generate", {"name": "Заметки", "description": "блокнот"})
    assert "готово" in out
    app_dir = os.path.join(str(tmp_path), "apps", "заметки")
    assert os.path.isdir(app_dir)
    assert os.path.isfile(os.path.join(app_dir, "index.html"))
    assert os.path.isfile(os.path.join(app_dir, "style.css"))
    assert os.path.isfile(os.path.join(app_dir, "app.js"))
    listing = execute("appgen_list", {})
    assert "заметки" in listing


def test_python_app_generate(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("appgen_generate", {"name": "Утилит", "description": "скрипт", "kind": "python"})
    assert os.path.isfile(os.path.join(str(tmp_path), "apps", "утилит", "main.py"))


def test_duplicate_generate_skipped(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("appgen_generate", {"name": "Одно"})
    out = execute("appgen_generate", {"name": "Одно"})
    assert "уже существует" in out


def test_xss_name_sanitized(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("appgen_generate", {"name": "xss<script>", "description": "<b>x</b>"})
    assert "готово" in out
    # slug не содержит < > (sanitize)
    app_dir = os.path.join(str(tmp_path), "apps")
    entries = os.listdir(app_dir)
    assert entries, "приложение создано"
    for e in entries:
        assert "<" not in e and ">" not in e


def test_path_traversal_blocked(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("appgen_generate", {"name": "ok_app"})
    # name с ../ должен sanitize в допустимый slug внутри apps
    out = execute("appgen_generate", {"name": "../../evil"})
    assert "готово" in out
    # ничего не создано за пределами data/apps
    assert not os.path.exists(os.path.join(str(tmp_path), "evil"))
    assert not os.path.exists(os.path.join(str(tmp_path), "..", "evil"))


def test_appgen_open_fullstack_dev_server(tmp_path, monkeypatch):
    """full-stack приложение запускается через http.server в окне процесса."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("appgen_generate", {"name": "Склад", "description": "база", "kind": "fullstack"})
    calls = []

    import subprocess

    class _FakePopen:
        def __init__(self, *a, **k):
            calls.append((a, k))

    monkeypatch.setattr(subprocess, "Popen", _FakePopen)
    out = execute("appgen_open", {"slug": "склад", "kind": "fullstack"})
    assert "запущено" in out and "127.0.0.1:8000" in out
    assert calls and "http.server" in str(calls[0][0])


def test_fullstack_app_generate(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("appgen_generate", {"name": "Список задач", "description": "todo",
                                      "kind": "fullstack"})
    assert "готово" in out
    d = os.path.join(str(tmp_path), "apps", "список-задач")
    for fname in ("index.html", "style.css", "app.js", "server.py"):
        assert os.path.isfile(os.path.join(d, fname)), f"нет {fname}"
    listing = execute("appgen_list", {})
    assert "fullstack" in listing


def test_fullstack_server_starts_and_api(tmp_path, monkeypatch):
    """Сервер fullstack-приложения реально работает (API + static)."""
    import json
    import socket
    import subprocess
    import time

    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("appgen_generate", {"name": "api-app", "kind": "fullstack"})
    d = os.path.join(str(tmp_path), "apps", "api-app")
    # свободный порт
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    proc = subprocess.Popen([sys.executable, "server.py", str(port)],
                            cwd=d, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(20):
            time.sleep(0.3)
            try:
                import urllib.request
                urllib.request.urlopen(base + "/api/items", timeout=1)
                break
            except Exception:
                pass
        # static
        import urllib.request
        html = urllib.request.urlopen(base + "/", timeout=2).read().decode("utf-8")
        assert "api-app" in html
        # POST
        req = urllib.request.Request(base + "/api/items",
                                     data=json.dumps({"title": "задача", "body": "x"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2).read()
        data = json.loads(urllib.request.urlopen(base + "/api/items", timeout=2).read())
        assert len(data["items"]) == 1 and data["items"][0]["title"] == "задача"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_fullstack_xss_escaped_in_html(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("appgen_generate", {"name": "Safe", "description": "<script>alert(1)</script>",
                                "kind": "fullstack"})
    d = os.path.join(str(tmp_path), "apps", "safe")
    html = open(os.path.join(d, "index.html"), encoding="utf-8").read()
    assert "<script>alert" not in html  # экранировано
    assert "&lt;script&gt;" in html
