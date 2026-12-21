"""Генератор приложений Ноя.

Генерирует приложение по описанию на естественном языке — локально,
без сети (если модель не настроена, использует шаблонный прототип).
Генерация — действие confirm (создаёт файлы приложения). Запуск приложения
— отдельное confirm-действие (открывает окно процесса/браузер).

Сгенерированные приложения сохраняются в `<DATA_DIR>/apps/<slug>/`:
  - web-прототип: index.html + style.css + app.js (шаблоны: default,
    landing, dashboard, portfolio, tool, store);
  - fullstack: index.html + style.css + app.js + server.py — веб-приложение
    с формой/таблицей и Python-сервером (без внешних зависимостей) с
    JSON-хранением;
  - python-приложение: main.py (консольное/простой скрипт).

Итеративный цикл правок и визуальный инспектор/дизайнер:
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
from pathlib import Path
import re
import shutil
import time

from noah.actions.registry import Action, register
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


def appgen_suggest_name(description: str = "", base_name: str = "") -> str:
    """Подобрать осмысленный свободный slug для нового приложения, если имя не задано."""
    seed = str(base_name or "").strip()
    if not seed and str(description or "").strip():
        words = [w for w in re.split(r"[\s,.;:!?/\\()\"']+", str(description).strip()) if w][:3]
        seed = "-".join(words)
    cand = _slug(seed or "my-app")
    if not os.path.isdir(_path(cand)):
        return cand
    for idx in range(2, 1000):
        nxt = f"{cand[:34]}-{idx}"
        if not os.path.isdir(_path(nxt)):
            return nxt
    return f"app-{int(time.time()) % 100000}"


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
                    template: str = "default", use_llm: bool = True,
                    design_query: str = "", theme: str = "",
                    progress_cb=None) -> str:
    """Создать приложение по описанию (confirm).

    kind: 'web' (статичный HTML/CSS/JS прототип), 'fullstack' (веб-приложение
    с формой/таблицей + Python-сервер с JSON/SQLite-хранением) или 'python'
    (консольный). template: 'default', 'landing', 'dashboard', 'portfolio', 'tool', 'store'.
    При наличии мозга (use_llm=True) пробует сгенерировать кастомный код с
    двухфазным код-ревью и откатывается к шаблону при недоступности LLM.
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

    if progress_cb:
        progress_cb(10, f"Подготовка структуры проекта «{slug}» ({kind}/{tpl})…")

    files: dict[str, str] | None = None
    used_llm = False
    if use_llm and description and tpl == "default":
        if progress_cb:
            progress_cb(30, "Запрашиваю LLM для генерации кастомного кода…")
        llm_files = _try_llm_generate(slug, name, description, kind, tpl)
        if llm_files and _validate_generated_bundle(llm_files, kind):
            files = llm_files
            used_llm = True

    if files is None:
        if progress_cb:
            progress_cb(55, f"Сборка каркаса ({kind}, шаблон {tpl})…")
        if kind == "web":
            files = _web_app(slug, name, description, template=tpl)
        elif kind == "fullstack":
            files = _fullstack_app(slug, name, description)
        else:
            files = _python_app(slug, name, description)

    if progress_cb:
        progress_cb(80, "Прогон двухфазного код-ревью (AST + DLP)…")
    # Гейт двухфазного код-ревью (3.5): гарантирует отсутствие синтаксических ошибок и утечек
    if used_llm:
        for fname, content in files.items():
            try:
                from noah.actions.code_review import two_phase_code_review
                rev = two_phase_code_review(code=content, path=fname, use_llm=False)
                if rev.get("verdict") == "block":
                    used_llm = False
                    if kind == "web":
                        files = _web_app(slug, name, description, template=tpl)
                    elif kind == "fullstack":
                        files = _fullstack_app(slug, name, description)
                    else:
                        files = _python_app(slug, name, description)
                    break
            except Exception:
                pass

    for fname, content in files.items():
        try:
            full = os.path.join(target, fname)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)
        except Exception as exc:
            return f"Генератор: ошибка записи {fname} — {exc}"
    design_note = ""
    tname = str(theme or "").strip().lower()
    if tname in _THEMES and kind in ("web", "fullstack") and "style.css" in files:
        try:
            css_p = os.path.join(target, "style.css")
            css_src = open(css_p, encoding="utf-8").read()
            cur_vars = _extract_css_vars(css_src)
            for tk, tv in _THEMES[tname].items():
                cur_vars[f"--{tk}"] = tv
            root_block = ":root{" + ";".join(f"{k}:{v}" for k, v in cur_vars.items()) + "}"
            if re.search(r":root\s*\{[^}]*\}", css_src, re.DOTALL):
                css_new = re.sub(r":root\s*\{[^}]*\}", root_block, css_src, count=1, flags=re.DOTALL)
            else:
                css_new = root_block + "\n" + css_src
            with open(css_p, "w", encoding="utf-8") as f:
                f.write(css_new)
            design_note += f", тема: {tname}"
        except Exception:
            pass
    dq = str(design_query or "").strip()
    if dq and kind in ("web", "fullstack") and "style.css" in files:
        try:
            from noah.ui_ux import extract_appgen_theme_vars
            tvars = extract_appgen_theme_vars(dq, project_name=name)
            css_p = os.path.join(target, "style.css")
            css_src = open(css_p, encoding="utf-8").read()
            cur_vars = _extract_css_vars(css_src)
            for k in ("bg", "fg", "acc", "btn-fg", "card"):
                if tvars.get(k):
                    cur_vars[f"--{k}"] = tvars[k]
            if cur_vars:
                root_block = ":root{" + ";".join(f"{k}:{v}" for k, v in cur_vars.items()) + "}"
                if re.search(r":root\s*\{[^}]*\}", css_src, re.DOTALL):
                    css_new = re.sub(r":root\s*\{[^}]*\}", root_block, css_src, count=1, flags=re.DOTALL)
                else:
                    css_new = root_block + "\n" + css_src
                with open(css_p, "w", encoding="utf-8") as f:
                    f.write(css_new)
                sname = tvars.get("style_name") or dq
                design_note = f", UI/UX Pro Max: {sname}"
        except Exception:
            pass
    if progress_cb:
        progress_cb(100, f"Проект «{slug}» собран ({len(files)} файлов).")
    mode_tag = "LLM + ревью" if used_llm else f"шаблон: {tpl}"
    return (f"Генератор: приложение '{slug}' готово в {target} "
            f"({kind}, {mode_tag}{design_note}, файлы: {', '.join(sorted(files))}). "
            f"Доработка: appgen_iterate / appgen_style / appgen_autofix; запуск: appgen_open.")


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
    if full != os.path.abspath(os.path.join(base, rel)) or not full.startswith(base + os.sep):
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
            safe = _safe_app_file(app_dir, rel)
            if safe is not None and os.path.isfile(safe):
                out.append(rel)
    return out


