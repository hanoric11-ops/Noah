"""Бэкапы Ной (v0.9.5) — страховка после каждого обновления.

Просьба хозяина: «после каждого обновления создавал бэкапы в отдельный
файл, чтобы можно было восстановить в случае ошибки».

Как работает:
  • При первом запуске НОВОЙ ВЕРСИИ (любое обновление — распаковка поверх)
    лаунчер/ядро ДО открытия баз делает снапшот: config.json + все базы данных
    (диалоги, напоминания, личное, индекс) + отметка версии →
    backups/noah_backup_v0.9.5_ГГГГММДД_ЧЧММ.zip.
  • При 2+ подряд аварийных стартах (до выхода в рабочий режим)
    `maybe_rollback_on_crash_loop()` автоматически восстанавливает последний
    валидный бэкап (предварительно проверив целостность ZIP) и пишет отчёт.
  • Вручную: Настройки → «Создать бэкап сейчас».
  • Восстановление: Настройки → выбрать бэкап → «Восстановить» → Ной
    ставит пометку и при следующем запуске файлы из бэкапа ложатся на
    место ДО открытия баз — даже сломанная база не мешает восстановлению.
  • Ротация: хранятся последние N бэкапов (по умолчанию 5), старые
    удаляются автоматически — диск не переполняется.

Бэкапы полностью локальны и никуда не отправляются.
"""
from __future__ import annotations

import json
import logging
import shutil
import os
import sqlite3
import tempfile
import sys
import time
import zipfile
from pathlib import Path

from noah.paths import safe_zip_write

MARKER = "RESTORE_PENDING.json"          # пометка восстановления (в data/)
VERSION_FILE = ".last_backup_version"    # какая версия уже забэкаплена
BOOT_HEALTH_FILE = "boot_health.json"    # счётчик неудачных стартов для автоотката
MAX_AUTO_KEEP = 5
_RESTORE_STATE = {MARKER.lower(), VERSION_FILE.lower(), BOOT_HEALTH_FILE.lower()}

# что попадает в бэкап (внутри проекта)
SNAPSHOT_TOP = ("config.json",)
SNAPSHOT_DATA = ("memory.db", "reminders.db", "personal.db", "cliplog.db",
                 "fileindex.db", "selfdev_notes.json", "system.db",
                 "supervisor.db")

# Поля конфига, которые НЕ идут в бэкап (секреты). Если config.json содержит
# API-ключи, бэкап сохраняет sanitized-копию (ключи сброшены в ""), чтобы
# бэкапы не содержали секретов в открытом виде.
_SECRET_KEYS = ("api_key", "apikey", "api-key", "api_token", "token",
                "secret", "password", "passwd")


