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

import pytest

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import appgen as appgen_mod  # noqa: E402
from noah.actions import execute  # noqa: E402


@pytest.fixture(autouse=True)
def _disable_live_llm_in_template_tests(monkeypatch):
    """Не стучаться в живой локальный/облачный LLM при unit-тестах шаблонов appgen."""
    monkeypatch.setattr(appgen_mod, "_try_llm_generate", lambda *a, **k: None)


def test_appgen_actions_registered():
    for n in ("appgen_status", "appgen_generate", "appgen_list", "appgen_open"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"


def test_appgen_risk_levels():
    assert A.REGISTRY["appgen_status"].risk_for({}) == "safe"
    assert A.REGISTRY["appgen_list"].risk_for({}) == "safe"
    assert A.REGISTRY["appgen_generate"].risk_for({}) == "confirm"
    assert A.REGISTRY["appgen_open"].risk_for({}) == "confirm"


def test_appgen_confirmation_details_show_plan_and_scope():
    generate = "\n".join(A.REGISTRY["appgen_generate"].details({
        "name": "Demo board", "description": "A small project tracker",
        "kind": "web", "template": "dashboard", "use_llm": False,
    }))
    assert "создать новый проект" in generate
    assert "Каталог проекта:" in generate and "demo-board" in generate
    assert "встроенный шаблон" in generate

    iterate = "\n".join(A.REGISTRY["appgen_iterate"].details({
        "slug": "demo-board", "file": "index.html", "content": "<main>updated</main>",
    }))
    assert "Область:" in iterate and "index.html" in iterate
    assert "ревизия" in iterate

    launch = "\n".join(A.REGISTRY["appgen_open"].details({
        "slug": "demo-board", "kind": "python",
    }))
    assert "локальный процесс" in launch

    rollback = "\n".join(A.REGISTRY["appgen_rollback"].details({
        "slug": "demo-board", "version": 3,
    }))
    assert "ревизии v3" in rollback and "будут заменены" in rollback

    style = "\n".join(A.REGISTRY["appgen_style"].details({
        "slug": "demo-board", "theme": "dark", "selector": "h1", "text": "Hello",
    }))
    assert "проекта «demo-board»" in style and "theme: dark" in style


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


def test_appgen_open_fullstack_is_static_loopback_only(tmp_path, monkeypatch):
    import subprocess
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    monkeypatch.setattr(appgen_mod, 'app_data_dir', lambda: tmp_path)
    execute('appgen_generate', {'name': 'Склад', 'description': 'база', 'kind': 'fullstack'})
    monkeypatch.setattr(subprocess, 'Popen', lambda *a, **kw: pytest.fail('static preview cannot spawn generated code'))
    app = tmp_path / 'apps' / 'склад'
    (app / '.history').mkdir()
    (app / '.history' / 'index.html').write_text('history not a public asset')
    (app / 'assets').mkdir()
    try:
        out = execute('appgen_open', {'slug': 'склад', 'kind': 'fullstack'})
        assert 'локальное статическое превью' in out
        url = out.split()[-1]
        with urlopen(url + '/', timeout=2) as resp:
            assert resp.status == 200 and 'Склад' in resp.read().decode('utf-8')
            assert "connect-src 'none'" in resp.headers['Content-Security-Policy']
        for path in ('/.history/index.html', '/%2ehistory/index.html', '/server.py', '/assets/'):
            with pytest.raises(HTTPError) as err:
                urlopen(url + path, timeout=2)
            assert err.value.code == 404
        with pytest.raises(HTTPError) as err:
            urlopen(Request(url + '/', headers={'Host': 'not-local.example'}), timeout=2)
        assert err.value.code == 403
        assert not appgen_mod.appgen_start('склад')['ok']
    finally:
        appgen_mod.appgen_stop('склад')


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


def test_appgen_bolt_and_onlook_actions_registered():
    for n in ("appgen_files", "appgen_iterate", "appgen_rollback",
              "appgen_inspect", "appgen_style"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"
    assert A.REGISTRY["appgen_files"].risk_for({}) == "safe"
    assert A.REGISTRY["appgen_inspect"].risk_for({}) == "safe"
    assert A.REGISTRY["appgen_iterate"].risk_for({}) == "confirm"
    assert A.REGISTRY["appgen_rollback"].risk_for({}) == "confirm"
    assert A.REGISTRY["appgen_style"].risk_for({}) == "confirm"


def test_appgen_templates_and_bolt_iterate_rollback(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))

    out = execute("appgen_generate", {
        "name": "Дашборд", "description": "KPI", "kind": "web", "template": "dashboard",
    })
    assert "dashboard" in out and "готово" in out
    files_out = execute("appgen_files", {"slug": "дашборд"})
    assert "index.html" in files_out and "пока нет" in files_out

    # Точечная правка + автоматический снапшот v1
    it1 = execute("appgen_iterate", {
        "slug": "дашборд", "file": "index.html",
        "find": "Активные задачи", "replace": "Открытые задачи", "note": "rename KPI",
    })
    assert "обновлён" in it1 and "v1" in it1
    html_p = os.path.join(str(tmp_path), "apps", "дашборд", "index.html")
    assert "Открытые задачи" in open(html_p, encoding="utf-8").read()

    # Путь вне папки / .history заблокирован
    bad_path = execute("appgen_iterate", {
        "slug": "дашборд", "file": "../secret.py", "content": "x = 1",
    })
    assert "недопустимый путь" in bad_path

    # Синтаксическая ошибка в .py отклоняется ДО записи
    bad_py = execute("appgen_iterate", {
        "slug": "дашборд", "file": "helper.py", "content": "def broken(:\n  pass",
    })
    assert "синтаксическая ошибка" in bad_py
    assert not os.path.exists(os.path.join(str(tmp_path), "apps", "дашборд", "helper.py"))

    # Валидный .py принимается (создаёт v2)
    ok_py = execute("appgen_iterate", {
        "slug": "дашборд", "file": "helper.py", "content": "def ok():\n    return 42\n",
    })
    assert "обновлён" in ok_py and "v2" in ok_py

    # Откат к v1 возвращает старый заголовок
    rb = execute("appgen_rollback", {"slug": "дашборд", "version": 1})
    assert "откачено к v1" in rb
    assert "Активные задачи" in open(html_p, encoding="utf-8").read()


def test_appgen_onlook_inspect_and_style(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))

    execute("appgen_generate", {
        "name": "Лендинг", "description": "Промо", "kind": "web", "template": "landing",
    })
    insp = execute("appgen_inspect", {"slug": "лендинг"})
    assert "CSS-палитра:" in insp and "h1" in insp and "--acc" in insp

    # Запрещённая CSS-инъекция отклоняется
    bad_css = execute("appgen_style", {"slug": "лендинг", "accent": "#fff;}</style>"})
    assert "некорректное значение" in bad_css

    # Тема ocean + безопасный текст с XSS и backslash
    styled = execute("appgen_style", {
        "slug": "лендинг", "theme": "ocean", "radius": "18px",
        "selector": "#btn", "text": r"C:\Путь <script>alert(1)</script>",
    })
    assert "применены" in styled and "style.css" in styled and "index.html (#btn)" in styled

    css = open(os.path.join(str(tmp_path), "apps", "лендинг", "style.css"), encoding="utf-8").read()
    html = open(os.path.join(str(tmp_path), "apps", "лендинг", "index.html"), encoding="utf-8").read()
    assert "#22d3ee" in css and "--radius:18px" in css
    assert "&lt;script&gt;" in html and r"C:\Путь" in html

    # Контраст кнопки в светлой теме (--btn-fg:#ffffff)
    execute("appgen_style", {"slug": "лендинг", "theme": "light"})
    css_light = open(os.path.join(str(tmp_path), "apps", "лендинг", "style.css"), encoding="utf-8").read()
    assert "--btn-fg:#ffffff" in css_light



