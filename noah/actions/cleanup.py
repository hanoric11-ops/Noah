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
import re
import shutil
import stat
import time
import zipfile
from pathlib import Path

from noah.actions.registry import Action, register
from noah.paths import app_data_dir, safe_zip_write


def _temp_dirs() -> "list[str]":
    """Известные временные каталоги (platform-aware)."""
    dirs = []
    env_tmp = os.environ.get("TMPDIR") or os.environ.get("TEMP") or os.environ.get("TMP") or ""
    if env_tmp and os.path.isdir(env_tmp):
        dirs.append(env_tmp)
    # Unix-стиль /tmp
    if os.path.isdir("/tmp"):
        dirs.append("/tmp")
    return dirs


def _crash_dir() -> str:
    d = os.path.join(str(app_data_dir()), "crash")
    return d


def _dir_size(path: str, max_entries: int = 15000) -> tuple[int, int]:
    """(кол-во файлов, размер в байтах) в папке (быстрый скан с порогом)."""
    count, total = 0, 0
    if not os.path.isdir(path):
        return 0, 0
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    count += 1
                    total += entry.stat(follow_symlinks=False).st_size
                except OSError:
                    pass
                if count >= max_entries:
                    break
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
        disk_root = Path.home().anchor or "/"
        usage = shutil.disk_usage(disk_root)
        lines.append(f"Диск ({disk_root}): всего {_fmt(usage.total)}, занято {_fmt(usage.used)}, "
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


def _canonical_temp_dirs() -> list[Path]:
    roots = []
    for value in _temp_dirs():
        try:
            path = Path(value).resolve(strict=True)
            if path.is_dir() and path != path.parent and path not in roots:
                roots.append(path)
        except (OSError, RuntimeError, ValueError):
            continue
    return roots


def _eligible_temp_files(path: Path, cutoff: float):
    """Yield only regular, old files directly inside the selected directory."""
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    # Windows DirEntry.stat omits inode/device/link count.
                    info = os.stat(entry.path, follow_symlinks=False)
                    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_mtime < cutoff:
                        yield Path(entry.path), info
                except OSError:
                    continue
    except OSError:
        return


def temp_cleanup_candidates(max_age_days: int) -> list[tuple[Path, int, int]]:
    cutoff = time.time() - max_age_days * 86400
    results = []
    for root in _canonical_temp_dirs():
        count = size = 0
        for _, info in _eligible_temp_files(root, cutoff):
            count += 1
            size += info.st_size
        results.append((root, count, size))
    return results


def cleanup_report(max_age_days: int = 7) -> str:
    """Что можно очистить (safe, без удаления)."""
    max_age = max(1, int(max_age_days or 7))
    lines = [f"Очистка: устаревшие файлы (>{max_age} дн) в временных каталогах."]
    total_files = total_size = 0
    for path, count, size in temp_cleanup_candidates(max_age):
        if count:
            lines.append(f"• {path}: {count} файлов, {_fmt(size)}")
            total_files += count
            total_size += size
    cc, cs = _dir_size(_crash_dir())
    if cc:
        lines.append(f"• {_crash_dir()}: crash-отчётов {cc}, {_fmt(cs)}")
    lines.append(f"Итого: можно очистить ~{total_files} временных файлов, {_fmt(total_size)}.")
    return "\n".join(lines)


def _safe_clean(path: Path, max_age_sec: int, limit: int) -> tuple[int, int]:
    removed = freed = 0
    cutoff = time.time() - max_age_sec
    for target, scanned in _eligible_temp_files(path, cutoff):
        if removed >= limit:
            break
        try:
            current = target.lstat()
            if not os.path.samestat(scanned, current) or current.st_mtime >= cutoff or current.st_nlink != 1:
                continue
            target.unlink()
        except OSError:
            continue
        freed += current.st_size
        removed += 1
    return removed, freed


def cleanup_temp(max_age_days: int = 7, limit: int = 500, target: str = "") -> str:
    """Удалить устаревшие временные файлы (confirm)."""
    max_age = max(1, int(max_age_days or 7))
    limit = max(1, min(int(limit or 500), 5000))
    max_age_sec = max_age * 86400
    roots = _canonical_temp_dirs()
    targets = roots
    if str(target or "").strip():
        try:
            selected = Path(str(target).strip()).resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            selected = None
        if selected is None or not selected.is_dir() or not any(
            selected == root or root in selected.parents for root in roots
        ):
            return "Чистка: отмена — папка не является временной."
        targets = [selected]
    total_removed, total_freed = 0, 0
    for d in targets:
        if total_removed >= limit:
            break
        r, f = _safe_clean(d, max_age_sec, limit - total_removed)
        total_removed += r
        total_freed += f
    if total_removed == 0:
        return f"Чистка: в временных папках нет файлов старше {max_age} дн — ничего не удалено."
    from noah.home_widgets import invalidate_cleanup_summary
    invalidate_cleanup_summary()
    return (f"Чистка: удалено {total_removed} временных файлов (~{_fmt(total_freed)}) "
            f"из {max_age} дн в: {', '.join(map(str, targets))}.")


def cleanup_crash(keep: int = 10) -> str:
    """Ротационная очистка crash-отчётов (confirm)."""
    keep = max(0, min(int(10 if keep is None else keep), 100))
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
    from noah.home_widgets import invalidate_cleanup_summary
    invalidate_cleanup_summary()
    return (f"Чистка crash: удалено {removed} старых отчётов (осталось {len(files) - removed}, лимит {keep}).")


_SKIP_SCAN_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN", "System Volume Information"}


def _resolve_scan_root(root: str = "") -> tuple[bool, Path | str]:
    """Безопасно проверить каталог для read-only анализа диска/дубликатов."""
    raw = str(root or "").strip()
    raw_norm = raw.replace("\\", "/").lower()
    if len(raw_norm) > 1:
        raw_norm = raw_norm.rstrip("/")
    blocked_exact = {"/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/sbin", "/sys", "/usr", "/var"}
    if raw and raw_norm in blocked_exact:
        return False, f"Системный или корневой каталог «{raw}» запрещён для полного скана."
    if raw:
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
    """Показать самые тяжёлые подпапки и файлы в каталоге (safe)."""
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
    description="Показать самые тяжёлые подпапки и файлы на диске.",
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


# ------------------------------------------------- хвосты удалённых программ

_PROTECTED_VENDORS = frozenset({
    "microsoft", "windows", "windowsapps", "intel", "amd", "nvidia",
    "nvidia corporation", "google", "mozilla", "python", "python3",
    "noah", "ной", "pip", "uv", "git", "ssh", "gnupg", "systemd",
    "pulse", "dbus", "fontconfig", "mesa", "gtk", "qt", "xdg", "vulkan",
    "dotnet", "packages", "temp", "cache", "crash", "local", "roaming",
    "programdata", "common files", "steam", "valve", "epic", "discord",
    "telegram", "jetbrains", "vscode", "code", "anthropic", "openai",
    "ollama", "docker", "flatpak", "snap",
    "npm", "npm-cache", "pnpm", "yarn", "nvm", "volta", "bun", "deno",
    "node", "nodejs", "node_modules", "cargo", "rustup", "go",
    "composer", "scoop", "chocolatey", "pipx", "poetry", "conda",
    "cursor", "windsurf", "claude", "qwen", "qwen-code",
})


def _norm_app_token(name: str) -> str:
    return re.sub(r"[^a-z0-9а-яё]+", "", str(name or "").lower())


def _leftover_app_roots(roots: list[str] | None = None) -> list[Path]:
    """Допустимые корни app-данных, где ищутся остаточные папки удалённых программ."""
    if roots is not None:
        return [Path(r).resolve() for r in roots if r and Path(r).is_dir()]
    cands: list[Path] = []
    if os.name == "nt":
        for env_key in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA"):
            v = os.environ.get(env_key, "").strip()
            if v and Path(v).is_dir():
                cands.append(Path(v).resolve())
    else:
        home = Path.home()
        for rel in (".config", ".local/share", ".cache"):
            p = home / rel
            if p.is_dir():
                cands.append(p.resolve())
    uniq: list[Path] = []
    seen: set[str] = set()
    for p in cands:
        key = str(p).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def _collect_installed_tokens(extra_names: list[str] | None = None) -> set[str]:
    """Нормализованные имена установленных сейчас программ."""
    tokens: set[str] = set()
    for nm in extra_names or []:
        t = _norm_app_token(nm)
        if len(t) >= 3:
            tokens.add(t)
    if extra_names is not None:
        return tokens
    try:
        from noah.actions.system_os import collect_installed_apps
        for app in collect_installed_apps(limit=500):
            t = _norm_app_token(app.get("name", ""))
            if len(t) >= 3:
                tokens.add(t)
    except Exception:
        pass
    if os.name == "nt":
        for env_key in ("ProgramFiles", "ProgramFiles(x86)"):
            pf = os.environ.get(env_key, "")
            if pf and Path(pf).is_dir():
                try:
                    for sub in Path(pf).iterdir():
                        t = _norm_app_token(sub.name)
                        if len(t) >= 3:
                            tokens.add(t)
                except OSError:
                    pass
    else:
        for bin_dir in (Path("/usr/bin"), Path("/usr/local/bin")):
            if bin_dir.is_dir():
                try:
                    for fp in bin_dir.iterdir():
                        t = _norm_app_token(fp.name)
                        if len(t) >= 3:
                            tokens.add(t)
                except OSError:
                    pass
    return tokens


def _folder_stats(folder: Path, max_files: int | None = None) -> tuple[int, int, float]:
    """(files_count, total_bytes, latest_mtime) рекурсивно в каталоге."""
    files = 0
    total = 0
    cap = int(max_files) if (max_files is not None and int(max_files) > 0) else 0
    try:
        newest = folder.stat().st_mtime
    except OSError:
        newest = time.time()
    for root, dirs, fnames in os.walk(folder, followlinks=False):
        dirs[:] = [d for d in dirs if not Path(root, d).is_symlink()]
        for fn in fnames:
            fp = Path(root) / fn
            if fp.is_symlink():
                continue
            try:
                st = fp.stat()
            except OSError:
                continue
            files += 1
            total += int(st.st_size)
            if st.st_mtime > newest:
                newest = st.st_mtime
            if cap and files >= cap:
                return files, total, newest
    return files, total, newest


def _find_registry_leftovers(installed_tokens: set[str], max_items: int | None = None) -> list[dict]:
    """Поиск потенциальных сиротских веток в HKCU\\Software на Windows (только чтение)."""
    if os.name != "nt":
        return []
    cap = int(max_items) if (max_items is not None and int(max_items) > 0) else 0
    out: list[dict] = []
    try:
        import winreg  # type: ignore
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software") as k:
            count = winreg.QueryInfoKey(k)[0]
            for i in range(count):
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    continue
                low = sub.strip().lower()
                if not low or low in _PROTECTED_VENDORS or low in ("classes", "clients", "policies", "registeredapplications", "wow6432node"):
                    continue
                tok = _norm_app_token(sub)
                if len(tok) < 3:
                    continue
                if any(tok == it or (len(tok) >= 4 and (tok in it or it in tok)) for it in installed_tokens):
                    continue
                out.append({
                    "kind": "registry",
                    "path": f"HKCU\\Software\\{sub}",
                    "name": sub,
                    "root": r"HKCU\Software",
                    "size": 0,
                    "files": 0,
                    "age_days": 0,
                })
                if cap and len(out) >= cap:
                    break
    except Exception:
        return []
    return out


def find_leftover_tails(
    roots: list[str] | None = None,
    installed_names: list[str] | None = None,
    min_age_days: int = 14,
    max_items: int | None = None,
    include_registry: bool = True,
) -> list[dict]:
    """Поиск потенциальных хвостов удалённых программ (без удаления)."""
    app_roots = _leftover_app_roots(roots)
    installed = _collect_installed_tokens(installed_names)
    now = time.time()
    min_age_sec = max(0, int(min_age_days or 0)) * 86400
    candidates: list[dict] = []

    for root in app_roots:
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for sub in entries:
            if not sub.is_dir() or sub.is_symlink():
                continue
            low = sub.name.strip().lower()
            if not low or low.startswith("."):
                continue
            if low in _PROTECTED_VENDORS:
                continue
            tok = _norm_app_token(sub.name)
            if len(tok) < 3:
                continue
            if any(tok == it or (len(tok) >= 4 and (tok in it or it in tok)) for it in installed):
                continue
            files, total, newest = _folder_stats(sub)
            age_days = max(0, int((now - newest) / 86400))
            if min_age_sec and (now - newest) < min_age_sec:
                continue
            candidates.append({
                "kind": "dir",
                "path": str(sub),
                "name": sub.name,
                "root": str(root),
                "size": total,
                "files": files,
                "age_days": age_days,
            })

    cap = int(max_items) if (max_items is not None and int(max_items) > 0) else None
    if include_registry and roots is None:
        reg_cap = max(5, cap // 2) if cap is not None else None
        candidates.extend(_find_registry_leftovers(installed, max_items=reg_cap))

    candidates.sort(key=lambda item: (item.get("kind") != "dir", -int(item.get("size") or 0)))
    return candidates[:cap] if cap is not None else candidates


def cleanup_leftovers_scan(
    min_age_days: int = 14,
    roots: list[str] | None = None,
    installed_names: list[str] | None = None,
    max_items: int | None = None,
) -> str:
    """Найти вероятные хвосты удалённых программ в AppData / ~/.config (только отчёт, без удаления)."""
    items = find_leftover_tails(
        roots=roots,
        installed_names=installed_names,
        min_age_days=min_age_days,
        max_items=max_items,
    )
    if not items:
        return (
            f"Хвосты удалённых программ старше {min_age_days} дн. не найдены "
            "(системные и активные программы исключены)."
        )
    total = sum(it["size"] for it in items)
    lines = [
        f"Найдено кандидатов на очистку (хвосты удалённых программ): {len(items)}, "
        f"суммарно {_fmt(total)} (ничего не удалено):"
    ]
    for idx, it in enumerate(items, 1):
        if it.get("kind") == "registry":
            lines.append(f"  {idx}. [реестр] {it['name']} → {it['path']}")
        else:
            lines.append(
                f"  {idx}. {it['name']} — {_fmt(it['size'])} "
                f"({it['files']} файлов, не менялась {it['age_days']} дн.) → {it['path']}"
            )
    lines.append(
        "Перед очисткой папки будут перенесены в карантин-архив (cleanup_leftovers_clean)."
    )
    return "\n".join(lines)


def cleanup_leftovers_clean(
    paths: list[str],
    quarantine: bool = True,
    allowed_roots: list[str] | None = None,
) -> str:
    """Безопасно очистить выбранные хвосты программ (confirm + архивный карантин по умолчанию)."""
    raw_paths = [str(p or "").strip() for p in (paths or []) if str(p or "").strip()]
    if not raw_paths:
        return "Очистка отменена: не указаны пути к папкам."

    roots = _leftover_app_roots(allowed_roots)
    if not roots:
        return "Очистка отменена: не определены допустимые корни app-данных."

    q_dir = Path(app_data_dir()) / "quarantine"
    if quarantine:
        q_dir.mkdir(parents=True, exist_ok=True)

    removed: list[str] = []
    skipped: list[str] = []
    freed = 0
    stamp = time.strftime("%Y%m%d_%H%M%S")

    for raw in raw_paths:
        try:
            target = Path(raw).resolve()
        except Exception:
            skipped.append(f"{raw} (некорректный путь)")
            continue
        if not target.is_dir() or target.is_symlink():
            skipped.append(f"{raw} (не папка)")
            continue
        if target.name.strip().lower() in _PROTECTED_VENDORS:
            skipped.append(f"{raw} (защищённый системный каталог)")
            continue
        in_allowed = any(
            target.parent == r or (r in target.parents and target != r)
            for r in roots
        )
        if not in_allowed:
            skipped.append(f"{raw} (вне допустимых appdata-корней)")
            continue

        _files, sz, _newest = _folder_stats(target)
        q_zip: Path | None = None
        if quarantine:
            safe_nm = re.sub(r"[^a-zA-Z0-9_\-]+", "_", target.name)[:40] or "leftover"
            q_zip = q_dir / f"leftover_{stamp}_{safe_nm}.zip"
            q_idx = 1
            while q_zip.exists():
                q_idx += 1
                q_zip = q_dir / f"leftover_{stamp}_{safe_nm}_{q_idx}.zip"
            try:
                with zipfile.ZipFile(q_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for r, dirs, fns in os.walk(target, followlinks=False):
                        dirs[:] = [d for d in dirs if not Path(r, d).is_symlink()]
                        for fn in fns:
                            fp = Path(r) / fn
                            if fp.is_symlink():
                                continue
                            try:
                                safe_zip_write(zf, fp, arcname=str(fp.relative_to(target.parent)))
                            except (OSError, ValueError):
                                continue
            except (OSError, ValueError) as z_exc:
                try:
                    if q_zip.exists():
                        q_zip.unlink()
                except OSError:
                    pass
                skipped.append(f"{raw} (ошибка карантина: {z_exc})")
                continue

        busy_errors: list[str] = []
        for r, dirs, fns in os.walk(target, topdown=False, followlinks=False):
            for fn in fns:
                fp = Path(r) / fn
                try:
                    if not fp.is_symlink():
                        try:
                            os.chmod(fp, 0o666)
                        except OSError:
                            pass
                    fp.unlink()
                except OSError as exc:
                    busy_errors.append(f"{fp.name}: {exc}")
            for d in dirs:
                dp = Path(r) / d
                try:
                    if dp.is_symlink():
                        dp.unlink()
                    else:
                        dp.rmdir()
                except OSError as exc:
                    busy_errors.append(f"{dp.name}: {exc}")
        if target.exists():
            try:
                target.rmdir()
            except OSError as exc:
                busy_errors.append(str(exc))

        if not target.exists():
            freed += sz
            removed.append(target.name)
        else:
            _rem_files, rem_sz, _rem_newest = _folder_stats(target)
            delta = max(0, sz - rem_sz)
            freed += delta
            if delta == 0 and q_zip is not None and q_zip.exists():
                try:
                    q_zip.unlink()
                except OSError:
                    pass
            reason = busy_errors[0] if busy_errors else "папка занята другим процессом"
            skipped.append(f"{raw} (занята другим процессом: {reason})")

    parts = [f"Очищено хвостов: {len(removed)} (освобождено {_fmt(freed)})."]
    if removed:
        parts.append("Удалены: " + ", ".join(removed) + (" (резерв сохранён в data/quarantine/)." if quarantine else "."))
    if skipped:
        parts.append("Пропущено: " + "; ".join(skipped))
    return "\n".join(parts)


register(Action(
    name="cleanup_leftovers_scan",
    description="Найти возможные хвосты удалённых программ в AppData/ProgramData/~/.config (только отчёт, без удаления).",
    parameters={
        "type": "object",
        "properties": {
            "min_age_days": {"type": "integer", "description": "Минимальный возраст неактивности папки в днях.", "default": 14},
        },
        "required": [],
    },
    risk="safe",
    func=cleanup_leftovers_scan,
))

register(Action(
    name="cleanup_leftovers_clean",
    description="Удалить указанные остаточные папки удалённых программ (с предварительным карантином-архивом, требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "paths": {"type": "array", "items": {"type": "string"}, "description": "Список путей папок-хвостов из cleanup_leftovers_scan"},
            "quarantine": {"type": "boolean", "description": "Сохранить архив в карантин перед удалением", "default": True},
        },
        "required": ["paths"],
    },
    risk="confirm",
    func=cleanup_leftovers_clean,
    details_fn=lambda a: [
        f"Папок к очистке: {len((a or {}).get('paths') or [])}",
        f"Карантин перед удалением: {'да' if (a or {}).get('quarantine', True) else 'нет'}",
    ],
))

