"""Генератор приложений Ноя (требование №2 + v0.37 шаг 3: bolt.diy + onlook).

Генерирует приложение по описанию на естественном языке — локально,
без сети (если мозг не настроен, использует шаблонный прототип).
Генерация — действие confirm (создает файлы приложения). Запуск приложения
— отдельное confirm-действие (открывает окно процесса/браузер).

Сгенерированные приложения сохраняются в `<DATA_DIR>/apps/<slug>/`:
  - web-прототип: index.html + style.css + app.js (шаблоны: default,
    landing, dashboard, portfolio, tool);
  - fullstack: index.html + style.css + app.js + server.py — веб-приложение
    с формой/таблицей и Python-сервером (без внешних зависимостей) с
    JSON-хранением;
  - python-приложение: main.py (консольное/простой скрипт).

Итеративный цикл (bolt.diy) и визуальный инспектор/дизайнер (onlook):
  - `.history/v1`, `.history/v2`, … — автоматические снапшоты перед
    любой правкой и быстрый откат (`appgen_rollback`);
  - `appgen_files` — файлы и история ревизий;
  - `appgen_iterate` — точечная (`find`→`replace`) или полная правка
    файла с AST-проверкой Python до записи;
  - `appgen_inspect` — разбор DOM-элементов `index.html` и CSS-палитры;
  - `appgen_style` — смена темы/CSS-токенов и текста элемента (XSS-safe).

Действия:
  appgen_status   — safe   : доступность генератора и папки приложений.
  appgen_generate — confirm: создать приложение по описанию и шаблону.
  appgen_list     — safe   : список сгенерированных приложений.
  appgen_files    — safe   : файлы приложения и ревизии истории.
  appgen_iterate  — confirm: правка файла со снапшотом и проверкой.
  appgen_rollback — confirm: откат приложения к ревизии из истории.
  appgen_inspect  — safe   : структура DOM и CSS-переменные приложения.
  appgen_style    — confirm: визуальная правка темы/стиля/текста элемента.
  appgen_open     — confirm: открыть/запустить приложение (окно процесса).

Безопасность: путь строится внутри data/apps, без выхода за пределы;
описание/имя sanitize (slug). Запуск и запись — confirm.
"""
import ast
from html.parser import HTMLParser
import json
import os
import re
import shutil
import time

from noah.actions import Action, register
from noah.paths import app_data_dir

_SLUG_RE = re.compile(r"[^a-zA-Zа-яА-Я0-9_-]+")
_ALLOWED_EXTS = (".html", ".css", ".js", ".py", ".json", ".md", ".txt", ".svg")
_MAX_HISTORY = 20

_THEMES: dict[str, dict[str, str]] = {
    "dark":    {"bg": "#0f1420", "fg": "#e8ecf4", "acc": "#4dabf7", "btn-fg": "#08111f", "card": "#1a2233", "radius": "12px"},
    "light":   {"bg": "#f6f8fc", "fg": "#182030", "acc": "#2563eb", "btn-fg": "#ffffff", "card": "#ffffff", "radius": "12px"},
    "ocean":   {"bg": "#091926", "fg": "#e2f4ff", "acc": "#22d3ee", "btn-fg": "#08111f", "card": "#11293d", "radius": "14px"},
    "emerald": {"bg": "#081c15", "fg": "#e8f8f0", "acc": "#34d399", "btn-fg": "#062118", "card": "#112d22", "radius": "12px"},
    "sunset":  {"bg": "#1a1118", "fg": "#fdf2f8", "acc": "#fb7185", "btn-fg": "#1f0810", "card": "#2a1b26", "radius": "14px"},
}

_VALID_TEMPLATES = ("default", "landing", "dashboard", "portfolio", "tool", "store")


def _apps_dir() -> str:
    d = os.path.join(str(app_data_dir()), "apps")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _slug(name: str) -> str:
    s = _SLUG_RE.sub("-", str(name or "").strip().lower()).strip("-")
    s = s[:40]
    return s or "app"


def _path(slug: str) -> str:
    return os.path.join(_apps_dir(), slug)