def test_revision_diff_reports_file_changes_without_exposing_contents(tmp_path, monkeypatch):
    monkeypatch.setattr(appgen_mod, 'app_data_dir', lambda: tmp_path)
    app = tmp_path / 'apps' / 'fixture'
    history = app / '.history' / 'v2'
    history.mkdir(parents=True)
    (app / 'changed.txt').write_text('CURRENT', encoding='utf-8')
    (history / 'changed.txt').write_text('PRIVATE', encoding='utf-8')
    (history / 'missing.txt').write_text('past', encoding='utf-8')
    (app / 'added.txt').write_text('new', encoding='utf-8')
    (app / 'same.css').write_text('body {}', encoding='utf-8')
    (history / 'same.css').write_text('body {}', encoding='utf-8')
    result = execute('appgen_revision_diff', {'slug': 'fixture'})
    for name in ('changed.txt', 'missing.txt', 'added.txt'):
        assert name in result
    assert 'PRIVATE' not in result and 'CURRENT' not in result and 'same.css' not in result
    assert 'не удаляются' in result
    assert (app / 'changed.txt').read_text() == 'CURRENT'
    assert not (app / 'missing.txt').exists()
    monkeypatch.setattr(appgen_mod, '_REVISION_BYTES_LIMIT', 5)
    assert 'лимит чтения' in execute('appgen_revision_diff', {'slug': 'fixture'})