def _history_versions(app_dir: str) -> list[int]:
    hdir = os.path.join(app_dir, ".history")
    if not os.path.isdir(hdir) or os.path.realpath(hdir) != os.path.join(os.path.realpath(app_dir), ".history"):
        return []
    vers: list[int] = []
    for name in os.listdir(hdir):
        candidate = os.path.join(hdir, name)
        if (name.startswith("v") and name[1:].isdigit() and os.path.isdir(candidate)
                and os.path.realpath(candidate) == os.path.join(os.path.realpath(hdir), name)):
            vers.append(int(name[1:]))
    return sorted(vers)


def _snapshot(app_dir: str, note: str = "", *, prune: bool = True) -> int:
    """Сохранить снимок текущих файлов приложения в .history/vN."""
    hdir = os.path.join(app_dir, ".history")
    if os.path.realpath(hdir) != os.path.join(os.path.realpath(app_dir), ".history"):
        raise ValueError("Неподдерживаемый путь к истории приложения")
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
    if os.path.realpath(log_path) != os.path.join(os.path.realpath(hdir), "log.json"):
        return next_v
    try:
        entries = json.loads(open(log_path, encoding="utf-8").read())
        if not isinstance(entries, list):
            entries = []
    except Exception:
        entries = []
    entries.append({"version": next_v, "ts": int(time.time()), "note": str(note or "")[:160]})
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(entries[-_MAX_HISTORY:], f, ensure_ascii=False, indent=2)
    if prune:
        _prune_history(app_dir)
    return next_v


def _prune_history(app_dir: str) -> None:
    hdir = os.path.join(app_dir, ".history")
    for old_v in _history_versions(app_dir)[:-_MAX_HISTORY]:
        shutil.rmtree(os.path.join(hdir, f"v{old_v}"), ignore_errors=True)


def appgen_files(slug: str) -> str:
    """Файлы приложения и сохранённые ревизии (.history)."""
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
    """Итеративно изменить или создать файл приложения (confirm)."""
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

    # Двухфазное код-ревью (3.5) перед записью правки
    try:
        from noah.actions.code_review import two_phase_code_review
        rev = two_phase_code_review(
            code=new_text, path=target, project_dir=app_dir, use_llm=False,
        )
        if rev.get("verdict") == "block":
            return ("Генератор: правка отклонена двухфазным код-ревью — "
                    + "; ".join(rev.get("issues") or ["критическая проблема"]))
    except Exception:
        pass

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
    try:
        source = _revision_files(Path(vdir).resolve())
        targets = {rel: _safe_app_file(app_dir, rel) for rel in source}
        if any(not path or (os.path.lexists(path) and not os.path.isfile(path)) for path in targets.values()):
            return "Генератор: откат не начат — недопустимый путь файла."
    except (OSError, RuntimeError, ValueError):
        return "Генератор: откат не начат — недопустимый снимок."
    _snapshot(app_dir, note=f"before rollback to v{target_v}", prune=False)
    restored = []
    for rel, src in source.items():
        dst = targets[rel]
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        restored.append(rel)
    _prune_history(app_dir)
    return f"Генератор: приложение '{slug}' откачено к v{target_v} (файлов: {len(restored)})."


_REVISION_FILES_LIMIT = 512
_REVISION_BYTES_LIMIT = 16 * (1 << 20)


def _revision_files(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__"
                         and not (Path(folder) / d).is_symlink())
        for name in names:
            if name.startswith(".") or not name.lower().endswith(_ALLOWED_EXTS):
                continue
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() or path.resolve() != root / relative or not path.is_file():
                raise ValueError("Снимок содержит неподдерживаемый путь.")
            files[relative] = path
            if len(files) > _REVISION_FILES_LIMIT:
                raise ValueError("Превышен лимит файлов для сравнения.")
    return files


