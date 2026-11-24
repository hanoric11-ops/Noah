"""Действия Ной: файлы, папки, система. Фаза 1.

Безопасность:
  • delete_to_trash удаляет ТОЛЬКО в корзину (восстановимо);
  • перезапись существующих файлов запрещена без явного параметра append/разрешения;
  • все «изменяющие» действия помечены риском confirm.
"""
import os
import platform
import shutil
import string
import subprocess
from datetime import datetime
from pathlib import Path

from noah.actions import Action, register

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
    p = _norm(path)
    if not p.exists():
        return f"Папка не найдена: {p}"
    if not p.is_dir():
        return f"Это не папка, а файл: {p}"
    limit = max(1, min(int(limit or 200), 500))
    try:
        entries = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
    except PermissionError:
        return f"Нет доступа к папке: {p}"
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
        lines.append("(папка пуста)")
    return "\n".join(lines)


def find_files(folder: str = "~", pattern: str = "*", recursive: bool = True, limit: int = 50) -> str:
    """Поиск файлов по маске (например *.pdf, отчёт*, *.mp3)."""
    p = _norm(folder)
    if not p.is_dir():
        return f"Папка не найдена: {p}"
    limit = max(1, min(int(limit or 50), 200))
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


def read_text_file(path: str, max_chars: int = 6000) -> str:
    """Прочитать текстовый файл (txt, md, csv, код, конфиги)."""
    p = _norm(path)
    if not p.is_file():
        return f"Файл не найден: {p}"
    max_chars = max(200, min(int(max_chars or 6000), 40000))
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
    if len(data) > max_chars:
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
    if not p.exists():
        return f"Не найдено: {p}"
    target = p.with_name(new_name)
    if "/" in new_name or "\\" in new_name:
        return "Новое имя не должно содержать слэшей (используйте move_file для перемещения)."
    err = _no_overwrite(target)
    if err:
        return err
    p.rename(target)
    return f"Переименовано: {p.name} → {new_name}"


def write_text_file(path: str, content: str, append: bool = False) -> str:
    p = _norm(path)
    if p.exists() and not append:
        return f"Файл уже существует, перезапись запрещена. Используйте append=true или другое имя: {p}"
    p.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with open(p, mode, encoding="utf-8") as f:
        f.write(content)
    verb = "Дописано в" if append else "Записан"
    return f"{verb} файл: {p} ({len(content)} символов)"


def delete_to_trash(path: str) -> str:
    if send2trash is None:
        return ("Библиотека send2trash недоступна — удаление в корзину отключено. "
                "В собранном Ной.exe библиотеки зашиты; из исходников поставьте "
                "библиотеки из requirements.txt вашим менеджером пакетов.")
    p = _norm(path)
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


# ---------------------------------------------------------------- регистрация

register(Action("list_files", "показать файлы и папки в каталоге", {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "Путь к папке, например C:/Users/Имя/Desktop или ~"},
        "pattern": {"type": "string", "description": "Маска, по умолчанию *"},
        "limit": {"type": "integer", "description": "Максимум объектов (по умолчанию 200)"},
    },
    "required": [],
}, "safe", list_files))

register(Action("find_files", "найти файлы по маске", {
    "type": "object",
    "properties": {
        "folder": {"type": "string", "description": "Где искать"},
        "pattern": {"type": "string", "description": "Маска: *.pdf, отчёт*, *.jpg"},
        "recursive": {"type": "boolean", "description": "Искать в подпапках (по умолчанию да)"},
        "limit": {"type": "integer", "description": "Максимум результатов (по умолчанию 50)"},
    },
    "required": ["pattern"],
}, "safe", find_files))

register(Action("read_text_file", "прочитать текстовый файл", {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "Путь к файлу"},
        "max_chars": {"type": "integer", "description": "Максимум символов (по умолчанию 6000)"},
    },
    "required": ["path"],
}, "safe", read_text_file))