def test_oldest_retained_revision_restores_before_history_is_pruned(tmp_path, monkeypatch):
    monkeypatch.setattr(appgen_mod, 'app_data_dir', lambda: tmp_path)
    monkeypatch.setattr(appgen_mod, '_MAX_HISTORY', 2)
    app = tmp_path / 'apps' / 'fixture'
    app.mkdir(parents=True)
    target = app / 'state.txt'
    for state in ('first', 'second'):
        target.write_text(state)
        appgen_mod._snapshot(str(app))
    target.write_text('current')
    result = appgen_mod.appgen_rollback('fixture', 1)
    assert 'файлов: 1' in result
    assert target.read_text() == 'first'
    assert (app / '.history' / 'v3' / 'state.txt').read_text() == 'current'
    assert not (app / '.history' / 'v1').exists()


def test_appgen_revision_diff_is_available_on_panel_bus(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from noah.core_handlers.appgen import handle_appgen
    monkeypatch.setattr(appgen_mod, 'app_data_dir', lambda: tmp_path)
    app = tmp_path / 'apps' / 'fixture'
    app.mkdir(parents=True)
    asset = app / 'index.html'
    asset.write_text('<p>Before</p>')
    appgen_mod._snapshot(str(app))
    asset.write_text('<p>After</p>')
    sent = []
    bus = SimpleNamespace(send=sent.append)
    handle_appgen(None, bus, {'action': 'revision_diff', 'slug': 'fixture'}, 'appgen.action')
    assert sent[-1]['type'] == 'appgen.result' and sent[-1]['ok']
    assert 'Изменены (1)' in sent[-1]['message'] and 'index.html' in sent[-1]['message']
    handle_appgen(None, bus, {'action': 'revision_diff', 'slug': 'fixture', 'version': True}, 'appgen.action')
    assert not sent[-1]['ok']


def test_appgen_panel_preview_bus_starts_loopback_without_backend(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from urllib.request import urlopen
    from noah.core_handlers.appgen import handle_appgen
    monkeypatch.setattr(appgen_mod, 'app_data_dir', lambda: tmp_path)
    execute('appgen_generate', {'name': 'widget', 'kind': 'fullstack'})
    sent = []
    bus = SimpleNamespace(send=sent.append)
    try:
        handle_appgen(None, bus, {'action': 'preview', 'slug': 'widget'}, 'appgen.action')
        result = sent[-1]
        assert result['ok'] and result['url'].startswith('http://127.0.0.1:')
        with urlopen(result['url'], timeout=2) as resp:
            assert '<title>widget</title>' in resp.read().decode('utf-8')
        assert not appgen_mod.appgen_start('widget')['ok']
    finally:
        appgen_mod.appgen_stop('widget')