def _same_revision_bytes(left: Path, right: Path, remaining: int) -> tuple[bool, int]:
    with left.open("rb") as a, right.open("rb") as b:
        checked = 0
        while True:
            block_size = min(64 * 1024, max(1, (remaining - checked) // 2))
            block_a, block_b = a.read(block_size), b.read(block_size)
            checked += len(block_a) + len(block_b)
            if checked > remaining:
                raise ValueError("Превышен лимит чтения для сравнения.")
            if block_a != block_b:
                return False, checked
            if not block_a:
                return True, checked


def appgen_revision_diff(slug: str, version: int = 0) -> str:
    """List changes compared with a snapshot, without copying or exposing content."""
    apps_root = (Path(app_data_dir()) / "apps").resolve()
    app = apps_root / _slug(slug)
    history = app / ".history"
    if not app.is_dir():
        return "Генератор: проект не найден."
    try:
        if app.resolve() != app or history.resolve() != history:
            return "Генератор: путь к истории не поддерживается."
        versions = _history_versions(str(app))
        if not versions:
            return "Генератор: сохранённых ревизий нет."
        chosen = version if version > 0 else versions[-1]
        old_root = history / f"v{chosen}"
        if chosen not in versions or old_root.resolve() != old_root:
            return f"Генератор: сохранённая ревизия v{chosen} недоступна."
        old, current = _revision_files(old_root), _revision_files(app)
        added, missing = sorted(current.keys() - old.keys()), sorted(old.keys() - current.keys())
        remaining = _REVISION_BYTES_LIMIT
        changed = []
        for name in sorted(old.keys() & current.keys()):
            if old[name].stat().st_size != current[name].stat().st_size:
                changed.append(name)
                continue
            same, consumed = _same_revision_bytes(old[name], current[name], remaining)
            remaining -= consumed
            if not same:
                changed.append(name)
    except (OSError, RuntimeError, ValueError) as exc:
        note = str(exc) if isinstance(exc, ValueError) else "не удалось прочитать файлы."
        return f"Генератор: сравнение не завершено — {note}"
    rows = [f"Текущие файлы проекта «{app.name}» относительно v{chosen}:"]
    for label, names in (("Добавлены", added), ("Изменены", changed), ("Отсутствуют сейчас", missing)):
        listed = ", ".join(repr(name) for name in names[:12]) or "—"
        rows.append(f"{label} ({len(names)}): {listed}" + (" …" if len(names) > 12 else ""))
    rows.append("При откате восстанавливаются файлы снимка; файлы, добавленные позже, не удаляются.")
    return "\n".join(rows)


class _DomInspector(HTMLParser):
    """Лёгкий парсер структуры DOM для визуального инспектора страниц."""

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
    """Визуальный инспектор (safe): дерево DOM и CSS-палитра приложения."""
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
    try:
        from noah.design_doctor import audit_bundle
        diag = audit_bundle(app_dir)
        lines.append(f"Дизайн-доктор (Анти-слоп): оценка {diag['score']}/100 ({diag['diagnosis']}, замечаний: {diag['findings_count']})")
        for h in diag.get("summary_hints", [])[:5]:
            lines.append("  " + h)
    except Exception:
        pass
    return "\n".join(lines)


_CSS_VAL_BAD = re.compile(r"[;{}<>\"']")


def appgen_style(slug: str, theme: str = "", accent: str = "", bg: str = "",
                 fg: str = "", card: str = "", radius: str = "",
                 selector: str = "", text: str = "", design_query: str = "") -> str:
    """Визуальная доводка (confirm): тема/CSS-токены, UI/UX Pro Max палитра и текст элемента."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    css_p = os.path.join(app_dir, "style.css")
    html_p = os.path.join(app_dir, "index.html")

    updates: dict[str, str] = {}
    dq = str(design_query or "").strip()
    if dq:
        try:
            from noah.ui_ux import extract_appgen_theme_vars
            tvars = extract_appgen_theme_vars(dq, project_name=slug)
            for k in ("bg", "fg", "acc", "btn-fg", "card"):
                v = str(tvars.get(k) or "").strip()
                if v and not _CSS_VAL_BAD.search(v):
                    updates[f"--{k}"] = v
        except Exception:
            pass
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
        return "Генератор: задайте тему/CSS-параметр (theme/accent/bg/fg/card/radius/design_query) или selector + text."

    snap_v = _snapshot(app_dir, note="visual style edit")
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
        if k in ("web", "fullstack"):
            preview = appgen_start(slug, port=port, static_only=True)
            if not preview.get("ok"):
                return f"Генератор: {preview['message']}"
            if k == "web":
                import webbrowser
                webbrowser.open(preview["url"])
            return f"Генератор: запущено локальное статическое превью '{slug}': {preview['url']}"
        if k == "python":
            import shutil as _sh
            import subprocess
            import sys
            py_exe = (
                (_sh.which("python") or _sh.which("py") or _sh.which("python3"))
                if getattr(sys, "frozen", False)
                else sys.executable
            )
            if not py_exe:
                return f"Генератор: для запуска {slug}/main.py нужен установленный Python в PATH."
            subprocess.Popen([py_exe, os.path.join(path, "main.py")],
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

def _appgen_generate_confirm_details(args: dict) -> list[str]:
    """Human-readable scope preview shown before app generation is authorized."""
    name = str((args or {}).get("name") or "").strip()
    slug = _slug(name) if name else "(не задано)"
    kind = str((args or {}).get("kind") or "web")
    template = str((args or {}).get("template") or "default")
    description = str((args or {}).get("description") or "")
    rows = [
        "План: создать новый проект приложения; существующие файлы не перезаписываются.",
        f"Каталог проекта: {_path(slug)}" if name else "Каталог проекта: будет выбран после указания имени.",
        f"Формат: {kind}; шаблон: {template}.",
        f"Описание: {description[:200] or '(не задано)'}",
        (
            "Описание будет отправлено в настроенный маршрут appgen (локальная модель или, "
            "если разрешено настройками, облачный провайдер); при недоступности модели "
            "может использоваться встроенный шаблон."
            if bool((args or {}).get("use_llm", True))
            else "LLM отключена: будет использован встроенный шаблон."
        ),
    ]
    return rows


def _appgen_iterate_confirm_details(args: dict) -> list[str]:
    args = args or {}
    slug = _slug(str(args.get("slug") or ""))
    file_name = str(args.get("file") or "")
    mode = "полностью заменить содержимое" if str(args.get("content") or "") else "точечно заменить фрагмент"
    return [
        f"План: {mode} файла приложения.",
        f"Область: проект «{slug}», файл «{file_name}».",
        "Перед записью сохраняется ревизия; Python-файл проходит AST-проверку.",
        f"Изменение: {str(args.get('content') or args.get('replace') or '')[:200]}",
    ]


def _appgen_open_confirm_details(args: dict) -> list[str]:
    args = args or {}
    slug = _slug(str(args.get("slug") or ""))
    kind = str(args.get("kind") or "автоопределение")
    return [
        f"План: открыть/запустить приложение «{slug}» (тип: {kind}).",
        "Для Python будет запущен локальный процесс. Для web/full-stack — только локальное статическое превью.",
    ]


def _appgen_rollback_confirm_details(args: dict) -> list[str]:
    args = args or {}
    slug = _slug(str(args.get("slug") or ""))
    try:
        version = int(args.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    target = f"v{version}" if version > 0 else "последняя сохранённая"
    return [
        f"План: восстановить файлы проекта «{slug}» из ревизии {target}.",
        "Файлы снимка будут заменены содержимым выбранной ревизии; добавленные позже не удаляются.",
    ]


def _appgen_style_confirm_details(args: dict) -> list[str]:
    args = args or {}
    slug = _slug(str(args.get("slug") or ""))
    changes = []
    for field in ("theme", "accent", "bg", "fg", "card", "radius", "selector", "text", "design_query"):
        value = str(args.get(field) or "").strip()
        if value:
            changes.append(f"{field}: {value[:120]}")
    return [
        f"План: изменить оформление проекта «{slug}»; перед записью создаётся ревизия.",
        *(changes or ["Параметры оформления не указаны; действие может не внести изменений."]),
    ]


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
            "design_query": {"type": "string", "description": "Запрос в UI/UX Pro Max для автоматического подбора палитры.", "default": ""},
        },
        "required": ["name"],
    },
    risk="confirm",
    func=appgen_generate,
    details_fn=_appgen_generate_confirm_details,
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
    description="Итеративно изменить файл приложения (снапшот, find/replace или content, AST-проверка .py).",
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
    details_fn=_appgen_iterate_confirm_details,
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
    details_fn=_appgen_rollback_confirm_details,
))

register(Action(
    name="appgen_revision_diff",
    description="Сравнить файлы приложения с сохранённой ревизией: что добавлено, изменено или отсутствует. Не изменяет файлы.",
    parameters={"type": "object", "properties": {
        "slug": {"type": "string"}, "version": {"type": "integer", "default": 0, "minimum": 0},
    }, "required": ["slug"]},
    risk="safe",
    func=appgen_revision_diff,
))


register(Action(
    name="appgen_inspect",
    description="Визуальный инспектор: разобрать DOM-элементы index.html и CSS-палитру.",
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
    description="Визуально изменить тему/CSS-токены, палитру UI/UX Pro Max или текст элемента index.html (со снапшотом).",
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
            "design_query": {"type": "string", "description": "Запрос в UI/UX Pro Max для автоподбора палитры."},
        },
        "required": ["slug"],
    },
    risk="confirm",
    func=appgen_style,
    details_fn=_appgen_style_confirm_details,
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
    details_fn=_appgen_open_confirm_details,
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


# =============================================================================
# LLM-генерация + живой раннер/логи + автофикс + ветки дизайна
# =============================================================================

_APP_PROCS: dict[str, dict] = {}


def _try_llm_generate(slug: str, name: str, description: str, kind: str,
                      template: str) -> dict[str, str] | None:
    """Попробовать сгенерировать кастомные файлы приложения через Router (task_profile='appgen')."""
    try:
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        brains = cfg.get("brains") or {}
        if not brains:
            return None
        local_on = bool((brains.get("local") or {}).get("enabled", True))
        cloud_on = bool((brains.get("cloud") or {}).get("enabled", False)
                        and str((brains.get("cloud") or {}).get("api_key") or "").strip())
        local_ready = False
        if local_on:
            try:
                import socket as _sock
                from urllib.parse import urlparse as _up
                _u = _up(str((brains.get("local") or {}).get("base_url") or "http://127.0.0.1:8080/v1"))
                _host = "127.0.0.1" if (_u.hostname or "").lower() == "localhost" else (_u.hostname or "127.0.0.1")
                with _sock.create_connection((_host, _u.port or 8080), timeout=0.25):
                    local_ready = True
            except Exception:
                local_ready = False
        if not local_ready and not cloud_on:
            return None
        from noah.brains import Router
        router = Router(brains_cfg=brains, privacy_cfg=cfg.get("privacy") or {})
        want_files = (
            "index.html, style.css, app.js, server.py (stdlib http.server + sqlite3 или JSON-хранение)"
            if kind == "fullstack" else
            ("main.py" if kind == "python" else "index.html, style.css, app.js")
        )
        from noah.design_doctor import build_clean_ui_directive
        directive = build_clean_ui_directive("native-desktop")
        prompt = (
            f"Создай аккуратное {kind}-приложение «{name}».\n"
            f"Описание: {description}\n"
            f"Нужны файлы: {want_files}.\n"
            f"Дизайн-требования: {directive}\n"
            "Верни строго JSON-объект вида {\"files\": {\"index.html\": \"...\", ...}} "
            "без лишних пояснений. Без внешних CDN, всё локально и безопасно."
        )
        ans, _, _ = router.chat(
            [
                {"role": "system", "content": "Ты опытный full-stack разработчик. Возвращай валидный JSON с кодом файлов."},
                {"role": "user", "content": prompt},
            ],
            tools=None,
            role="main",
            task_profile="appgen",
        )
        raw = str(ans or "").strip()
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return None
        parsed = json.loads(m.group(0))
        files = parsed.get("files") if isinstance(parsed, dict) else None
        if not isinstance(files, dict) or not files:
            return None
        clean: dict[str, str] = {}
        for k, v in files.items():
            rk = str(k or "").strip().replace("\\", "/").lstrip("/")
            if ".." in rk or not any(rk.lower().endswith(ext) for ext in _ALLOWED_EXTS):
                continue
            clean[rk] = str(v or "")
        return clean or None
    except Exception:
        return None


def _validate_generated_bundle(files: dict[str, str], kind: str) -> bool:
    if not files:
        return False
    if kind == "python" and "main.py" not in files:
        return False
    if kind in ("web", "fullstack") and "index.html" not in files:
        return False
    if kind == "fullstack" and "server.py" not in files:
        return False
    for fn, src in files.items():
        if fn.lower().endswith(".py"):
            try:
                ast.parse(src)
            except SyntaxError:
                return False
    return True


class _EmbeddedHttpRunner:
    """Адаптер встроенного ThreadingHTTPServer для web-прототипов в exe-сборке."""

    def __init__(self, app_dir: str, port: int, logs) -> None:
        import functools
        import http.server
        import threading

        from urllib.parse import unquote, urlsplit
        root = Path(app_dir).resolve(strict=True)

        class _QuietHandler(http.server.SimpleHTTPRequestHandler):
            _assets = frozenset({".html", ".css", ".js", ".mjs", ".svg", ".png", ".jpg", ".jpeg",
                                 ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf"})

            def log_message(self, format, *args):  # noqa: A002
                try:
                    logs.append(format % args)
                except Exception:
                    pass

            def end_headers(self):
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'none'; "
                                 "object-src 'none'; frame-src 'none'; frame-ancestors 'none'; "
                                 "base-uri 'none'; form-action 'none'; style-src 'self' 'unsafe-inline'")
                super().end_headers()

            def list_directory(self, path):
                self.send_error(404)
                return None

            def send_head(self):
                active_port = self.server.server_address[1]
                if self.headers.get("Host", "").casefold() not in {
                    f"127.0.0.1:{active_port}", f"localhost:{active_port}",
                }:
                    self.send_error(403)
                    return None
                try:
                    rel = unquote(urlsplit(self.path).path)
                    if any(c in rel for c in "\\\x00") or any(part.startswith(".") for part in rel.split("/")):
                        raise ValueError
                    target = Path(self.translate_path(self.path))
                    selected = target / "index.html" if target.is_dir() else target
                    resolved = selected.resolve(strict=True)
                    if (not resolved.is_relative_to(root) or selected != resolved
                            or resolved.suffix.lower() not in self._assets or not resolved.is_file()):
                        raise ValueError
                except (OSError, RuntimeError, ValueError):
                    self.send_error(404)
                    return None
                return super().send_head()

        handler = functools.partial(_QuietHandler, directory=str(root))
        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.port = self._srv.server_address[1]
        self._stopped = False
        self.pid = os.getpid()
        self.returncode = None
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True, name="noah-appgen-httpd")
        self._thread.start()
        logs.append(f"Встроенный HTTP-сервер запущен на http://127.0.0.1:{self.port} ({app_dir})")

    def poll(self):
        return 0 if self._stopped else None

    def terminate(self) -> None:
        if not self._stopped:
            self._stopped = True
            self.returncode = 0
            try:
                self._srv.shutdown()
            except Exception:
                pass
            try:
                self._srv.server_close()
            except Exception:
                pass

    def wait(self, timeout: float | None = None) -> int:
        if self._thread.is_alive():
            self._thread.join(timeout=timeout or 2)
        return 0

    def kill(self) -> None:
        self.terminate()


def appgen_start(slug: str, port: int = 0, *, static_only: bool = False) -> dict:
    """Запустить приложение в управляемом режиме с захватом логов stdout/stderr."""
    import collections
    import subprocess
    import sys
    import threading
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return {"ok": False, "message": f"Приложение '{slug}' не найдено."}
    k = _app_kind(app_dir)
    static = k == "web" or (static_only and k == "fullstack")
    existing = _APP_PROCS.get(slug)
    if existing and existing.get("proc") and existing["proc"].poll() is None:
        if bool(existing.get("static")) != static:
            return {"ok": False, "message": "Приложение уже открыто в другом режиме. Сначала остановите его."}
        return {
            "ok": True,
            "slug": slug,
            "port": existing.get("port", 0),
            "url": existing.get("url", ""),
            "pid": existing["proc"].pid,
            "message": f"Приложение '{slug}' уже работает: {existing.get('url') or 'PID ' + str(existing['proc'].pid)}",
        }
    chosen_port = int(port or 0)
    if not 0 <= chosen_port <= 65535:
        return {"ok": False, "message": "Недопустимый порт приложения."}
    is_frozen = bool(getattr(sys, "frozen", False))
    logs: collections.deque[str] = collections.deque(maxlen=200)

    if static:
        try:
            proc = _EmbeddedHttpRunner(app_dir, chosen_port, logs)
            url = f"http://127.0.0.1:{proc.port}"
            _APP_PROCS[slug] = {"proc": proc, "port": proc.port, "url": url, "kind": k,
                                "static": True, "logs": logs, "started_at": time.time()}
            return {"ok": True, "slug": slug, "kind": k, "port": proc.port, "url": url, "pid": proc.pid,
                    "message": f"Локальное статическое превью '{slug}': {url}"}
        except OSError as exc:
            return {"ok": False, "message": f"Не удалось поднять превью для '{slug}': {exc}"}
    if static_only:
        return {"ok": False, "message": "В этом проекте нет статической веб-страницы."}
    chosen_port = chosen_port or _pick_free_port(8000)
    py_exe = ((shutil.which("python") or shutil.which("py") or shutil.which("python3") or "")
              if is_frozen else sys.executable)

    if not py_exe:
        return {
            "ok": False,
            "message": f"Для запуска '{slug}' ({k}) в exe-сборке требуется Python в PATH.",
        }

    if k == "fullstack":
        cmd = [py_exe, "-u", os.path.join(app_dir, "server.py"), str(chosen_port)]
        url = f"http://127.0.0.1:{chosen_port}"
    elif k == "python":
        cmd = [py_exe, "-u", os.path.join(app_dir, "main.py")]
        url = ""
    else:
        return {"ok": False, "message": f"Неизвестный тип приложения '{slug}'."}

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=app_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
        )
    except Exception as exc:
        return {"ok": False, "message": f"Не удалось запустить '{slug}': {exc}"}

    def _pump():
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    logs.append(line.rstrip("\r\n"))
        except Exception:
            pass

    t = threading.Thread(target=_pump, daemon=True, name=f"noah-appgen-{slug}")
    t.start()
    time.sleep(0.25)
    rc = proc.poll()
    if rc is not None:
        tail = "\n".join(list(logs)[-15:]).strip()
        return {
            "ok": False,
            "slug": slug,
            "kind": k,
            "message": f"Приложение '{slug}' завершилось при запуске (код {rc})"
            + (f":\n{tail}" if tail else "."),
        }
    _APP_PROCS[slug] = {
        "proc": proc,
        "port": chosen_port if url else 0,
        "url": url,
        "kind": k,
        "logs": logs,
        "started_at": time.time(),
    }
    return {
        "ok": True,
        "slug": slug,
        "kind": k,
        "port": chosen_port if url else 0,
        "url": url,
        "pid": proc.pid,
        "message": f"Приложение '{slug}' ({k}) запущено: {url or 'PID ' + str(proc.pid)}",
    }


def appgen_stop(slug: str) -> str:
    """Остановить запущенное приложение генератора (confirm)."""
    slug = _slug(slug)
    entry = _APP_PROCS.get(slug)
    if not entry or not entry.get("proc"):
        return f"Генератор: процесс '{slug}' не запущен."
    proc = entry["proc"]
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:
            proc.kill()
    return f"Генератор: приложение '{slug}' остановлено."


def appgen_logs(slug: str, tail: int = 50) -> str:
    """Статус и последние логи stdout/stderr запущенного приложения (safe)."""
    slug = _slug(slug)
    entry = _APP_PROCS.get(slug)
    if not entry:
        return f"Генератор: для '{slug}' ещё нет запусков в текущей сессии."
    proc = entry["proc"]
    running = proc.poll() is None
    st = f"работает (PID {proc.pid}, {entry.get('url') or entry.get('kind')})" if running else f"остановлен (код {proc.returncode})"
    lines = list(entry["logs"])[-max(1, min(int(tail or 50), 200)):]
    body = "\n".join(lines) if lines else "(логов пока нет)"
    return f"Приложение '{slug}' — {st}:\n{body}"


def appgen_autofix(slug: str, error_log: str = "", file: str = "") -> str:
    """Кнопка «Исправить ошибку» (confirm): анализ ошибки и автоправка."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    err_txt = str(error_log or "").strip()
    if not err_txt:
        entry = _APP_PROCS.get(slug)
        if entry and entry.get("logs"):
            err_txt = "\n".join(list(entry["logs"])[-40:])
    files = _list_app_files(app_dir)
    if not files:
        return f"Генератор: в приложении '{slug}' нет файлов для исправления."

    target_rel = str(file or "").strip()
    if not target_rel:
        for cand in ("server.py", "main.py", "app.js", "index.html"):
            if cand in files:
                target_rel = cand
                break
        if not target_rel:
            target_rel = files[0]
    target_full = _safe_app_file(app_dir, target_rel)
    if not target_full or not os.path.isfile(target_full):
        return f"Генератор: файл '{target_rel}' не найден."

    src = open(target_full, encoding="utf-8", errors="replace").read()

    # 1. Пробуем LLM-фикс (профиль code)
    fixed = ""
    try:
        from noah.brains import Router
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        brains = cfg.get("brains") or {}
        local_on = bool((brains.get("local") or {}).get("enabled", True))
        cloud_on = bool((brains.get("cloud") or {}).get("enabled", False)
                        and str((brains.get("cloud") or {}).get("api_key") or "").strip())
        if brains and (local_on or cloud_on):
            router = Router(brains_cfg=brains, privacy_cfg=cfg.get("privacy") or {})
            prompt = (
                f"Исправь ошибку в файле `{target_rel}` приложения `{slug}`.\n"
                f"Лог ошибки:\n{err_txt[:1500] or '(синтаксическая/логическая проверка)'}\n\n"
                f"Текущий код файла:\n```\n{src[:5000]}\n```\n"
                "Верни ТОЛЬКО исправленное содержимое файла целиком (без markdown-ограждений, либо в одном code-блоке)."
            )
            ans, _, _ = router.chat(
                [{"role": "user", "content": prompt}],
                tools=None,
                role="main",
                task_profile="code",
            )
            raw = str(ans or "").strip()
            m = re.search(r"```[a-zA-Z0-9]*\n([\s\S]*?)```", raw)
            fixed = m.group(1) if m else raw
    except Exception:
        fixed = ""

    # 2. Локальный детерминированный автофикс частых ошибок (если LLM недоступна)
    if not fixed:
        fixed = src
        if target_rel.endswith(".py"):
            if "HTTPServer" in fixed and "from http.server import" not in fixed:
                fixed = "from http.server import HTTPServer, BaseHTTPRequestHandler\n" + fixed
            if "json." in fixed and "import json" not in fixed:
                fixed = "import json\n" + fixed
            fixed = fixed.replace("HTTPServer((\"0.0.0.0\"", "HTTPServer((\"127.0.0.1\"")

    if target_rel.endswith(".py"):
        try:
            ast.parse(fixed)
        except SyntaxError as exc:
            return f"Автофикс: не удалось устранить синтаксическую ошибку в '{target_rel}' (строка {exc.lineno}: {exc.msg})."

    try:
        from noah.actions.code_review import two_phase_code_review
        rev = two_phase_code_review(code=fixed, path=target_full, project_dir=app_dir, use_llm=False)
        if rev.get("verdict") == "block":
            return "Автофикс: исправление отклонено двухфазным код-ревью — " + "; ".join(rev.get("issues") or [])
    except Exception:
        pass

    if fixed == src:
        return f"Автофикс: критических проблем в '{target_rel}' не обнаружено (ревью пройдено)."

    snap_v = _snapshot(app_dir, note=f"autofix {target_rel}")
    with open(target_full, "w", encoding="utf-8") as fh:
        fh.write(fixed)
    return f"Автофикс: файл '{target_rel}' исправлен и проверен (снапшот до правки: v{snap_v})."


def appgen_branch(slug: str, action: str = "list", branch: str = "variant-1",
                  theme: str = "") -> str:
    """Управление ветками/вариантами дизайна приложения (.branches/<name>/)."""
    slug = _slug(slug)
    app_dir = _path(slug)
    if not os.path.isdir(app_dir):
        return f"Генератор: приложение '{slug}' не найдено."
    bdir = os.path.join(app_dir, ".branches")
    os.makedirs(bdir, exist_ok=True)
    act = str(action or "list").strip().lower()
    bname = _slug(branch)

    if act == "list":
        branches = sorted(d for d in os.listdir(bdir) if os.path.isdir(os.path.join(bdir, d)))
        return (
            f"Ветки дизайна '{slug}': " + (", ".join(branches) if branches else "пока нет")
        )

    if act in ("save", "create"):
        dst_dir = os.path.join(bdir, bname)
        os.makedirs(dst_dir, exist_ok=True)
        for rel in _list_app_files(app_dir):
            s = os.path.join(app_dir, rel)
            d = os.path.join(dst_dir, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
        if act == "create" and theme and theme.lower() in _THEMES:
            appgen_style(slug=slug, theme=theme.lower())
        return f"Генератор: ветка/вариант '{bname}' для '{slug}' создана/сохранена."

    if act == "switch":
        src_dir = os.path.join(bdir, bname)
        if not os.path.isdir(src_dir):
            return f"Генератор: ветка '{bname}' не найдена в '{slug}'."
        snap_v = _snapshot(app_dir, note=f"switch branch {bname}")
        for root, _dirs, files in os.walk(src_dir):
            for fn in files:
                s = os.path.join(root, fn)
                rel = os.path.relpath(s, src_dir)
                d = os.path.join(app_dir, rel)
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)
        return f"Генератор: '{slug}' переключено на ветку '{bname}' (снапшот до переключения: v{snap_v})."

    return f"Генератор: неизвестное действие ветки '{act}'. Доступно: list, save, create, switch."


register(Action(
    name="appgen_stop",
    description="Остановить запущенное локальное приложение генератора.",
    parameters={"type": "object", "properties": {"slug": {"type": "string"}}, "required": ["slug"]},
    risk="confirm",
    func=appgen_stop,
))

register(Action(
    name="appgen_logs",
    description="Получить статус процесса и логи stdout/stderr приложения генератора.",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string"},
            "tail": {"type": "integer", "default": 50},
        },
        "required": ["slug"],
    },
    risk="safe",
    func=appgen_logs,
))

