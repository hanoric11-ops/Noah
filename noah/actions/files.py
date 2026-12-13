"""Действия Ной: файлы, папки, система. Фаза 1.

Безопасность:
  • delete_to_trash удаляет ТОЛЬКО в корзину (восстановимо);
  • перезапись существующих файлов запрещена без явного параметра append/разрешения;
  • все «изменяющие» действия помечены риском confirm.
"""
import fnmatch
import os
import platform
import posixpath
import shutil
import string
import subprocess
from datetime import datetime
from pathlib import Path

from noah.actions.registry import Action, register

try:
    from send2trash import send2trash
except Exception:  # pragma: no cover
    send2trash = None

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None

SKIP_DIRS = {"$RECYCLE.BIN", "System Volume Information", ".git", "__pycache__", "node_modules"}

# ---------------------------------------------------------------- helpers

def _norm(path: str) -> Path:
    p = Path(str(path)).expanduser()
    p = Path(os.path.expandvars(str(p)))
    return p


# Защита критичных системных путей от записи и удаления через действия:
# чтение остаётся доступным (локальный ассистент).
_SYSTEM_FORBIDDEN = (
    # Linux/macOS
    "/etc", "/boot", "/proc", "/sys", "/dev", "/var/run",
    "/usr/bin", "/usr/sbin", "/sbin", "/bin",
    # Windows
    r"c:\windows", r"c:\windows\system32", r"c:\windows\syswow64",
    r"c:\program files", r"c:\program files (x86)",
)
_SYSTEM_FILE_FORBIDDEN = (
    "/etc/passwd", "/etc/shadow", "/etc/sudoers",
    r"c:\windows\system32\config",
)


def _is_forbidden_write(p: Path) -> bool:
    """Проверить путь на принадлежность к критичным системным файлам."""
    candidates: list[str] = []
    for raw in (str(p), os.path.abspath(str(p))):
        slashed = raw.replace("\\", "/")
        candidates.append(slashed.lower())
        candidates.append(posixpath.normpath(slashed).lower())
    try:
        candidates.append(str(p.resolve()).replace("\\", "/").lower())
    except OSError:
        pass
    for s in candidates:
        for forbidden in _SYSTEM_FORBIDDEN:
            f = forbidden.replace("\\", "/").lower()
            if s == f or s.startswith(f + "/"):
                return True
        for forbidden in _SYSTEM_FILE_FORBIDDEN:
            f = forbidden.replace("\\", "/").lower()
            if s == f or s.startswith(f + "/"):
                return True
    return False


def _fmt_size(n: float) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ТБ"


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


# ---------------------------------------------------------------- безопасные (чтение)

def list_files(path: str = "~", pattern: str = "*", limit: int = 200) -> str:
    """Список файлов и папок."""
    p = _norm(path or "~")
    if not p.exists():
        return f"Папка не найдена: {p}"
    if not p.is_dir():
        return f"Это не папка, а файл: {p}"
    pat = str(pattern or "*").strip() or "*"
    limit = max(1, min(int(limit or 200), 2000))
    try:
        entries = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
    except PermissionError:
        return f"Нет доступа к папке: {p}"
    if pat != "*":
        pat_low = pat.lower()
        entries = [e for e in entries if fnmatch.fnmatch(e.name.lower(), pat_low)]
    lines = [f"Содержимое: {p}"]
    shown = 0
    for e in entries:
        if shown >= limit:
            lines.append(f"… и ещё не менее {len(entries) - limit} объектов (показаны первые {limit})")
            break
        try:
            if e.is_dir():
                lines.append(f"[папка]  {e.name}/")
            else:
                st = e.stat()
                lines.append(f"[файл]   {e.name} — {_fmt_size(st.st_size)} — изменён {_fmt_ts(st.st_mtime)}")
        except (PermissionError, OSError):
            lines.append(f"[?]       {e.name} (нет доступа)")
        shown += 1
    if shown == 0:
        lines.append(f"(нет объектов по маске «{pat}»)" if pat != "*" else "(папка пуста)")
    return "\n".join(lines)


def find_files(folder: str = "~", pattern: str = "*", recursive: bool = True, limit: int = 50) -> str:
    """Поиск файлов по маске (например *.pdf, отчёт*, *.mp3)."""
    p = _norm(folder or "~")
    if not p.is_dir():
        return f"Папка не найдена: {p}"
    limit = max(1, min(int(limit or 50), 1000))
    it = p.rglob(pattern) if recursive else p.glob(pattern)
    found = []
    for f in it:
        if any(part in SKIP_DIRS for part in f.parts):
            continue
        try:
            if f.is_file():
                found.append(f)
        except OSError:
            continue
        if len(found) >= limit:
            break
    if not found:
        return f"По маске «{pattern}» в {p} ничего не найдено."
    lines = [f"Найдено файлов: {len(found)} (показаны до {limit}):"]
    for f in found[:limit]:
        try:
            lines.append(f"  {f} — {_fmt_size(f.stat().st_size)}")
        except OSError:
            lines.append(f"  {f}")
    return "\n".join(lines)


