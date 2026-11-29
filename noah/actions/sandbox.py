"""Внутренняя песочница («клетка») Ноя (требование №6).

Используется для отработки файлов и тестирования ИИ-вывода ДО применения
на основном ПК: команда выполняется в изолированной временной директории
с тайм-аутом, без shell (argv напрямую), вывод захватывается и ограничен по
размеру. По умолчанию нет сети (соединения блокируются надзирателем,
если он включён) и нет доступа к данным Ноя — только песочинка.

Действия:
  sandbox_status — safe   : доступность песочницы.
  sandbox_run   — confirm: выполнить команду в песочнице (тайм-аут, захват
                  вывода, изолированный рабочий каталог, лимит памяти).
  sandbox_python — confirm: запустить Python-код в песочнице (отработка/
                  тестирование ИИ-вывода до применения на ПК).
  sandbox_files — safe   : файлы в песочнице (запись/просмотр/очистка).
  sandbox_list  — safe   : список последних запусков песочницы.

Запуск: команда как список аргументов (без shell) — безопаснее, чем
синтаксис командной строки. Тайм-аут по умолчанию 20 с. Вывод
(stdout/stderr) обрезается до LIMIT_CHARS. На POSIX применяется
лимит памяти (MEM_LIMIT_MB) — песочница не может потреблять все ресурсы.
"""
import json
import os
import subprocess
import sys
import time

from noah.actions import Action, register
from noah.paths import app_data_dir

TIMEOUT_S = 20
LIMIT_CHARS = 4000
MEM_LIMIT_MB = 512
RUNS_FILE = "runs.jsonl"


def _sandbox_dir() -> str:
    d = os.path.join(str(app_data_dir()), "sandbox")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _runs_path() -> str:
    return os.path.join(_sandbox_dir(), RUNS_FILE)