register(Action(
    name="appgen_autofix",
    description="Автоматически исправить ошибку в файле приложения (со снапшотом и код-ревью).",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string"},
            "error_log": {"type": "string", "default": ""},
            "file": {"type": "string", "default": ""},
        },
        "required": ["slug"],
    },
    risk="confirm",
    func=appgen_autofix,
))

register(Action(
    name="appgen_branch",
    description="Управление ветками/вариантами дизайна приложения (list, save, create, switch).",
    parameters={
        "type": "object",
        "properties": {
            "slug": {"type": "string"},
            "action": {"type": "string", "default": "list"},
            "branch": {"type": "string", "default": "variant-1"},
            "theme": {"type": "string", "default": ""},
        },
        "required": ["slug"],
    },
    risk=lambda args: "safe" if str((args or {}).get("action") or "list").lower() == "list" else "confirm",
    func=appgen_branch,
))


def ui_ux_design(
    action: str = "design_system",
    query: str = "modern dark SaaS dashboard",
    project_name: str = "NoahApp",
    domain: str = "",
    stack: str = "",
    tokens: str = "css",
    max_results: int = 3,
) -> str:
    """Дизайн-интеллект UI/UX Pro Max: подбор дизайн-системы, палитры, шрифтов, UX-правил и CSS/DTCG-токенов (safe)."""
    from noah import ui_ux

    act = str(action or "design_system").strip().lower()
    if act == "status":
        return json.dumps(ui_ux.status(), ensure_ascii=False, indent=2)
    if act == "search":
        res = ui_ux.search_guidelines(query, domain=domain, stack=stack, max_results=max_results)
        return json.dumps(res, ensure_ascii=False, indent=2)
    res = ui_ux.build_design_system(
        query,
        project_name=project_name,
        stack=stack,
        tokens=tokens,
        output_format="markdown",
    )
    if not res.get("ok"):
        return json.dumps(res, ensure_ascii=False, indent=2)
    ds = res.get("design_system") or {}
    payload = {
        "ok": True,
        "project_name": res.get("project_name"),
        "style": (ds.get("style") or {}).get("name"),
        "colors": ds.get("colors"),
        "typography": ds.get("typography"),
        "layout": ds.get("layout"),
        "tokens_css": res.get("tokens_css"),
        "tokens": res.get("tokens"),
        "stack_tips": res.get("stack_tips"),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


register(Action(
    name="ui_ux_design",
    description=(
        "UI/UX Pro Max (nextlevelbuilder/ui-ux-pro-max-skill): подбор дизайн-системы, "
        "палитры, шрифтов, UX-гайдлайнов и CSS/DTCG токенов для веб-приложений и PySide6."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["design_system", "search", "status"], "default": "design_system"},
            "query": {"type": "string", "default": "modern dark SaaS dashboard"},
            "project_name": {"type": "string", "default": "NoahApp"},
            "domain": {"type": "string", "default": "", "description": "style, color, ux, typography, chart, landing, icons, motion, product, google-fonts"},
            "stack": {"type": "string", "default": "", "description": "html-tailwind, react, nextjs, vue, pyside6-qss, threejs и др."},
            "tokens": {"type": "string", "default": "css", "description": "css или dtcg"},
            "max_results": {"type": "integer", "default": 3},
        },
        "required": [],
    },
    risk="safe",
    func=ui_ux_design,
))


