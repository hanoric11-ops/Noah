"""Аналитика и чистка ПК (фаза 7): здоровье системы и очистка временных.

Фаза 7 плана: слежение за ПК, очистка временных файлов, фоновые задачи.
Здесь — безопасная очистка временных данных и отчёт о здоровье системы:

Действия:
  cleanup_status  — safe   : отчёт о здоровье (диск, папки временных).
  cleanup_report  — safe   : что можно очистить (размер/кол-во, без удаления).
  cleanup_temp    — confirm: удалить устаревшие временные файлы
                    (только файлы, старше N суток, в указанной/известной
                    временной папке, с лимитом количества).
  cleanup_crash   — confirm: удалить старые crash-отчёты в data/crash
                    (ротационная очистка, опционально).

Безопасность:
  • удаляются ТОЛЬКО файлы (не папки), ТОЛЬКО в временных каталогах
    (переопределяемых), старше порога возраста;
  • есть лимит количества удаляемых файлов;
  • путь проверяется, чтобы не выйти за пределы временных каталогов;
  • очистка — confirm (требует подтверждения пользователя).
"""
import hashlib
import os
import shutil
import time
from pathlib import Path

from noah.actions import Action, register
from noah.paths import app_data_dir


def _temp_dirs() -> "list[str]":
    """Известные временные каталоги (platform-aware)."""
    dirs = []
    env_tmp = os.environ.get("TEMP") or os.environ.get("TMP") or ""
    if env_tmp and os.path.isdir(env_tmp):
        dirs.append(env_tmp)
    # Unix-стиль /tmp
    if os.path.isdir("/tmp"):
        dirs.append("/tmp")
    return dirs


def _crash_dir() -> str:
    d = os.path.join(str(app_data_dir()), "crash")
    return d


def _dir_size(path: str) -> tuple[int, int]:
    """(кол-во файлов, размер в байтах) в папке (без рекурсии по подпапкам)."""
    count, total = 0, 0
    if not os.path.isdir(path):
        return 0, 0
    try:
        for entry in os.listdir(path):
            fp = os.path.join(path, entry)
            if os.path.isfile(fp):
                count += 1
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    except OSError:
        pass
    return count, total


def _fmt(nbytes: int) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if nbytes < 1024:
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024
    return f"{nbytes:.1f} ТБ"


def cleanup_status() -> str:
    """Отчёт о здоровье системы (safe)."""
    lines = []
    try:
        usage = shutil.disk_usage("/")
        lines.append(f"Диск: всего {_fmt(usage.total)}, занято {_fmt(usage.used)}, "
                     f"свободно {_fmt(usage.free)}.")
    except Exception as exc:
        lines.append(f"Диск: ошибка — {exc}")
    tmp_info = []
    for d in _temp_dirs():
        cnt, size = _dir_size(d)
        tmp_info.append(f"{d}: {cnt} файлов, {_fmt(size)}")
    lines.append("Временные: " + ("; ".join(tmp_info) if tmp_info else "каталогов нет"))
    cc, cs = _dir_size(_crash_dir())
    lines.append(f"Crash-отчёты: {cc} файлов, {_fmt(cs)} в {_crash_dir()}.")
    return "Здоровье системы:\n" + "\n".join(lines)


def cleanup_report(max_age_days: int = 7) -> str:
    """Что можно очистить (safe, без удаления)."""
    max_age = max(1, int(max_age_days or 7))
    now = time.time()
    age_sec = max_age * 86400
    lines = [f"Очистка: устаревшие файлы (>{max_age} дн) в временных каталогах."]
    total_files, total_size = 0, 0
    for d in _temp_dirs():
        cnt, sz, old_files = 0, 0, 0
        try:
            for entry in os.listdir(d):
                fp = os.path.join(d, entry)
                if not os.path.isfile(fp):
                    continue
                try:
                    if now - os.path.getmtime(fp) > age_sec:
                        old_files += 1
                        sz += os.path.getsize(fp)
                except OSError:
                    continue
        except OSError:
            continue
        cnt = old_files
        if cnt:
            lines.append(f"• {d}: {cnt} файлов, {_fmt(sz)}")
            total_files += cnt
            total_size += sz
    cc, cs = _dir_size(_crash_dir())
    if cc:
        lines.append(f"• {_crash_dir()}: crash-отчётов {cc}, {_fmt(cs)}")
    lines.append(f"Итого: можно очистить ~{total_files} временных файлов, {_fmt(total_size)}.")
    return "\n".join(lines)