def _sanitize_text(text: str) -> str:
    """Убрать уязвимые фрагменты из произвольного текста (XSS-защищённый
    вывод в шаблоне: экранируем HTML-специальные символы)."""
    return (str(text or "")
            .replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def appgen_status() -> str:
    """Доступность генератора и папки приложений."""
    try:
        d = _apps_dir()
        ok = os.path.isdir(d)
        return (f"Генератор приложений: доступен, папка {d} "
                f"({'готова' if ok else 'ошибка создания'}).")
    except Exception as exc:
        return f"Генератор приложений: ошибка — {type(exc).__name__}: {exc}"


def appgen_generate(name: str, description: str = "", kind: str = "web",
                    template: str = "default") -> str:
    """Создать приложение по описанию (confirm).

    kind: 'web' (статичный HTML/CSS/JS прототип), 'fullstack' (веб-приложение
    с формой/таблицей + Python-сервер с JSON-хранением) или 'python'
    (консольный). template: 'default', 'landing', 'dashboard', 'portfolio', 'tool'.
    Описание экранируется в вывод; имя sanitize в slug.
    """
    name = str(name or "").strip()
    description = str(description or "").strip()
    if not name:
        return "Генератор: нужен 'name' приложения."
    slug = _slug(name)
    kind = str(kind or "web").strip().lower()
    if kind not in ("web", "fullstack", "python"):
        kind = "web"
    tpl = str(template or "default").strip().lower()
    if tpl not in _VALID_TEMPLATES:
        tpl = "default"
    target = _path(slug)
    if os.path.isdir(target):
        return f"Генератор: приложение '{slug}' уже существует в {target}."
    try:
        os.makedirs(target, exist_ok=True)
    except Exception as exc:
        return f"Генератор: не удалось создать папку — {type(exc).__name__}: {exc}"

    if kind == "web":
        files = _web_app(slug, name, description, template=tpl)
    elif kind == "fullstack":
        files = _fullstack_app(slug, name, description)
    else:
        files = _python_app(slug, name, description)
    for fname, content in files.items():
        try:
            with open(os.path.join(target, fname), "w", encoding="utf-8") as f:
                f.write(content)
        except Exception as exc:
            return f"Генератор: ошибка записи {fname} — {exc}"
    return (f"Генератор: приложение '{slug}' готово в {target} "
            f"({kind}, шаблон: {tpl}, файлы: {', '.join(sorted(files))}). "
            f"Доработка: appgen_iterate / appgen_style; запуск: appgen_open.")


def _web_app(slug: str, name: str, description: str,
             template: str = "default") -> dict:
    """Статичный web-прототип full-stack (HTML/CSS/JS) с выбором шаблона."""
    title = _sanitize_text(name)
    desc = _sanitize_text(description)
    if template == "landing":
        body = f"""<main class="app">
  <header class="hero">
    <h1>{title}</h1>
    <p class="desc">{desc or 'Современный лендинг, сгенерированный Ноем.'}</p>
    <button id="btn">Начать работу</button>
    <p id="out" class="out"></p>
  </header>
  <section class="grid">
    <article class="card" id="feat-1"><h3>Быстрый старт</h3><p>Готовая структура без лишних зависимостей.</p></article>
    <article class="card" id="feat-2"><h3>Локально</h3><p>Полный контроль над кодом и стилями.</p></article>
    <article class="card" id="feat-3"><h3>Гибкий стиль</h3><p>Переменные темы легко меняются на лету.</p></article>
  </section>
</main>"""
    elif template == "dashboard":
        body = f"""<main class="app">
  <h1>{title}</h1>
  <p class="desc">{desc or 'Панель метрик и управления.'}</p>
  <section class="grid">
    <div class="card" id="kpi-1"><small>Активные задачи</small><h2 id="kpi-val-1">12</h2></div>
    <div class="card" id="kpi-2"><small>Прогресс</small><h2 id="kpi-val-2">84%</h2></div>
    <div class="card" id="kpi-3"><small>Статус</small><h2 id="kpi-val-3">ОК</h2></div>
  </section>
  <section class="card" id="card">
    <h2>Быстрый фильтр</h2>
    <label>Поиск: <input id="inp" type="text" placeholder="Фильтр показателей..."></label>
    <button id="btn">Применить</button>
    <p id="out" class="out"></p>
  </section>
</main>"""
    elif template == "portfolio":
        body = f"""<main class="app">
  <header class="card" id="about">
    <h1>{title}</h1>
    <p class="desc">{desc or 'Портфолио и витрина проектов.'}</p>
  </header>
  <section class="grid">
    <article class="card" id="proj-1"><h3>Проект 1</h3><p>Архитектура и прототипирование.</p></article>
    <article class="card" id="proj-2"><h3>Проект 2</h3><p>Автоматизация и интерфейсы.</p></article>
  </section>
  <section class="card" id="contact">
    <h2>Связаться</h2>
    <input id="inp" type="text" placeholder="Сообщение или контакт...">
    <button id="btn">Отправить</button>
    <p id="out" class="out"></p>
  </section>
</main>"""
    elif template == "tool":
        body = f"""<main class="app">
  <h1>{title}</h1>
  <p class="desc">{desc or 'Интерактивный веб-инструмент.'}</p>
  <section class="card" id="card">
    <h2>Входные данные</h2>
    <textarea id="inp" rows="4" placeholder="Вставьте текст или данные..."></textarea>
    <div class="row"><button id="btn">Выполнить</button></div>
    <pre id="out" class="out"></pre>
  </section>
</main>"""
    elif template == "store":
        from noah.payments import create_platega_order, payment_widget_html
        sample_order = create_platega_order(title=name, amount=990.0, currency="RUB")
        pay_html = payment_widget_html(sample_order)
        body = f"""<main class="app">
  <header class="hero">
    <h1>{title}</h1>
    <p class="desc">{desc or 'Витрина продукта с оплатой через Platega.'}</p>
  </header>
  <section class="grid">
    <article class="card" id="plan-1"><h3>Базовый доступ</h3><p>Быстрый старт и поддержка.</p></article>
    <article class="card" id="plan-2"><h3>Профессиональный</h3><p>Расширенные сценарии и приоритет.</p></article>
  </section>
  {pay_html}
</main>"""
    else:
        body = f"""<main class="app">
  <h1>{title}</h1>
  <p class="desc">{desc or 'Прототип приложения, сгенерированный Ноем.'}</p>
  <section class="card" id="card">
    <h2>Рабочее окно</h2>
    <label>Ввод: <input id="inp" type="text" placeholder="Введите текст..."></label>
    <button id="btn">Обработать</button>
    <p id="out" class="out"></p>
  </section>
</main>"""

    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
{body}
<script src="app.js"></script>
</body>
</html>
"""
    css = """:root{--bg:#0f1420;--fg:#e8ecf4;--acc:#4dabf7;--btn-fg:#08111f;--card:#1a2233;--radius:12px}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--fg)}
.app{max-width:760px;margin:40px auto;padding:0 16px}
h1{color:var(--acc)}
.desc{opacity:.8}
.hero{padding:24px;background:var(--card);border-radius:var(--radius);margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:12px}
.card{background:var(--card);padding:18px;border-radius:var(--radius);margin-top:12px}
.row{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
input,textarea{padding:8px 10px;border-radius:8px;border:0;width:100%;max-width:420px}
button{padding:8px 14px;border:0;border-radius:8px;background:var(--acc);color:var(--btn-fg,#08111f);cursor:pointer;margin-left:4px;font-weight:600}
.out{margin-top:12px;min-height:1.2em}
"""
    js = f"""// Прототип «{slug}» ({template}) — генератор приложений Ноя
const inp = document.getElementById('inp');
const btn = document.getElementById('btn');
const out = document.getElementById('out');
if (btn && out) {{
  btn.addEventListener('click', () => {{
    const v = inp ? inp.value.trim() : '';
    out.textContent = v ? 'Результат для: ' + v : (inp ? 'Сначала введите текст.' : 'Готово!');
  }});
}}
if (inp && btn) {{
  inp.addEventListener('keydown', e => {{ if (e.key === 'Enter' && inp.tagName === 'INPUT') btn.click(); }});
}}
"""
    return {"index.html": html, "style.css": css, "app.js": js}


def _fullstack_app(slug: str, name: str, description: str) -> dict:
    """Full-stack: веб-приложение + Python-сервер с JSON-хранением.

    server.py — минимальный HTTP-сервер (без внешних зависимостей):
    служит static-файлами и JSON-API /api/items (GET/POST/DELETE).
    Данные хранятся в data.json в рабочей папке приложения.
    """
    title = _sanitize_text(name)
    desc = _sanitize_text(description)
    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<main class="app">
  <h1>{title}</h1>
  <p class="desc">{desc or 'Приложение, сгенерированное Ноем (full-stack).'}</p>
  <section class="card">
    <h2>Добавить запись</h2>
    <div class="row">
      <input id="title" type="text" placeholder="Название">
      <input id="body" type="text" placeholder="Содержимое">
      <button id="add">＋ Добавить</button>
    </div>
  </section>
  <section class="card">
    <h2>Список записей</h2>
    <table>
      <thead><tr><th>#</th><th>Название</th><th>Содержимое</th><th></th></tr></thead>
      <tbody id="rows"></tbody>
    </table>
    <p id="msg" class="out"></p>
  </section>
</main>
<script src="app.js"></script>
</body>
</html>
"""
    css = """:root{--bg:#0f1420;--fg:#e8ecf4;--acc:#4dabf7;--card:#1a2233;--radius:12px}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--fg)}
.app{max-width:760px;margin:40px auto;padding:0 16px}
h1{color:var(--acc)}
.desc{opacity:.8}
.card{background:var(--card);padding:18px;border-radius:var(--radius);margin-top:12px}
.row{display:flex;gap:8px;flex-wrap:wrap}
input{padding:8px 10px;border-radius:8px;border:0;flex:1;min-width:140px}
button{padding:8px 14px;border:0;border-radius:8px;background:var(--acc);color:#08111f;cursor:pointer}
button.del{background:#e03131;color:#fff;padding:4px 10px}
table{width:100%;border-collapse:collapse;margin-top:8px}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid rgba(255,255,255,.08)}
.out{margin-top:12px;min-height:1.2em}
"""
    js = f"""// Приложение «{slug}» — генератор приложений Ноя (full-stack)
const tbody = document.getElementById('rows');
const msg = document.getElementById('msg');

async function api(method, path, body) {{
  const opt = {{method, headers: {{'Content-Type': 'application/json'}}}};
  if (body !== undefined) opt.body = JSON.stringify(body);
  const r = await fetch(path, opt);
  return r.json();
}}

async function load() {{
  const data = await api('GET', '/api/items');
  tbody.innerHTML = '';
  (data.items || []).forEach(it => {{
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${{it.id}}</td><td></td><td></td>`;
    tr.children[1].textContent = it.title;
    tr.children[2].textContent = it.body;
    const td = document.createElement('td');
    const btn = document.createElement('button');
    btn.className = 'del';
    btn.textContent = '✕';
    btn.onclick = () => remove(it.id);
    td.appendChild(btn);
    tr.appendChild(td);
    tbody.appendChild(tr);
  }});
}}

async function add() {{
  const title = document.getElementById('title').value.trim();
  const body = document.getElementById('body').value.trim();
  if (!title) {{ msg.textContent = 'Сначала заполните название.'; return; }}
  await api('POST', '/api/items', {{title, body}});
  document.getElementById('title').value = '';
  document.getElementById('body').value = '';
  msg.textContent = 'Запись добавлена.';
  load();
}}

async function remove(id) {{
  await api('DELETE', '/api/items/' + id);
  msg.textContent = 'Запись удалена.';
  load();
}}

document.getElementById('add').addEventListener('click', add);
load();
"""
    server = f'''"""Сервер приложения «{title}» — сгенерирован Ноем (full-stack).

Запуск: python server.py [port]   (по умолчанию 8000)
Serves static-файлы + JSON-API /api/items (GET/POST/DELETE).
Данные: data.json в этой папке.
"""
import json
import os
import sys

from http.server import BaseHTTPRequestHandler, HTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data.json")


def _load():
    try:
        with open(DATA, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {{"items": [], "next": 1}}


def _save(data):
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") \\
            if ctype == "application/json" else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.startswith("/api/items"):
            self._send(200, _load())
            return
        self._static("index.html")

    def do_POST(self):
        if self.path.startswith("/api/items"):
            n = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(n) or "{{}}")
            data = _load()
            item = {{"id": data["next"], "title": str(body.get("title", "")),
                     "body": str(body.get("body", ""))}}
            data["next"] += 1
            data["items"].append(item)
            _save(data)
            self._send(200, {{"ok": True, "item": item}})
            return
        self._send(404, {{"error": "not found"}})

    def do_DELETE(self):
        if self.path.startswith("/api/items/"):
            iid = int(self.path.rsplit("/", 1)[-1])
            data = _load()
            data["items"] = [x for x in data["items"] if x.get("id") != iid]
            _save(data)
            self._send(200, {{"ok": True}})
            return
        self._send(404, {{"error": "not found"}})

    def _static(self, name):
        path = os.path.join(BASE, name if name else "index.html")
        if not os.path.isfile(path):
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        with open(path, "rb") as f:
            self._send(200, f.read(), "text/html; charset=utf-8")

    def log_message(self, *a):
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"Приложение «{title}»: http://127.0.0.1:{{port}}  (Ctrl+C — остановка)")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
'''
    return {"index.html": html, "style.css": css, "app.js": js,
            "server.py": server}


def _python_app(slug: str, name: str, description: str) -> dict:
    """Консольное Python-приложение."""
    title = _sanitize_text(name)
    desc = _sanitize_text(description)
    code = f'''"""Приложение «{title}» — сгенерировано Ноем (генератор приложений).

Описание: {desc or 'прототип'}.
Запуск: python main.py
"""


def main() -> None:
    print("Приложение: {title}")
    print("Введите текст (Ctrl+C — выход):")
    while True:
        try:
            line = input(">> ")
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        print("Вы ввели:", line)


if __name__ == "__main__":
    main()
'''
    return {"main.py": code}


def appgen_list() -> str:
    """Список сгенерированных приложений (safe)."""
    d = _apps_dir()
    try:
        items = sorted(os.listdir(d))
    except Exception as exc:
        return f"Генератор: не удалось прочитать папку — {exc}"
    apps = [x for x in items if os.path.isdir(os.path.join(d, x))]
    if not apps:
        return "Генератор: приложений пока нет. Создайте первое appgen_generate."
    rows = [f"• {a} ({_app_kind(os.path.join(d, a))})" for a in apps]
    return f"Генератор: сгенерировано {len(apps)} приложений:\n" + "\n".join(rows)


def _app_kind(path: str) -> str:
    if os.path.isfile(os.path.join(path, "server.py")):
        return "fullstack"
    if os.path.isfile(os.path.join(path, "index.html")):
        return "web"
    if os.path.isfile(os.path.join(path, "main.py")):
        return "python"
    return "неизвестно"


def _safe_app_file(app_dir: str, rel_path: str) -> str | None:
    """Проверить, что относительный путь лежит строго внутри app_dir и безопасен."""
    rel = str(rel_path or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return None
    if rel.startswith(".history") or "/.history" in rel:
        return None
    if not any(rel.lower().endswith(ext) for ext in _ALLOWED_EXTS):
        return None
    base = os.path.realpath(app_dir)
    full = os.path.realpath(os.path.join(base, rel))
    if full != base and not full.startswith(base + os.sep):
        return None
    return full


def _list_app_files(app_dir: str) -> list[str]:
    out: list[str] = []
    for root, dirs, files in os.walk(app_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        for fn in sorted(files):
            if fn.startswith("."):
                continue
            rel = os.path.relpath(os.path.join(root, fn), app_dir).replace("\\", "/")
            if any(rel.lower().endswith(ext) for ext in _ALLOWED_EXTS):
                out.append(rel)
    return out


def _history_versions(app_dir: str) -> list[int]:
    hdir = os.path.join(app_dir, ".history")
    if not os.path.isdir(hdir):
        return []
    vers: list[int] = []
    for name in os.listdir(hdir):
        if name.startswith("v") and name[1:].isdigit() and os.path.isdir(os.path.join(hdir, name)):
            vers.append(int(name[1:]))
    return sorted(vers)


def _snapshot(app_dir: str, note: str = "") -> int:
    """Сохранить снимок текущих файлов приложения в .history/vN."""
    hdir = os.path.join(app_dir, ".history")
    os.makedirs(hdir, exist_ok=True)
    vers = _history_versions(app_dir)
    next_v = (vers[-1] + 1) if vers else 1
    vdir = os.path.join(hdir, f"v{next_v}")
    os.makedirs(vdir, exist_ok=True)
    for rel in _list_app_files(app_dir):
        src = os.path.join(app_dir, rel)
        dst = os.path.join(vdir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    log_path = os.path.join(hdir, "log.json")
    try:
        entries = json.loads(open(log_path, encoding="utf-8").read())
        if not isinstance(entries, list):
            entries = []
    except Exception:
        entries = []
    entries.append({"version": next_v, "ts": int(time.time()), "note": str(note or "")[:160]})
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(entries[-_MAX_HISTORY:], f, ensure_ascii=False, indent=2)
    # Ограничить глубину истории
    all_v = _history_versions(app_dir)
    for old_v in all_v[:-_MAX_HISTORY]:
        shutil.rmtree(os.path.join(hdir, f"v{old_v}"), ignore_errors=True)
    return next_v


def appgen_files(slug: str) -> str:
    """Файлы приложения и сохранённые ревизии (bolt.diy)."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    files = _list_app_files(app_dir)
    vers = _history_versions(app_dir)
    lines = [f"Приложение '{slug}' ({_app_kind(app_dir)}):",
             "Файлы: " + (", ".join(files) if files else "нет")]
    if vers:
        lines.append(f"Ревизии (.history): {', '.join(f'v{v}' for v in vers)}")
    else:
        lines.append("Ревизии (.history): пока нет (создаются автоматически при правках).")
    return "\n".join(lines)


def appgen_iterate(slug: str, file: str, content: str = "",
                   find: str = "", replace: str = "", note: str = "") -> str:
    """Итеративно изменить или создать файл приложения (bolt.diy, confirm)."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    target = _safe_app_file(app_dir, file)
    if target is None:
        return (f"Генератор: недопустимый путь файла '{file}' "
                f"(разрешены: {', '.join(_ALLOWED_EXTS)} внутри папки приложения).")

    has_find = bool(find)
    if has_find:
        if not os.path.isfile(target):
            return f"Генератор: файл '{file}' не найден для точечной замены."
        cur = open(target, encoding="utf-8").read()
        if find not in cur:
            return f"Генератор: фрагмент для замены в '{file}' не найден."
        new_text = cur.replace(find, str(replace), 1)
    elif content != "":
        new_text = str(content)
    else:
        return "Генератор: укажите либо 'content', либо 'find' + 'replace'."

    if file.lower().endswith(".py"):
        try:
            ast.parse(new_text)
        except SyntaxError as exc:
            return f"Генератор: синтаксическая ошибка Python в '{file}' (строка {exc.lineno}): {exc.msg}"

    snap_v = _snapshot(app_dir, note=note or f"iterate {file}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(new_text)
    return f"Генератор: файл '{file}' в '{slug}' обновлён (снапшот до правки: v{snap_v})."


def appgen_rollback(slug: str, version: int = 0) -> str:
    """Откатить файлы приложения к ревизии из .history (confirm)."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    vers = _history_versions(app_dir)
    if not vers:
        return f"Генератор: у приложения '{slug}' нет сохранённых ревизий для отката."
    try:
        req = int(version or 0)
    except (TypeError, ValueError):
        req = 0
    target_v = vers[-1] if req <= 0 else req
    if target_v not in vers:
        return f"Генератор: ревизия v{target_v} не найдена (есть: {', '.join(f'v{v}' for v in vers)})."
    vdir = os.path.join(app_dir, ".history", f"v{target_v}")
    _snapshot(app_dir, note=f"before rollback to v{target_v}")
    restored: list[str] = []
    for root, _dirs, files in os.walk(vdir):
        for fn in files:
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, vdir)
            dst = os.path.join(app_dir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            restored.append(rel.replace("\\", "/"))
    return f"Генератор: приложение '{slug}' откачено к v{target_v} (файлов: {len(restored)})."


class _DomInspector(HTMLParser):
    """Лёгкий парсер структуры DOM для визуального инспектора Onlook."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self._stack: list[dict] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("html", "head", "meta", "link", "script", "style", "br", "hr"):
            return
        ad = {k: (v or "") for k, v in attrs}
        node = {
            "tag": tag.lower(),
            "id": ad.get("id", ""),
            "classes": ad.get("class", "").split() if ad.get("class") else [],
            "text": "",
        }
        self.elements.append(node)
        self._stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx]["tag"] == t:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        txt = re.sub(r"\s+", " ", data or "").strip()
        if txt and self._stack:
            cur = self._stack[-1]
            cur["text"] = (cur["text"] + " " + txt).strip()[:80]


def _extract_css_vars(css_text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    m = re.search(r":root\s*\{([^}]*)\}", css_text or "", re.DOTALL)
    if not m:
        return out
    for var_m in re.finditer(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+)", m.group(1)):
        out[var_m.group(1)] = var_m.group(2).strip()
    return out


def appgen_inspect(slug: str) -> str:
    """Визуальный инспектор (onlook, safe): дерево DOM и CSS-палитра приложения."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    html_p = os.path.join(app_dir, "index.html")
    css_p = os.path.join(app_dir, "style.css")
    lines = [f"Визуальный инспектор '{slug}':"]
    if os.path.isfile(css_p):
        vars_map = _extract_css_vars(open(css_p, encoding="utf-8").read())
        if vars_map:
            lines.append("CSS-палитра: " + ", ".join(f"{k}={v}" for k, v in vars_map.items()))
    if os.path.isfile(html_p):
        parser = _DomInspector()
        parser.feed(open(html_p, encoding="utf-8").read())
        lines.append(f"Элементов DOM: {len(parser.elements)}")
        for el in parser.elements[:25]:
            sel = el["tag"]
            if el["id"]:
                sel += f"#{el['id']}"
            if el["classes"]:
                sel += "." + ".".join(el["classes"][:2])
            txt = f" — «{el['text']}»" if el["text"] else ""
            lines.append(f"  • {sel}{txt}")
    else:
        lines.append("index.html не найден (не web-приложение).")
    return "\n".join(lines)


_CSS_VAL_BAD = re.compile(r"[;{}<>\"']")


def appgen_style(slug: str, theme: str = "", accent: str = "", bg: str = "",
                 fg: str = "", card: str = "", radius: str = "",
                 selector: str = "", text: str = "") -> str:
    """Визуальная доводка (onlook, confirm): тема/CSS-токены и текст элемента."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    css_p = os.path.join(app_dir, "style.css")
    html_p = os.path.join(app_dir, "index.html")

    updates: dict[str, str] = {}
    tname = str(theme or "").strip().lower()
    if tname:
        if tname not in _THEMES:
            return f"Генератор: неизвестная тема '{tname}'. Доступны: {', '.join(sorted(_THEMES))}."
        for k, v in _THEMES[tname].items():
            updates[f"--{k}"] = v
    for k, val in (("bg", bg), ("fg", fg), ("acc", accent), ("card", card), ("radius", radius)):
        sval = str(val or "").strip()
        if sval:
            if _CSS_VAL_BAD.search(sval) or len(sval) > 40:
                return f"Генератор: некорректное значение CSS для '{k}'."
            updates[f"--{k}"] = sval

    sel = str(selector or "").strip()
    has_text = bool(sel and text != "")
    if not updates and not has_text:
        return "Генератор: задайте тему/CSS-параметр (theme/accent/bg/fg/card/radius) или selector + text."

    snap_v = _snapshot(app_dir, note="onlook style edit")
    changed: list[str] = []

    if updates and os.path.isfile(css_p):
        css_src = open(css_p, encoding="utf-8").read()
        cur_vars = _extract_css_vars(css_src)
        cur_vars.update(updates)
        root_block = ":root{" + ";".join(f"{k}:{v}" for k, v in cur_vars.items()) + "}"
        if re.search(r":root\s*\{[^}]*\}", css_src, re.DOTALL):
            css_new = re.sub(r":root\s*\{[^}]*\}", root_block, css_src, count=1, flags=re.DOTALL)
        else:
            css_new = root_block + "\n" + css_src
        with open(css_p, "w", encoding="utf-8") as f:
            f.write(css_new)
        changed.append("style.css")

    if has_text and os.path.isfile(html_p):
        html_src = open(html_p, encoding="utf-8").read()
        safe_txt = _sanitize_text(text)
        if sel.startswith("#"):
            eid = re.escape(sel[1:])
            pat = re.compile(rf"(<([a-zA-Z0-9]+)\b[^>]*\bid=[\"']{eid}[\"'][^>]*>)(.*?)(</\2>)", re.DOTALL)
        elif sel.startswith("."):
            cls = re.escape(sel[1:])
            pat = re.compile(rf"(<([a-zA-Z0-9]+)\b[^>]*\bclass=[\"'][^\"']*\b{cls}\b[^\"']*[\"'][^>]*>)(.*?)(</\2>)", re.DOTALL)
        else:
            tag = re.escape(sel)
            pat = re.compile(rf"(<{tag}\b[^>]*>)(.*?)(</{tag}>)", re.DOTALL)
        if not pat.search(html_src):
            return f"Генератор: элемент '{sel}' не найден в index.html (снапшот v{snap_v} сохранён)."
        if sel.startswith(("#", ".")):
            html_new = pat.sub(lambda m: m.group(1) + safe_txt + m.group(4), html_src, count=1)
        else:
            html_new = pat.sub(lambda m: m.group(1) + safe_txt + m.group(3), html_src, count=1)
        with open(html_p, "w", encoding="utf-8") as f:
            f.write(html_new)
        changed.append(f"index.html ({sel})")

    return f"Генератор: визуальные правки применены ({', '.join(changed)}; снапшот: v{snap_v})."


def _pick_free_port(preferred: int = 8000) -> int:
    import socket
    for cand in ([preferred] if preferred > 0 else []) + list(range(8001, 8025)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", cand))
                return cand
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def appgen_open(slug: str, kind: str = "", port: int = 0) -> str:
    """Открыть/запустить приложение (confirm — открывает браузер/процесс)."""
    slug = _slug(slug)
    path = _path(slug)
    if not os.path.isdir(path):
        return f"Генератор: приложение '{slug}' не найдено в {_apps_dir()}."
    k = (kind or _app_kind(path)).lower()
    try:
        if k == "web":
            import webbrowser
            url = "file://" + os.path.join(path, "index.html").replace("\\", "/")
            webbrowser.open(url)
            return f"Генератор: открыто приложение '{slug}' в браузере."
        if k == "fullstack":
            # локальный dev-сервер в новом окне процесса (8000 или ближайший свободный)
            import subprocess
            import sys
            chosen_port = int(port) if int(port or 0) > 0 else _pick_free_port(8000)
            subprocess.Popen([sys.executable, "-m", "http.server", str(chosen_port),
                              "--directory", path],
                             cwd=path, shell=False)
            return (f"Генератор: запущено приложение '{slug}' (full-stack) "
                    f"в новом окне: http://127.0.0.1:{chosen_port}")
        if k == "python":
            import subprocess
            import sys
            subprocess.Popen([sys.executable, os.path.join(path, "main.py")],
                             cwd=path, shell=False)
            return f"Генератор: запущено приложение '{slug}' (python) в новом окне."
        return f"Генератор: неизвестный тип приложения '{slug}'."
    except Exception as exc:
        return f"Генератор: ошибка запуска — {type(exc).__name__}: {exc}"


register(Action(
    name="appgen_status",
    description="Проверить доступность генератора приложений.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=appgen_status,
))

register(Action(
    name="appgen_generate",
    description="Создать приложение по описанию и шаблону (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Имя приложения."},
            "description": {"type": "string", "description": "Описание приложения."},
            "kind": {"type": "string", "description": "Тип: web, fullstack или python.", "default": "web"},
            "template": {"type": "string", "description": "Шаблон для web: default, landing, dashboard, portfolio, tool, store.", "default": "default"},
        },
        "required": ["name"],
    },
    risk="confirm",
    func=appgen_generate,
    details_fn=lambda a: [
        f"Имя: {a.get('name')}",
        f"Тип: {a.get('kind', 'web')}",
        f"Шаблон: {a.get('template', 'default')}",
        f"Описание: {str(a.get('description', ''))[:200]}",
    ],
))

register(Action(
    name="appgen_list",
    description="Список сгенерированных приложений.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=appgen_list,
))

register(Action(
    name="appgen_files",
    description="Список файлов сгенерированного приложения и ревизий истории (.history).",
    parameters={
        "type": "object",
        "properties": {"slug": {"type": "string", "description": "Имя/slug приложения."}},
        "required": ["slug"],
    },
    risk="safe",
    func=appgen_files,
))

register(Action(
    name="appgen_iterate",
    description="Итеративно изменить файл приложения (bolt.diy: снапшот, find/replace или content, AST-проверка .py).",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string", "description": "Имя/slug приложения."},
            "file": {"type": "string", "description": "Относительный путь файла (например index.html, style.css, server.py)."},
            "content": {"type": "string", "description": "Новое содержимое файла целиком (если не используется find/replace)."},
            "find": {"type": "string", "description": "Фрагмент для точечной замены."},
            "replace": {"type": "string", "description": "Новый фрагмент вместо find."},
            "note": {"type": "string", "description": "Комментарий к ревизии."},
        },
        "required": ["slug", "file"],
    },
    risk="confirm",
    func=appgen_iterate,
))

register(Action(
    name="appgen_rollback",
    description="Откатить файлы приложения к предыдущей сохранённой ревизии из .history.",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string", "description": "Имя/slug приложения."},
            "version": {"type": "integer", "description": "Номер ревизии (0 — последняя).", "default": 0},
        },
        "required": ["slug"],
    },
    risk="confirm",
    func=appgen_rollback,
))

register(Action(
    name="appgen_inspect",
    description="Визуальный инспектор (onlook): разобрать DOM-элементы index.html и CSS-палитру.",
    parameters={
        "type": "object",
        "properties": {"slug": {"type": "string", "description": "Имя/slug приложения."}},
        "required": ["slug"],
    },
    risk="safe",
    func=appgen_inspect,
))

register(Action(
    name="appgen_style",
    description="Визуально изменить тему/CSS-токены или текст элемента index.html (onlook, со снапшотом).",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string", "description": "Имя/slug приложения."},
            "theme": {"type": "string", "description": "Готовая тема: dark, light, ocean, emerald, sunset."},
            "accent": {"type": "string", "description": "Акцентный цвет (--acc)."},
            "bg": {"type": "string", "description": "Фон (--bg)."},
            "fg": {"type": "string", "description": "Цвет текста (--fg)."},
            "card": {"type": "string", "description": "Фон карточек (--card)."},
            "radius": {"type": "string", "description": "Скругление (--radius, напр. 16px)."},
            "selector": {"type": "string", "description": "Селектор элемента (напр. #btn, .desc, h1)."},
            "text": {"type": "string", "description": "Новый безопасный текст для выбранного элемента."},
        },
        "required": ["slug"],
    },
    risk="confirm",
    func=appgen_style,
))

register(Action(
    name="appgen_open",
    description="Открыть/запустить сгенерированное приложение (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string", "description": "Имя приложения."},
            "kind": {"type": "string", "description": "Тип (web/python); если не указан — из файлов."},
        },
        "required": ["slug"],
    },
    risk="confirm",
    func=appgen_open,
))