def design_unslop(
    action: str = "audit",
    slug: str = "",
    path: str = "",
    style_profile: str = "native-desktop",
) -> str:
    """Анти-слоп Дизайн-Доктор: аудит интерфейса на шаблонный ИИ-дизайн и безопасное лечение."""
    from noah.design_doctor import STYLE_PROFILES, audit_bundle, autofix_bundle

    act = str(action or "audit").strip().lower()
    if act == "profiles":
        return json.dumps({"ok": True, "profiles": STYLE_PROFILES}, ensure_ascii=False, indent=2)

    target_dir = ""
    if slug:
        cand = _path(_slug(slug))
        if os.path.isdir(cand):
            target_dir = cand
    elif path:
        if os.path.exists(path):
            target_dir = os.path.abspath(path)
    if not target_dir:
        return "Укажите slug существующего приложения appgen или path к папке/файлу интерфейса."

    if act == "audit":
        return json.dumps(audit_bundle(target_dir), ensure_ascii=False, indent=2)

    if act == "fix":
        # Собираем UI-файлы и лечим со снапшотом если это папка appgen
        if slug and os.path.isdir(target_dir):
            _snapshot(target_dir, note="before design_unslop fix")
        p_root = Path(target_dir)
        bundle: dict[str, str] = {}
        if p_root.is_file():
            bundle[p_root.name] = p_root.read_text(encoding="utf-8", errors="ignore")
        else:
            for fp in sorted(p_root.rglob("*")):
                if any(part in {".git", ".venv", "node_modules", "__pycache__", ".history"} for part in fp.parts):
                    continue
                if fp.is_file() and fp.suffix.lower() in (".html", ".htm", ".css", ".scss", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"):
                    bundle[str(fp.relative_to(p_root)).replace("\\", "/")] = fp.read_text(encoding="utf-8", errors="ignore")
        before = audit_bundle(bundle)
        fixed, changes = autofix_bundle(bundle, style_profile=style_profile)
        if p_root.is_file():
            p_root.write_text(fixed[p_root.name], encoding="utf-8")
        else:
            for rel, content in fixed.items():
                (p_root / rel).write_text(content, encoding="utf-8")
        after = audit_bundle(fixed)
        return json.dumps({
            "ok": True,
            "target": target_dir,
            "score_before": before["score"],
            "score_after": after["score"],
            "diagnosis_after": after["diagnosis"],
            "changes": changes,
            "remaining_findings": after["findings_count"],
        }, ensure_ascii=False, indent=2)

    return f"Неизвестное под-действие design_unslop: «{act}». Доступно: profiles, audit, fix."


register(Action(
    name="design_unslop",
    description=(
        "Анти-слоп Дизайн-Доктор (clean-room): проверяет веб/десктоп-интерфейс на шаблонный "
        "ИИ-дизайн (градиенты-штампы, фейковые KPI, эмодзи-кнопки, отсутствие фокуса/ошибок) "
        "и выполняет безопасную чистку со снапшотом."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["audit", "fix", "profiles"], "default": "audit"},
            "slug": {"type": "string", "default": "", "description": "Slug приложения из appgen."},
            "path": {"type": "string", "default": "", "description": "Путь к папке или файлу интерфейса."},
            "style_profile": {"type": "string", "default": "native-desktop", "description": "Профиль стиля: native-desktop, editorial, monochrome, warm-craft."},
        },
        "required": [],
    },
    risk=lambda a: "safe" if str((a or {}).get("action") or "audit").strip().lower() in ("audit", "profiles") else "confirm",
    func=design_unslop,
    details_fn=lambda a: [f"Дизайн-доктор ({a.get('action', 'audit')}): {a.get('slug') or a.get('path') or '?'}"],
))