def _safe_clean(path: str, max_age_sec: int, limit: int) -> tuple[int, int]:
    """Удалить файлы в path старше max_age_sec, не более limit. (count, bytes)"""
    removed, freed = 0, 0
    now = time.time()
    if not os.path.isdir(path):
        return 0, 0
    for entry in os.listdir(path):
        if removed >= limit:
            break
        fp = os.path.join(path, entry)
        if not os.path.isfile(fp):
            continue
        try:
            if now - os.path.getmtime(fp) > max_age_sec:
                os.remove(fp)
                try:
                    freed += os.path.getsize(fp)
                except OSError:
                    pass
                removed += 1
        except OSError:
            continue
    return removed, freed


def cleanup_temp(max_age_days: int = 7, limit: int = 500, target: str = "") -> str:
    """Удалить устаревшие временные файлы (confirm)."""
    max_age = max(1, int(max_age_days or 7))
    limit = max(1, min(int(limit or 500), 5000))
    max_age_sec = max_age * 86400
    # если указан target — он должен быть временным каталогом
    targets = []
    if str(target or "").strip():
        t = str(target).strip()
        allowed = set(_temp_dirs())
        if not any(t == d or t.startswith(d + os.sep) for d in allowed):
            return (f"Чистка: отмена — папка {t} не является временной "
                    "(только known temp dirs допускаются).")
        targets = [t]
    else:
        targets = _temp_dirs()
    total_removed, total_freed = 0, 0
    for d in targets:
        r, f = _safe_clean(d, max_age_sec, limit - total_removed)
        total_removed += r
        total_freed += f
    if total_removed == 0:
        return f"Чистка: в временных папках нет файлов старше {max_age} дн — ничего не удалено."
    return (f"Чистка: удалено {total_removed} временных файлов (~{_fmt(total_freed)}) "
            f"из {max_age} дн в: {', '.join(targets)}.")


def cleanup_crash(keep: int = 10) -> str:
    """Ротационная очистка crash-отчётов (confirm)."""
    keep = max(0, min(int(keep or 10), 100))
    d = _crash_dir()
    if not os.path.isdir(d):
        return "Чистка crash: папки нет — ничего не удалено."
    files = []
    try:
        for entry in os.listdir(d):
            fp = os.path.join(d, entry)
            if os.path.isfile(fp) and entry.startswith("crash_"):
                files.append((os.path.getmtime(fp), fp))
    except OSError:
        return "Чистка crash: ошибка чтения папки."
    files.sort()  # старые первыми
    to_remove = files[: max(0, len(files) - keep)]
    removed = 0
    for _mtime, fp in to_remove:
        try:
            os.remove(fp)
            removed += 1
        except OSError:
            pass
    if removed == 0:
        return f"Чистка crash: отчётов {len(files)} — лимит {keep}, ничего удалять не нужно."
    return (f"Чистка crash: удалено {removed} старых отчётов (осталось {len(files) - removed}, лимит {keep}).")


_SKIP_SCAN_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN", "System Volume Information"}


def _resolve_scan_root(root: str = "") -> tuple[bool, Path | str]:
    """Безопасно проверить каталог для read-only анализа диска/дубликатов."""
    raw = str(root or "").strip()
    raw_norm = raw.strip().replace("\\", "/").rstrip("/").lower()
    blocked_exact = {"", "/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/sbin", "/sys", "/usr", "/var"}
    if raw_norm in blocked_exact:
        return False, f"Системный или корневой каталог «{raw}» запрещён для полного скана."
    for posix_sys in ("/proc", "/sys", "/dev"):
        if raw_norm == posix_sys or raw_norm.startswith(posix_sys + "/"):
            return False, f"Системный каталог «{raw}» исключён политикой безопасности."

    target = Path(raw).expanduser() if raw else Path.home()
    try:
        resolved = target.resolve()
    except OSError as exc:
        return False, f"Ошибка пути: {exc}"
    if not resolved.is_dir():
        return False, f"Каталог не найден: {resolved}"

    norm = str(resolved).rstrip("\\/").lower()
    win_root = os.environ.get("SystemRoot", r"C:\Windows").rstrip("\\/").lower()
    pf = os.environ.get("ProgramFiles", r"C:\Program Files").rstrip("\\/").lower()
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)").rstrip("\\/").lower()
    if norm in blocked_exact or len(norm) <= 3 and norm.endswith(":"):
        return False, f"Системный или корневой каталог «{resolved}» запрещён для полного скана."
    for sys_dir in (win_root, pf, pf86, "/proc", "/sys", "/dev"):
        if sys_dir and (norm == sys_dir or norm.startswith(sys_dir + os.sep)):
            return False, f"Системный каталог «{resolved}» исключён политикой безопасности."
    return True, resolved