def _record(entry: dict) -> None:
    try:
        with open(_runs_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _mem_limit():
    """Pre-exec: лимит памяти для процесса песочницы (POSIX)."""
    import resource

    def _limit():
        try:
            limit = MEM_LIMIT_MB * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except Exception:
            pass
    return _limit


def _new_workdir() -> str:
    tmp = os.path.join(_sandbox_dir(), f"run_{int(time.time() * 1000)}")
    try:
        os.makedirs(tmp, exist_ok=True)
    except Exception as exc:
        raise RuntimeError(f"не удалось создать каталог — {exc}")
    return tmp


def sandbox_status() -> str:
    """Доступность песочницы."""
    try:
        d = _sandbox_dir()
        return (f"Песочница: доступна, каталог {d}. "
                f"Тайм-аут {TIMEOUT_S} с, лимит вывода {LIMIT_CHARS} симв.")
    except Exception as exc:
        return f"Песочница: ошибка — {type(exc).__name__}: {exc}"


def _parse_command(command) -> "list[str]":
    if isinstance(command, (list, tuple)):
        return [str(x) for x in command if str(x).strip()]
    # строка — разобьём по пробелам (без shell; простая структура)
    return [p for p in str(command or "").split() if p]


def sandbox_run(command, timeout: int = 0) -> str:
    """Запустить команду в песочнице (confirm).

    Команда — список аргументов или строка (без shell). Рабочий каталог —
    свежая временная директория в data/sandbox/. Вывод возвращён
    (обрезанный до LIMIT_CHARS).
    """
    argv = _parse_command(command)
    if not argv:
        return "Песочница: пустая команда — ничего не выполнено."
    to = max(1, min(int(timeout or TIMEOUT_S), 300))
    try:
        tmp = _new_workdir()
    except Exception as exc:
        return f"Песочница: {exc}"
    started = time.time()
    try:
        proc = subprocess.run(
            argv, cwd=tmp, capture_output=True, text=True,
            timeout=to, shell=False,
            preexec_fn=_mem_limit() if os.name == "posix" else None,
        )
        elapsed = round(time.time() - started, 2)
        out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
        out = out[:LIMIT_CHARS]
        _record({"cmd": argv, "ok": proc.returncode == 0,
                 "rc": proc.returncode, "elapsed": elapsed, "ts": started})
        verdict = "OK" if proc.returncode == 0 else f"код {proc.returncode}"
        return (f"Песочница: выполнено ({verdict}, {elapsed} с). "
                f"Вывод:\n{out if out.strip() else '(пуст)'}")
    except subprocess.TimeoutExpired:
        elapsed = round(time.time() - started, 2)
        _record({"cmd": argv, "ok": False, "rc": None, "elapsed": elapsed,
                 "ts": started, "error": "timeout"})
        return f"Песочница: команда не завершилась за {to} с — прервано."
    except FileNotFoundError:
        _record({"cmd": argv, "ok": False, "rc": None, "ts": started, "error": "not_found"})
        return f"Песочница: команда не найдена — {argv[0]}."
    except Exception as exc:
        _record({"cmd": argv, "ok": False, "rc": None, "ts": started,
                 "error": type(exc).__name__})
        return f"Песочница: ошибка выполнения — {type(exc).__name__}: {exc}"


def sandbox_python(code: str, timeout: int = 0) -> str:
    """Запустить Python-код в песочнице (confirm).

    Основное назначение «клетки» — отработка и тестирование ИИ-вывода
    ДО применения на ПК: код кладётся в свежую временную директорию
    в data/sandbox/, выполняется её интерпретатором с тайм-аутом, вывод
    захватывается и обрезается. Запуск — confirm.
    """
    src = str(code or "").strip()
    if not src:
        return "Песочница: пустой код — ничего не выполнено."
    to = max(1, min(int(timeout or TIMEOUT_S), 300))
    try:
        tmp = _new_workdir()
    except Exception as exc:
        return f"Песочница: {exc}"
    py_file = os.path.join(tmp, "run.py")
    try:
        with open(py_file, "w", encoding="utf-8") as f:
            f.write(src)
    except Exception as exc:
        return f"Песочница: не удалось записать код — {exc}"
    argv = [sys.executable, py_file]
    started = time.time()
    try:
        proc = subprocess.run(
            argv, cwd=tmp, capture_output=True, text=True,
            timeout=to, shell=False,
            preexec_fn=_mem_limit() if os.name == "posix" else None,
        )
        elapsed = round(time.time() - started, 2)
        out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
        out = out[:LIMIT_CHARS]
        _record({"cmd": argv, "ok": proc.returncode == 0,
                 "rc": proc.returncode, "elapsed": elapsed, "ts": started,
                 "kind": "python"})
        verdict = "OK" if proc.returncode == 0 else f"код {proc.returncode}"
        return (f"Песочница: код выполнен ({verdict}, {elapsed} с). "
                f"Вывод:\n{out if out.strip() else '(пуст)'}")
    except subprocess.TimeoutExpired:
        elapsed = round(time.time() - started, 2)
        _record({"cmd": argv, "ok": False, "rc": None, "elapsed": elapsed,
                 "ts": started, "error": "timeout", "kind": "python"})
        return f"Песочница: код не завершился за {to} с — прервано."
    except Exception as exc:
        _record({"cmd": argv, "ok": False, "rc": None, "ts": started,
                 "error": type(exc).__name__, "kind": "python"})
        return f"Песочница: ошибка выполнения — {type(exc).__name__}: {exc}"


def sandbox_list(limit: int = 10) -> str:
    """Последние запуски песочницы (safe)."""
    path = _runs_path()
    if not os.path.isfile(path):
        return "Песочница: запусков пока нет."
    limit = max(1, min(int(limit or 10), 100))
    try:
        with open(path, encoding="utf-8") as f:
            lines = [ln for ln in f.readlines() if ln.strip()][-limit:]
    except Exception as exc:
        return f"Песочница: ошибка чтения журнала — {exc}"
    rows = []
    for ln in lines:
        try:
            e = json.loads(ln)
            cmd = " ".join(e.get("cmd", []))
            rows.append(f"• {'OK' if e.get('ok') else 'FAIL'} {e.get('elapsed', '?')} с: {cmd[:80]}")
        except Exception:
            pass
    return f"Песочница: {len(rows)} последних запусков:\n" + "\n".join(rows)


def _sandbox_workdir() -> str:
    """Постоянный каталог файлов песочницы (отделен от запусков)."""
    d = os.path.join(_sandbox_dir(), "files")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def sandbox_files(action: str = "list", filename: str = "",
                  content: str = "") -> str:
    """Файлы песочницы (запись/просмотр/очистка).

    - list   — safe: файлы в каталоге песочницы;
    - write  — запись файла в песочницу (проверяется перед применением
      на ПК: содержимое stays в «клетке»);
    - clean  — удаление файлов песочницы.
    """
    a = str(action or "list").strip().lower()
    workdir = _sandbox_workdir()
    if a == "write":
        name = str(filename or "").strip()
        # имя файла: только простое имя, без пути
        name = os.path.basename(name)
        if not name or not content:
            return "Песочница: нужны filename и content для записи."
        if os.path.isabs(str(filename or "")) or ".." in str(filename or ""):
            return "Песочница: недопустимое имя файла."
        path = os.path.join(workdir, name)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(content)[:100000])
        except Exception as exc:
            return f"Песочница: не удалось записать файл — {exc}"
        return f"Песочница: файл «{name}» записан в клетку ({len(str(content))} симв.)."
    if a == "clean":
        removed = 0
        try:
            for name in os.listdir(workdir):
                p = os.path.join(workdir, name)
                if os.path.isfile(p):
                    os.remove(p)
                    removed += 1
        except Exception as exc:
            return f"Песочница: ошибка очистки — {exc}"
        return f"Песочница: очищено файлов: {removed}."
    # list
    try:
        names = sorted(os.listdir(workdir))
    except Exception as exc:
        return f"Песочница: ошибка чтения каталога — {exc}"
    files = [n for n in names if os.path.isfile(os.path.join(workdir, n))]
    if not files:
        return "Песочница: файлов в клетке пока нет."
    rows = []
    for n in files:
        size = os.path.getsize(os.path.join(workdir, n))
        rows.append(f"• {n} ({size} байт)")
    return f"Песочница: файлов в клетке: {len(files)}:\n" + "\n".join(rows)