def read_text_file(path: str, max_chars: int | None = None) -> str:
    """Read all text by default; optionally return a caller-selected prefix."""
    p = _norm(path)
    if not p.is_file():
        return f"Файл не найден: {p}"
    if max_chars is not None:
        if type(max_chars) is not int or max_chars < 1:
            return "max_chars должен быть положительным целым числом."
    data = None
    for enc in ("utf-8", "cp1251", "utf-16"):
        try:
            data = p.read_text(encoding=enc)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
        except PermissionError:
            return f"Нет доступа к файлу: {p}"
    if data is None:
        return f"Не удалось прочитать «{p.name}» как текст (возможно, это бинарный файл)."
    if max_chars is not None and len(data) > max_chars:
        return data[:max_chars] + f"\n\n[… файл обрезан, всего символов: {len(data)}]"
    return data


def file_info(path: str) -> str:
    """Подробная информация о файле или папке."""
    p = _norm(path)
    if not p.exists() and not p.is_symlink():
        return f"Не найдено: {p}"
    try:
        st = p.stat()
    except PermissionError:
        return f"Нет доступа: {p}"
    kind = "папка" if p.is_dir() else "файл"
    lines = [
        f"Путь: {p.resolve()}",
        f"Тип: {kind}",
        f"Размер: {_fmt_size(st.st_size)}" if p.is_file() else "Размер: — (папка)",
        f"Создан: {_fmt_ts(st.st_ctime)}",
        f"Изменён: {_fmt_ts(st.st_mtime)}",
    ]
    return "\n".join(lines)


def disk_space() -> str:
    """Свободное место на дисках."""
    lines = ["Место на дисках:"]
    drives = []
    if os.name == "nt":
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.exists(root):
                drives.append(root)
    else:
        drives = ["/"]
    total_all = used_all = 0
    for d in drives:
        try:
            u = shutil.disk_usage(d)
            free_gb = u.free / 1024**3
            lines.append(f"  {d} — свободно {_fmt_size(u.free)} из {_fmt_size(u.total)} "
                         f"({free_gb / (u.total / 1024**3) * 100:.0f}% свободно)")
            total_all += u.total
            used_all += u.used
        except (PermissionError, OSError):
            continue
    if total_all:
        lines.append(f"Итого по дискам: занято {_fmt_size(used_all)} из {_fmt_size(total_all)}")
    return "\n".join(lines)


def current_time() -> str:
    """Текущие дата и время."""
    now = datetime.now()
    return f"Сейчас: {now.strftime('%d.%m.%Y (%A) %H:%M:%S')}"


def system_info() -> str:
    """Сведения о системе: ОС, процессор, память."""
    lines = [f"ОС: {platform.system()} {platform.release()} ({platform.machine()})",
             f"Компьютер: {platform.node()}"]
    lines.append(f"Процессор: {platform.processor() or '—'}; ядер (логических): {os.cpu_count()}")
    if psutil:
        vm = psutil.virtual_memory()
        lines.append(f"Память: занято {_fmt_size(vm.used)} из {_fmt_size(vm.total)} (доступно {_fmt_size(vm.available)})")
    lines.append(f"Python: {platform.python_version()}")
    return "\n".join(lines)


# ---------------------------------------------------------------- изменяющие (confirm)

def create_folder(path: str) -> str:
    p = _norm(path)
    if _is_forbidden_write(p):
        return f"Запрет: создание в защищённой системной области — {p}"
    if p.exists():
        return f"Уже существует: {p}"
    p.mkdir(parents=True, exist_ok=False)
    return f"Папка создана: {p}"


def _no_overwrite(p: Path) -> str | None:
    if p.exists():
        return f"Объект уже существует, перезапись запрещена: {p}"
    return None


def move_file(src: str, dst: str) -> str:
    s, d = _norm(src), _norm(dst)
    if _is_forbidden_write(d):
        return f"Запрет: перемещение в защищённую системную область — {d}"
    if not s.exists():
        return f"Источник не найден: {s}"
    if d.is_dir():
        d = d / s.name
    err = _no_overwrite(d)
    if err:
        return err
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(s), str(d))
    return f"Перемещено: {s} → {d}"


def copy_file(src: str, dst: str) -> str:
    s, d = _norm(src), _norm(dst)
    if _is_forbidden_write(d):
        return f"Запрет: копирование в защищённую системную область — {d}"
    if not s.exists():
        return f"Источник не найден: {s}"
    if d.is_dir():
        d = d / s.name
    err = _no_overwrite(d)
    if err:
        return err
    d.parent.mkdir(parents=True, exist_ok=True)
    if s.is_dir():
        shutil.copytree(str(s), str(d))
    else:
        shutil.copy2(str(s), str(d))
    return f"Скопировано: {s} → {d}"