def _sanitize_config(cfg: dict) -> dict:
    """Сбросить секреты в config.json → замена значений ключей на ""."""
    def clean(value):
        if isinstance(value, dict):
            return {
                key: "" if any(marker in key.lower() for marker in _SECRET_KEYS) else clean(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value

    return clean(cfg)


def resolve_backup_root() -> Path:
    """Единый корень бэкапов для run_noah, core и panel."""
    try:
        from noah import BASE_DIR
        from noah import paths as pmod
        if os.environ.get("NOAH_DATA_DIR") or getattr(pmod, "_config_override", None):
            return Path(pmod.app_data_dir())
        if getattr(sys, "frozen", False):
            cand = Path(sys.executable).resolve().parent
        else:
            cand = Path(BASE_DIR)
        probe_dir = cand / "backups"
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe = probe_dir / ".noah_bk_probe.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return cand
    except Exception:
        from noah.paths import app_data_dir
        return Path(app_data_dir())


def backups_dir(base: Path) -> Path:
    return Path(base) / "backups"


def _stamp() -> str:
    return time.strftime("%Y%m%d_%H%M")


def _unique_backup_path(out_dir: Path, stem: str) -> Path:
    cand = out_dir / f"{stem}.zip"
    if not cand.exists():
        return cand
    for idx in range(1, 100):
        c2 = out_dir / f"{stem}_{idx:02d}.zip"
        if not c2.exists():
            return c2
    return out_dir / f"{stem}_{int(time.time() * 1000)}.zip"


_SKIP_BACKUP_DIRS = {"secrets", "public_api_ssh", "backups", "__pycache__", "logs", "speech", "models"}
_SKIP_BACKUP_EXTS = {".onnx", ".gguf", ".bin", ".safetensors", ".pt", ".pth", ".lock", ".tmp"}


_PRIVATE_BACKUP_FILES = {"managed_api.json", "private_api_keys.json", "device_ed25519"}


def _write_snapshot_member(archive, path: Path, name: str, scratch: Path) -> None:
    # SQLite's backup API captures committed pages still held in the WAL.
    if not path.is_symlink() and path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
        with path.open("rb") as source:
            sqlite_header = source.read(16) == b"SQLite format 3\x00"
        if sqlite_header:
            from contextlib import closing

            snapshot = scratch / "snapshot.sqlite"
            try:
                with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as src:
                    with closing(sqlite3.connect(snapshot)) as dst:
                        src.backup(dst)
                safe_zip_write(archive, snapshot, name)
            finally:
                snapshot.unlink(missing_ok=True)
            return
    safe_zip_write(archive, path, name)


def create_backup(base: Path, tag: str = "", version: str = "") -> Path:
    """Снапшот конфига, баз и пользовательских данных в backups/noah_backup_*.zip.

    Возвращает путь к созданному zip. Не бросает исключений наружу при
    отсутствующих файлах (чего нет — того нет).

    v0.33+: config.json сохраняется в sanitized-версии — API-ключи и
    тайные значения сбрасываются в "". В бэкап попадают также подкаталоги
    data/ (mind/, profiles/, skills/, knowledge/, avatars/manifest.json и др.)
    кроме тяжелых весов моделей и каталога secrets.
    """
    base = Path(base)
    out_dir = backups_dir(base)
    out_dir.mkdir(parents=True, exist_ok=True)
    v = version or ""
    name = "noah_backup"
    if v:
        name += f"_v{v}"
    if tag:
        name += f"_{tag}"
    name += f"_{_stamp()}"
    out = _unique_backup_path(out_dir, name)
    seen_arc: set[str] = set()
    with tempfile.TemporaryDirectory(prefix=".noah-backup-", dir=out_dir) as work:
        scratch = Path(work)
        staged = scratch / "backup.zip"
        with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in SNAPSHOT_TOP:
                p = base / rel
                if p.exists():
                    seen_arc.add(rel)
                    if rel == "config.json":
                        try:
                            cfg = json.loads(p.read_text(encoding="utf-8"))
                            z.writestr(rel, json.dumps(_sanitize_config(cfg),
                                                       ensure_ascii=False, indent=2))
                        except (OSError, ValueError, TypeError, AttributeError):
                            seen_arc.discard(rel)  # never archive an unsanitized config
                    else:
                        safe_zip_write(z, p, rel)
            data = base / "data"
            if data.exists():
                for rel in SNAPSHOT_DATA:
                    p = data / rel
                    arc = f"data/{rel}"
                    if p.exists() and arc not in seen_arc:
                        seen_arc.add(arc)
                        _write_snapshot_member(z, p, arc, scratch)
                # Полный снимок пользовательских данных в data/ (mind, skills, profiles, …)
                for p in sorted(data.rglob("*")):
                    if not p.is_file():
                        continue
                    rel_p = p.relative_to(data)
                    parts_low = {part.lower() for part in rel_p.parts[:-1]}
                    if parts_low & _SKIP_BACKUP_DIRS:
                        continue
                    if p.suffix.lower() in _SKIP_BACKUP_EXTS:
                        continue
                    if p.name.lower() in (_PRIVATE_BACKUP_FILES | _RESTORE_STATE) or p.name.endswith((".shm", ".wal", "-wal", "-shm", "-journal")):
                        continue
                    try:
                        if p.stat().st_size > 25 * 1024 * 1024:
                            continue
                    except OSError:
                        continue
                    arc = f"data/{rel_p.as_posix()}"
                    if arc not in seen_arc:
                        seen_arc.add(arc)
                        _write_snapshot_member(z, p, arc, scratch)
            z.writestr("backup_info.txt",
                       f"Noah backup {time.strftime('%Y.%m.%d %H:%M')}\n"
                       f"version: {v or '?'}\ntag: {tag or '-'}\n"
                       f"files: {len(seen_arc)}\n"
                       "config.json: sanitized (секреты сброшены)\n")
        os.replace(staged, out)
    return out


def list_backups(base: Path) -> list[dict]:
    """Список бэкапов: новые сверху (name, size, mtime)."""
    out_dir = backups_dir(Path(base))
    if not out_dir.exists():
        return []
    items = []
    for z in out_dir.glob("noah_backup_*.zip"):
        st = z.stat()
        items.append({"name": z.name, "size_kb": int(st.st_size / 1024),
                      "mtime": int(st.st_mtime)})
    items.sort(key=lambda i: i["mtime"], reverse=True)
    return items


def rotate(base: Path, keep: int = MAX_AUTO_KEEP) -> int:
    """Оставить последние keep бэкапов. Возвращает число удалённых."""
    items = list_backups(base)
    removed = 0
    for old in items[max(0, int(keep)):]:
        try:
            (backups_dir(Path(base)) / old["name"]).unlink()
            removed += 1
        except OSError:
            pass
    return removed


# ------------------------------------------------------------------ авто-бэкап
def ensure_version_backup(base: Path, version: str, keep: int = MAX_AUTO_KEEP) -> Path | None:
    """Сделать бэкап при ПЕРВОМ запуске новой версии (обновление распаковано).

    Повторные запуски той же версии — ничего не делают (метка в data/).
    Возвращает путь zip или None (уже бэкапили / версия пустая).
    """
    base = Path(base)
    if not str(version or "").strip():
        return None
    marker = base / "data" / VERSION_FILE
    try:
        if marker.exists() and marker.read_text(encoding="utf-8").strip() == version:
            return None
    except OSError:
        pass
    z = create_backup(base, tag="update", version=version)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(str(version), encoding="utf-8")
    except OSError:
        pass
    rotate(base, keep)
    return z


# ------------------------------------------------------------------ восстановление
def _named_archive(base: Path, name: str) -> Path | None:
    if (not isinstance(name, str) or not name.lower().endswith(".zip")
            or any(c in name for c in "/\\:") or name != name.strip()):
        return None
    path = backups_dir(base) / name
    return path if path.is_file() and not path.is_symlink() else None


def request_restore(base: Path, zip_name: str) -> bool:
    """Пометить бэкап к восстановлению при следующем запуске Ной."""
    base = Path(base)
    z = _named_archive(base, zip_name)
    if z is None:
        return False
    data = base / "data"
    data.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".noah-request-", dir=data) as work:
        staged = Path(work) / MARKER
        staged.write_text(json.dumps({"zip": z.name, "when": time.time()}, ensure_ascii=False), encoding="utf-8")
        os.replace(staged, data / MARKER)
    return True


def pending_restore(base: Path) -> str | None:
    """Имя ждущего бэкапа или None."""
    base = Path(base)
    try:
        info = json.loads((base / "data" / MARKER).read_text(encoding="utf-8"))
        z = _named_archive(base, info.get("zip"))
        return z.name if z is not None else None
    except (OSError, ValueError, AttributeError):
        return None


def apply_pending(base: Path) -> str | None:
    """Stage and validate the requested archive before replacing live files."""
    base = Path(base).resolve()
    name = pending_restore(base)
    if name:
        return _apply_archive(base, name, marker=base / "data" / MARKER)
    return None


def restore_at_startup(base: Path, threshold: int = 2) -> tuple[str | None, str | None]:
    """Choose one restore per boot; a manual request takes precedence."""
    base = Path(base)
    if (base / "data" / MARKER).exists():
        restored = apply_pending(base)
        if restored:
            st = get_boot_health(base)
            st["consecutive_failures"] = 0
            _save_boot_health(base, st)
        return restored, None
    return None, maybe_rollback_on_crash_loop(base, threshold)


def _apply_archive(base: Path, name: str, marker: Path | None = None) -> str | None:
    work = None
    completed: list[tuple[Path, Path | None]] = []
    preserve_work = False
    log = logging.getLogger(__name__)
    try:
        work = Path(tempfile.mkdtemp(prefix=".noah-restore-", dir=base))
        entries: dict[Path, Path | None] = {}
        with zipfile.ZipFile(backups_dir(base) / name) as archive:
            for member in archive.infolist():
                if member.is_dir() or member.filename == "backup_info.txt":
                    continue
                rel = Path(member.filename.replace("\\", "/"))
                if rel.is_absolute() or rel.drive or ".." in rel.parts or not rel.parts or ":" in str(rel):
                    raise ValueError("небезопасный путь в архиве")
                if rel.parts[0] != "data" and rel.parts != ("config.json",):
                    raise ValueError("неподдерживаемый путь в архиве")
                if len(rel.parts) == 2 and rel.parts[0] == "data" and rel.name.lower() in _RESTORE_STATE:
                    continue  # Legacy snapshots may contain transient boot state.
                target = base / rel
                if target.resolve() != target or target in entries:
                    raise ValueError("недопустимый или повторяющийся путь восстановления")
                staged = work / f"new-{len(entries)}"
                with archive.open(member) as src, staged.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                entries[target] = staged

        if not entries:
            raise ValueError("архив не содержит данных для восстановления")

        # Old SQLite sidecars must not be replayed against the restored snapshot.
        for target, staged in list(entries.items()):
            with staged.open("rb") as src:
                sqlite_header = src.read(16) == b"SQLite format 3\x00"
            if sqlite_header:
                for suffix in ("-wal", "-shm", "-journal"):
                    sidecar = target.with_name(target.name + suffix)
                    if sidecar in entries or sidecar.resolve() != sidecar:
                        raise ValueError("недопустимый сопутствующий файл SQLite")
                    if sidecar.exists():
                        entries[sidecar] = None

        for target, staged in entries.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            old = None
            if target.exists():
                if not target.is_file():
                    raise OSError("цель восстановления не является файлом")
                old = work / f"old-{len(completed)}"
                os.replace(target, old)
            completed.append((target, old))
            if staged is not None:
                os.replace(staged, target)
        if marker is not None:
            marker.unlink()
        return name
    except Exception as exc:
        for target, old in reversed(completed):
            try:
                if old is None:
                    target.unlink(missing_ok=True)
                else:
                    os.replace(old, target)
            except OSError:
                preserve_work = True
                log.exception("Не удалось откатить файл восстановления: %s", target)
        log.warning("Восстановление %s не завершено: %s", name, exc)
        if preserve_work:
            log.error("Исходные файлы для ручного восстановления сохранены в %s", work)
        return None
    finally:
        if work is not None and not preserve_work:
            shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------------ здоровье старта и автооткат
def _boot_health_path(base: Path) -> Path:
    return Path(base) / "data" / BOOT_HEALTH_FILE


def get_boot_health(base: Path) -> dict:
    p = _boot_health_path(base)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
    except Exception:
        pass
    return {
        "consecutive_failures": 0,
        "last_attempt_ts": 0.0,
        "last_healthy_ts": 0.0,
        "last_version": "",
        "last_auto_rollback": "",
        "last_auto_rollback_ts": 0.0,
    }


def _save_boot_health(base: Path, data: dict) -> None:
    p = _boot_health_path(base)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def record_boot_attempt(base: Path, version: str = "") -> dict:
    """Увеличить счётчик стартов, ещё не дошедших до здорового состояния."""
    base = Path(base)
    st = get_boot_health(base)
    st["consecutive_failures"] = int(st.get("consecutive_failures") or 0) + 1
    st["last_attempt_ts"] = time.time()
    if version:
        st["last_version"] = str(version)
    _save_boot_health(base, st)
    return st


def mark_boot_healthy(base: Path) -> dict:
    """Сбросить счётчик аварийных стартов после успешного поднятия служб."""
    base = Path(base)
    st = get_boot_health(base)
    st["consecutive_failures"] = 0
    st["last_healthy_ts"] = time.time()
    _save_boot_health(base, st)
    return st


def is_valid_backup(zip_path: Path) -> bool:
    """Проверить целостность zip-бэкапа перед восстановлением."""
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            return zf.testzip() is None and bool(zf.namelist())
    except Exception:
        return False


def maybe_rollback_on_crash_loop(base: Path, threshold: int = 2) -> str | None:
    """При >= threshold неудачных стартах подряд автоматически откатить последний валидный бэкап."""
    base = Path(base)
    if (base / "data" / MARKER).exists():
        return None
    st = get_boot_health(base)
    fails = int(st.get("consecutive_failures") or 0)
    if fails < max(2, int(threshold)):
        return None
    for item in list_backups(base):
        name = str(item.get("name") or "")
        z = _named_archive(base, name)
        if z is None or not is_valid_backup(z):
            continue
        applied = _apply_archive(base.resolve(), name)
        if applied:
            st["consecutive_failures"] = 0
            st["last_auto_rollback"] = applied
            st["last_auto_rollback_ts"] = time.time()
            _save_boot_health(base, st)
            return applied
    # Чтобы не зависнуть в бесконечном откате, если ни одного валидного архива нет
    st["consecutive_failures"] = 0
    _save_boot_health(base, st)
    return None