def _file_sha256(path: Path, first_bytes: int | None = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        if first_bytes is not None:
            h.update(fh.read(first_bytes))
        else:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    return h.hexdigest()


def cleanup_duplicates(root: str = "", min_size_kb: int = 16, max_files: int = 4000) -> str:
    """Найти точные дубликаты файлов по размеру и SHA-256 (safe, ничего не удаляет)."""
    ok, res = _resolve_scan_root(root)
    if not ok:
        return f"Дубликаты: {res}"
    root_path = res
    min_bytes = max(1, int(min_size_kb or 16)) * 1024
    limit = max(50, min(int(max_files or 4000), 20000))

    by_size: dict[int, list[Path]] = {}
    scanned = 0
    for cur_root, dirs, files in os.walk(root_path):
        dirs[:] = [d for d in dirs if d not in _SKIP_SCAN_DIRS and not d.startswith(".")]
        for fn in files:
            if scanned >= limit:
                break
            fp = Path(cur_root) / fn
            if fp.is_symlink():
                continue
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            scanned += 1
            if sz >= min_bytes:
                by_size.setdefault(sz, []).append(fp)
        if scanned >= limit:
            break

    # Фаза 2: быстрый префиксный хэш (8 КБ) -> полный SHA-256
    groups: list[tuple[int, str, list[Path]]] = []
    for sz, paths in by_size.items():
        if len(paths) < 2:
            continue
        by_head: dict[str, list[Path]] = {}
        for fp in paths:
            try:
                by_head.setdefault(_file_sha256(fp, first_bytes=8192), []).append(fp)
            except OSError:
                continue
        for head_paths in by_head.values():
            if len(head_paths) < 2:
                continue
            by_full: dict[str, list[Path]] = {}
            for fp in head_paths:
                try:
                    by_full.setdefault(_file_sha256(fp), []).append(fp)
                except OSError:
                    continue
            for digest, dup_paths in by_full.items():
                if len(dup_paths) >= 2:
                    groups.append((sz, digest, dup_paths))

    if not groups:
        return f"Дубликаты в {root_path}: среди {scanned} файлов (>= {min_size_kb} КБ) совпадений не найдено."

    groups.sort(key=lambda g: g[0] * (len(g[2]) - 1), reverse=True)
    wasted = sum(sz * (len(ps) - 1) for sz, _, ps in groups)
    extra_cnt = sum(len(ps) - 1 for _, _, ps in groups)
    lines = [
        f"Дубликаты в {root_path} (проверено {scanned} файлов, порог >= {min_size_kb} КБ):",
        f"Найдено групп: {len(groups)}, лишних копий: {extra_cnt}, можно освободить ~{_fmt(wasted)}.",
    ]
    for sz, digest, ps in groups[:8]:
        names = " == ".join(str(p) for p in ps[:3])
        more = f" (+ ещё {len(ps) - 3})" if len(ps) > 3 else ""
        lines.append(f"• {_fmt(sz)} x{len(ps)} [{digest[:8]}]: {names}{more}")
    return "\n".join(lines)


def cleanup_disk_top(root: str = "", top_n: int = 12, max_files: int = 6000) -> str:
    """Показать самые тяжёлые подпапки и файлы в каталоге (MangoDisk/dua-стиль, safe)."""
    ok, res = _resolve_scan_root(root)
    if not ok:
        return f"Анализ диска: {res}"
    root_path = res
    limit_n = max(3, min(int(top_n or 12), 30))
    limit_files = max(100, min(int(max_files or 6000), 30000))

    dir_sizes: dict[str, int] = {}
    top_files: list[tuple[int, Path]] = []
    total_bytes = 0
    scanned = 0

    for cur_root, dirs, files in os.walk(root_path):
        dirs[:] = [d for d in dirs if d not in _SKIP_SCAN_DIRS]
        rel = Path(cur_root).relative_to(root_path)
        bucket = rel.parts[0] if rel.parts else "."
        for fn in files:
            if scanned >= limit_files:
                break
            fp = Path(cur_root) / fn
            if fp.is_symlink():
                continue
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            scanned += 1
            total_bytes += sz
            dir_sizes[bucket] = dir_sizes.get(bucket, 0) + sz
            top_files.append((sz, fp))
        if scanned >= limit_files:
            break

    top_dirs = sorted(dir_sizes.items(), key=lambda x: x[1], reverse=True)[:limit_n]
    top_files.sort(key=lambda x: x[0], reverse=True)
    lines = [f"Анализ диска {root_path}: файлов {scanned}, суммарно {_fmt(total_bytes)}."]
    if top_dirs:
        lines.append("Крупные подпапки:")
        for b, sz in top_dirs[:min(8, len(top_dirs))]:
            pct = (sz * 100.0 / total_bytes) if total_bytes else 0.0
            lines.append(f"  • {b}: {_fmt(sz)} ({pct:.1f}%)")
    if top_files:
        lines.append("Крупнейшие файлы:")
        for sz, fp in top_files[:min(limit_n, 8)]:
            lines.append(f"  • {_fmt(sz)} — {fp}")
    return "\n".join(lines)


register(Action(
    name="cleanup_status",
    description="Отчёт о здоровье системы (диск, временные, crash).",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=cleanup_status,
))

register(Action(
    name="cleanup_report",
    description="Показать, что можно очистить (без удаления).",
    parameters={
        "type": "object",
        "properties": {"max_age_days": {"type": "integer", "description": "Порог возраста (дней).", "default": 7}},
        "required": [],
    },
    risk="safe",
    func=cleanup_report,
))

register(Action(
    name="cleanup_temp",
    description="Удалить устаревшие временные файлы (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "max_age_days": {"type": "integer", "description": "Файлы старше N дней.", "default": 7},
            "limit": {"type": "integer", "description": "Максимум файлов.", "default": 500},
            "target": {"type": "string", "description": "Путь (только known temp dir); пустое — все temp."},
        },
        "required": [],
    },
    risk="confirm",
    func=cleanup_temp,
    details_fn=lambda a: [
        f"Порог: {a.get('max_age_days', 7)} дн",
        f"Лимит: {a.get('limit', 500)} файлов",
        f"Путь: {a.get('target') or 'все временные каталоги'}",
    ],
))