def rename_file(path: str, new_name: str) -> str:
    p = _norm(path)
    if _is_forbidden_write(p):
        return f"Запрет: системная область не подлежит переименованию — {p}"
    nn = str(new_name or "").strip()
    if not nn or "/" in nn or "\\" in nn or nn in (".", "..") or "\x00" in nn:
        return "Новое имя некорректно или содержит слэши (используйте move_file для перемещения)."
    if not p.exists():
        return f"Не найдено: {p}"
    target = p.with_name(nn)
    if _is_forbidden_write(target):
        return f"Запрет: системная область не подлежит переименованию — {target}"
    err = _no_overwrite(target)
    if err:
        return err
    p.rename(target)
    return f"Переименовано: {p.name} → {nn}"


def write_text_file(path: str, content: str, append: bool = False) -> str:
    p = _norm(path)
    if _is_forbidden_write(p):
        return f"Запрет: запись в защищённую системную область — {p}"
    if p.exists() and not append:
        return f"Файл уже существует, перезапись запрещена. Используйте append=true или другое имя: {p}"
    p.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with open(p, mode, encoding="utf-8") as f:
        f.write(content)
    verb = "Дописано в" if append else "Записан"
    return f"{verb} файл: {p} ({len(content)} символов)"


def delete_to_trash(path: str) -> str:
    p = _norm(path)
    if _is_forbidden_write(p):
        return f"Запрет: удаление из защищённой системной области — {p}"
    if send2trash is None:
        return ("Библиотека send2trash недоступна — удаление в корзину отключено. "
                "В собранном Ной.exe библиотеки зашиты; из исходников поставьте "
                "библиотеки из requirements.txt вашим менеджером пакетов.")
    if not p.exists():
        return f"Не найдено: {p}"
    try:
        send2trash(str(p))
        return f"Перемещено в корзину (можно восстановить): {p}"
    except Exception as e:
        return f"Не удалось удалить: {e}"


def open_path(path: str) -> str:
    p = _norm(path)
    if not p.exists():
        return f"Не найдено: {p}"
    try:
        if os.name == "nt":
            os.startfile(str(p))  # noqa
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return f"Открыто: {p}"
    except Exception as e:
        return f"Не удалось открыть: {e}"


# ---------------------------------------------------------------- детали подтверждений

def _d_move(args: dict) -> list[str]:
    return [f"Откуда: {args.get('src')}", f"Куда: {args.get('dst')}"]


def _d_delete(args: dict) -> list[str]:
    return [f"Объект: {args.get('path')}", "Способ: перемещение в корзину (восстановимо)"]


def _d_write(args: dict) -> list[str]:
    preview = str(args.get("content", ""))[:300]
    return [f"Файл: {args.get('path')}",
            f"Режим: {'дописать в конец' if args.get('append') else 'создать новый'}",
            f"Содержимое: {preview}{'…' if len(str(args.get('content', ''))) > 300 else ''}"]


# ---------------------------------------------------------------- единый фасад `files` (v0.34.0)
# v0.34.0 «Оптимизация количества»: все операции с файлами объединены в
# ОДНО действие `files` (под-действия). Ранее было 12 отдельных действий —
# функциональность сохранена целиком.

def files(action: str = "list", path: str = "", folder: str = "",
          pattern: str = "*", limit: int = 0, recursive: bool = True,
          text: str = "", new_name: str = "", content: str = "",
          append: bool = False, max_chars: int | None = None) -> str:
    """Единый фасад для работы с файлами (под-действия).

    read-actions (safe):
      list    — список файлов и папок в каталоге;
      find    — поиск файлов по маске (поиск по имени);
      read    — прочитать весь текстовый файл (необязательный max_chars ограничивает результат);
      info    — информация о файле/папке;
      index   — мгновенный поиск по фоновому индексу.
    write-actions (confirm):
      mkdir   — создать папку;
      write   — записать текстовый файл (append — дописать);
      move    — переместить;
      copy    — скопировать;
      rename  — переименовать;
      delete  — удалить в корзину (восстановимо);
      open    — открыть в проводнике.
    """
    a = str(action or "list").strip().lower()
    kw = {"path": path, "folder": folder, "pattern": pattern,
          "limit": limit, "recursive": recursive, "text": text,
          "new_name": new_name, "content": content, "append": append,
          "max_chars": max_chars}
    if a in ("list", "list_files"):
        return list_files(path=kw["path"] or "~", pattern=kw["pattern"],
                          limit=kw["limit"] or 200)
    if a in ("find", "find_files"):
        return find_files(folder=kw["folder"] or kw["path"] or "~",
                          pattern=kw["pattern"], recursive=kw["recursive"],
                          limit=kw["limit"] or 50)
    if a == "read":
        return read_text_file(kw["path"], max_chars=kw["max_chars"])
    if a in ("info", "file_info"):
        return file_info(kw["path"])
    if a in ("index", "file_index_search"):
        return file_index_search(query=kw["text"] or kw["path"])
    if a == "mkdir":
        return create_folder(kw["path"])
    if a == "write":
        _body = kw["content"] if kw["content"] != "" else kw["text"]
        return write_text_file(kw["path"], _body, append=kw["append"])
    if a == "move":
        return move_file(kw["path"], kw["folder"])
    if a == "copy":
        return copy_file(kw["path"], kw["folder"])
    if a == "rename":
        return rename_file(kw["path"], kw["new_name"])
    if a == "delete":
        return delete_to_trash(kw["path"])
    if a == "open":
        return open_path(kw["path"])
    return (f"Файлы: неизвестное под-действие «{a}». "
            "Доступны: list, find, read, info, index, mkdir, write, "
            "move, copy, rename, delete, open.")