register(Action("file_info", "информация о файле или папке", {
    "type": "object",
    "properties": {"path": {"type": "string", "description": "Путь"}},
    "required": ["path"],
}, "safe", file_info))

register(Action("disk_space", "свободное место на дисках", {
    "type": "object", "properties": {}, "required": [],
}, "safe", disk_space))

register(Action("current_time", "текущие дата и время", {
    "type": "object", "properties": {}, "required": [],
}, "safe", current_time))

register(Action("system_info", "сведения о системе", {
    "type": "object", "properties": {}, "required": [],
}, "safe", system_info))

register(Action("create_folder", "создать папку", {
    "type": "object",
    "properties": {"path": {"type": "string", "description": "Путь новой папки"}},
    "required": ["path"],
}, "confirm", create_folder))

register(Action("move_file", "переместить файл или папку", {
    "type": "object",
    "properties": {
        "src": {"type": "string", "description": "Что переместить"},
        "dst": {"type": "string", "description": "Куда (папка или новый путь)"},
    },
    "required": ["src", "dst"],
}, "confirm", move_file, _d_move))

register(Action("copy_file", "скопировать файл или папку", {
    "type": "object",
    "properties": {
        "src": {"type": "string", "description": "Что скопировать"},
        "dst": {"type": "string", "description": "Куда"},
    },
    "required": ["src", "dst"],
}, "confirm", copy_file, _d_move))

register(Action("rename_file", "переименовать файл или папку", {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "Что переименовать"},
        "new_name": {"type": "string", "description": "Новое имя (без слэшей)"},
    },
    "required": ["path", "new_name"],
}, "confirm", rename_file))

register(Action("write_text_file", "создать текстовый файл / заметку", {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "Путь к файлу"},
        "content": {"type": "string", "description": "Текст"},
        "append": {"type": "boolean", "description": "true — дописать в конец существующего"},
    },
    "required": ["path", "content"],
}, "confirm", write_text_file, _d_write))

register(Action("delete_to_trash", "удалить в корзину (восстановимо)", {
    "type": "object",
    "properties": {"path": {"type": "string", "description": "Что удалить"}},
    "required": ["path"],
}, "confirm", delete_to_trash, _d_delete))

register(Action("open_path", "открыть файл или папку в Проводнике", {
    "type": "object",
    "properties": {"path": {"type": "string", "description": "Путь"}},
    "required": ["path"],
}, "confirm", open_path))


# ------------------------------------------------ v0.9.0 «Проводник»: индекс

_INDEX = None   # устанавливается ядром: set_file_index(FileIndex)


def set_file_index(idx) -> None:
    global _INDEX
    _INDEX = idx


def file_index_search(query: str = "", limit: int = 12) -> str:
    """Мгновенный поиск файлов по индексу (без обхода диска, без мозга)."""
    if _INDEX is None:
        return "Файловый индекс ещё не готов — попробуйте через минуту."
    q = str(query or "").strip()
    if not q:
        return "Пустой запрос."
    try:
        items = _INDEX.search(q, limit=max(1, min(int(limit), 25)))
    except Exception as e:
        return f"Ошибка поиска по индексу: {e}"
    if not items:
        return (f"По индексу ничего не нашлось по «{q}». "
                "Индекс строится в фоне (Рабочий стол, Загрузки, Документы, Игры) — "
                "попробуйте ещё раз или скажите «обнови индекс файлов».")
    rows = [f"• {it['name']}  —  {it['dir']}" for it in items]
    return f"Найдено по «{q}» ({len(items)}):\n" + "\n".join(rows)


register(Action("file_index_search", "мгновенно найти файл по имени (по индексу)", {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Часть имени файла, например «отчёт» или «game.exe»"},
        "limit": {"type": "integer", "description": "Сколько результатов (по умолчанию 12)"},
    },
    "required": ["query"],
}, "safe", file_index_search))