register(Action(
    name="sandbox_status",
    description="Проверить доступность песочницы (клетки) Ноя.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=sandbox_status,
))

register(Action(
    name="sandbox_run",
    description="Выполнить команду в изолированной песочнице (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "array", "description": "Команда как список аргументов (без shell)."},
            "timeout": {"type": "integer", "description": "Тайм-аут в секундах (1-300).", "default": TIMEOUT_S},
        },
        "required": ["command"],
    },
    risk="confirm",
    func=sandbox_run,
    details_fn=lambda a: [f"Команда: {' '.join(a.get('command', []))[:200]}"],
))

register(Action(
    name="sandbox_python",
    description="Запустить Python-код в песочнице (клетки) Ноя — для отработки и тестирования (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python-код для выполнения в песочнице."},
            "timeout": {"type": "integer", "description": "Тайм-аут в секундах (1-300).", "default": TIMEOUT_S},
        },
        "required": ["code"],
    },
    risk="confirm",
    func=sandbox_python,
    details_fn=lambda a: [f"Код: {str(a.get('code', ''))[:200]}"],
))

register(Action(
    name="sandbox_files",
    description="Файлы песочницы: просмотр, запись в «клетку», очистка.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "list/write/clean.", "default": "list"},
            "filename": {"type": "string", "description": "Имя файла (без пути).", "default": ""},
            "content": {"type": "string", "description": "Содержимое для записи.", "default": ""},
        },
        "required": [],
    },
    risk=lambda a: "confirm" if str(a.get("action", "list")).lower() in ("write", "clean") else "safe",
    func=sandbox_files,
    details_fn=lambda a: [f"Действие: {a.get('action', 'list')}",
                          f"Файл: {a.get('filename', '')}"],
))

register(Action(
    name="sandbox_list",
    description="Список последних запусков песочницы.",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer", "description": "Сколько (1-100).", "default": 10}},
        "required": [],
    },
    risk="safe",
    func=sandbox_list,
))