def appgen_payment_snippet(
    title: str,
    amount: float,
    order_id: str = "",
    currency: str = "RUB",
    merchant_id: str = "",
) -> str:
    """Сформировать безопасную ссылку и HTML-сниппет оплаты Platega (safe)."""
    from noah.payments import create_platega_order, payment_widget_html

    res = create_platega_order(
        title=title,
        amount=amount,
        order_id=order_id,
        currency=currency,
        merchant_id=merchant_id,
    )
    if not res.get("ok"):
        return f"Platega ошибка: {res.get('error', 'некорректные параметры')}"
    snippet = payment_widget_html(res)
    return (
        f"Platega заказ {res['order_id']} ({res['amount']:.2f} {res['currency']}):\n"
        f"• Ссылка оплаты: {res['checkout_url']}\n"
        f"• HTML-блок:\n{snippet.strip()}"
    )


register(Action(
    name="appgen_payment_snippet",
    description="Создать платёжную ссылку и XSS-безопасный HTML-блок оплаты Platega для сайта/приложения.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Название товара или услуги."},
            "amount": {"type": "number", "description": "Сумма оплаты (> 0)."},
            "order_id": {"type": "string", "description": "Номер заказа (опционально).", "default": ""},
            "currency": {"type": "string", "description": "Валюта: RUB, USD или EUR.", "default": "RUB"},
            "merchant_id": {"type": "string", "description": "ID мерчанта Platega (опционально).", "default": ""},
        },
        "required": ["title", "amount"],
    },
    risk="safe",
    func=appgen_payment_snippet,
))

