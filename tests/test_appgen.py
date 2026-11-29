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