register(Action(
    name="cleanup_crash",
    description="Удалить старые crash-отчёты с ротацией (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {"keep": {"type": "integer", "description": "Сколько оставить (0-100).", "default": 10}},
        "required": [],
    },
    risk="confirm",
    func=cleanup_crash,
))

register(Action(
    name="cleanup_duplicates",
    description="Найти точные дубликаты файлов по размеру и SHA-256 (только отчёт, без удаления).",
    parameters={
        "type": "object",
        "properties": {
            "root": {"type": "string", "description": "Каталог для поиска (по умолчанию домашний).", "default": ""},
            "min_size_kb": {"type": "integer", "description": "Минимальный размер файла в КБ.", "default": 16},
            "max_files": {"type": "integer", "description": "Максимум сканируемых файлов.", "default": 4000},
        },
        "required": [],
    },
    risk="safe",
    func=cleanup_duplicates,
))

register(Action(
    name="cleanup_disk_top",
    description="Показать самые тяжёлые подпапки и файлы (анализ диска в стиле MangoDisk/dua).",
    parameters={
        "type": "object",
        "properties": {
            "root": {"type": "string", "description": "Каталог для анализа (по умолчанию домашний).", "default": ""},
            "top_n": {"type": "integer", "description": "Количество позиций в топе.", "default": 12},
        },
        "required": [],
    },
    risk="safe",
    func=cleanup_disk_top,
))