# ---------------------------------------------------------------- регистрация

# ---------------------------------------------------------------- регистрация (v0.34.0)
# Единый фасад `files`: все операции с файлами в одном действии
# (ранее — 12 отдельных действий; функциональность сохранена).
# read-поддействия — safe, write-поддействия — confirm.

# ------------------------------------------------ v0.9.0 «Проводник»: индекс

_INDEX = None   # устанавливается ядром: set_file_index(FileIndex)


def set_file_index(idx) -> None:
    global _INDEX
    _INDEX = idx


def file_index_search(query: str = "", limit: int = 12) -> str:
    """Мгновенный поиск файлов по индексу (без обхода диска, без мозга)."""
    idx = _INDEX
    if idx is None:
        # v0.34.0: отсроченная подгрузка — ядро (fileindex.py) создаёт индекс
        # в фоне; если действие вызвано через REGISTRY напрямую — подгрузим из базы.
        try:
            from pathlib import Path as _Path
            from noah.fileindex import FileIndex
            from noah.paths import app_data_dir
            idx = FileIndex(_Path(app_data_dir()) / "fileindex.db")
            set_file_index(idx)
        except Exception:
            return "Файловый индекс ещё не готов — попробуйте через минуту."
    q = str(query or "").strip()
    if not q:
        return "Пустой запрос."
    try:
        items = _INDEX.search(q, limit=max(1, min(int(limit), 100)))
    except Exception as e:
        return f"Ошибка поиска по индексу: {e}"
    if not items:
        return (f"По индексу ничего не нашлось по «{q}». "
                "Индекс строится в фоне (Рабочий стол, Загрузки, Документы, Игры) — "
                "попробуйте ещё раз или скажите «обнови индекс файлов».")
    rows = [f"• {it['name']}  —  {it['dir']}" for it in items]
    return f"Найдено по «{q}» ({len(items)}):\n" + "\n".join(rows)


def _files_risk(a: dict) -> str:
    return "confirm" if str(a.get("action", "list")).lower() in (
        "mkdir", "write", "move", "copy", "rename", "delete", "open"
    ) else "safe"


register(Action(
    name="files",
    description="Файлы и папки: список, поиск, чтение, информация, индекс, "
                "создание, перемещение, копирование, переименование, удаление, открытие.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "list/find/read/info/index/mkdir/write/move/copy/rename/delete/open.", "default": "list"},
            "path": {"type": "string", "description": "Путь (файла, папки или нового пути)."},
            "folder": {"type": "string", "description": "Путь-цель (move/copy) или каталог (find)."},
            "pattern": {"type": "string", "description": "Маска для list/find (по умолчанию *)."},
            "limit": {"type": "integer", "description": "Лимит объектов/результатов для list/find."},
            "max_chars": {
                "type": "integer",
                "minimum": 1,
                "description": "Необязательный предел длины для read; без него возвращается весь файл.",
            },
            "recursive": {"type": "boolean", "description": "find: искать в подпапках."},
            "text": {"type": "string", "description": "Запрос для index (или текст для write)."},
            "new_name": {"type": "string", "description": "Новое имя для rename."},
            "content": {"type": "string", "description": "Содержимое для write."},
            "append": {"type": "boolean", "description": "write: дописать в конец."},
        },
        "required": [],
    },
    risk=_files_risk,
    func=files,
    details_fn=lambda a: [
        f"Под-действие: {a.get('action', 'list')}",
        f"Путь: {a.get('path', '')}",
        f"Папка/цель: {a.get('folder', '')}",
        f"Маска: {a.get('pattern', '')}",
    ],
))
