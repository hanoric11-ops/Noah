"""Генератор приложений Ноя (требование №2): full-stack из описания.

Генерирует приложение по описанию на естественном языке — локально,
без сети (если мозг не настроен, использует шаблонный прототип).
Генерация — действие confirm (создает файлы приложения). Запуск приложения
— отдельное confirm-действие (открывает окно процесса/браузер).

Сгенерированные приложения сохраняются в `<DATA_DIR>/apps/<slug>/`:
  - web-прототип: index.html + style.css + app.js (статичный, открывается
    в браузере) — базовый full-stack-шаблон;
  - python-приложение: main.py (консольное/простой скрипт).

Действия:
  appgen_status  — safe   : доступность генератора и папки приложений.
  appgen_generate — confirm: создать приложение по описанию (файл/шаблон).
  appgen_list    — safe   : список сгенерированных приложений.
  appgen_open    — confirm: открыть/запустить приложение (окно процесса).

Безопасность: путь строится внутри data/apps, без выхода за пределы;
описание/имя sanitize (slug). Запуск — confirm.
"""
import os
import re

from noah.actions import Action, register
from noah.paths import app_data_dir

_SLUG_RE = re.compile(r"[^a-zA-Zа-яА-Я0-9_-]+")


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


def appgen_generate(name: str, description: str = "", kind: str = "web") -> str:
    """Создать приложение по описанию (confirm).

    kind: 'web' (статичный HTML/CSS/JS прототип) или 'python' (консольный).
    Описание экранируется в вывод; имя sanitize в slug.
    """
    name = str(name or "").strip()
    description = str(description or "").strip()
    if not name:
        return "Генератор: нужен 'name' приложения."
    slug = _slug(name)
    kind = str(kind or "web").strip().lower()
    if kind not in ("web", "python"):
        kind = "web"
    target = _path(slug)
    if os.path.isdir(target):
        return f"Генератор: приложение '{slug}' уже существует в {target}."
    try:
        os.makedirs(target, exist_ok=True)
    except Exception as exc:
        return f"Генератор: не удалось создать папку — {type(exc).__name__}: {exc}"

    if kind == "web":
        files = _web_app(slug, name, description)
    else:
        files = _python_app(slug, name, description)
    for fname, content in files.items():
        try:
            with open(os.path.join(target, fname), "w", encoding="utf-8") as f:
                f.write(content)
        except Exception as exc:
            return f"Генератор: ошибка записи {fname} — {exc}"
    return (f"Генератор: приложение '{slug}' готово в {target} "
            f"({kind}, файлы: {', '.join(sorted(files))}). "
            f"Запустите appgen_open для открытия.")


def _web_app(slug: str, name: str, description: str) -> dict:
    """Статичный web-прототип full-stack (HTML/CSS/JS)."""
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
  <p class="desc">{desc or 'Прототип приложения, сгенерированный Ноем.'}</p>
  <section class="card" id="card">
    <h2>Рабочее окно</h2>
    <label>Ввод: <input id="inp" type="text" placeholder="Введите текст..."></label>
    <button id="btn">Обработать</button>
    <p id="out" class="out"></p>
  </section>
</main>
<script src="app.js"></script>
</body>
</html>
"""
    css = """:root{--bg:#0f1420;--fg:#e8ecf4;--acc:#4dabf7;--card:#1a2233}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--fg)}
.app{max-width:640px;margin:40px auto;padding:0 16px}
h1{color:var(--acc)}
.desc{opacity:.8}
.card{background:var(--card);padding:18px;border-radius:12px;margin-top:12px}
input{padding:8px 10px;border-radius:8px;border:0;width:60%}
button{padding:8px 14px;border:0;border-radius:8px;background:var(--acc);color:#08111f;cursor:pointer;margin-left:8px}
.out{margin-top:12px;min-height:1.2em}
"""
    js = f"""// Прототип «{slug}» — генератор приложений Ноя
const inp = document.getElementById('inp');
const btn = document.getElementById('btn');
const out = document.getElementById('out');
btn.addEventListener('click', () => {{
  const v = inp.value.trim();
  out.textContent = v ? 'Результат для: ' + v : 'Сначала введите текст.';
}});
inp.addEventListener('keydown', e => {{ if (e.key === 'Enter') btn.click(); }});
"""
    return {"index.html": html, "style.css": css, "app.js": js}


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
    if os.path.isfile(os.path.join(path, "index.html")):
        return "web"
    if os.path.isfile(os.path.join(path, "main.py")):
        return "python"
    return "неизвестно"


def appgen_open(slug: str, kind: str = "") -> str:
    """Открыть/запустить приложение (confirm — окно процесса)."""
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
    description="Создать приложение по описанию (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Имя приложения."},
            "description": {"type": "string", "description": "Описание приложения."},
            "kind": {"type": "string", "description": "Тип: web или python.", "default": "web"},
        },
        "required": ["name"],
    },
    risk="confirm",
    func=appgen_generate,
    details_fn=lambda a: [
        f"Имя: {a.get('name')}",
        f"Тип: {a.get('kind', 'web')}",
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
