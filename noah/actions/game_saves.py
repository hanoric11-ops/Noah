"""Сохранения игр: автопоиск, бэкап с ротацией и анализ.

Возможности:
  - Автопоиск папок сохранений в известных локациях (Saved Games,
    Documents/My Games, AppData/LocalLow, Steam userdata, ~/.local/share).
  - Добавление/удаление пользовательских папок игр (`gamesaves_config.json`).
  - Бэкап в ZIP с SHA-256 манифестом, дедупликацией (`only_if_changed`) и
    ротацией (`keep=10`).
  - Безопасное восстановление (с защитой от zip-slip и пре-бэкапом текущих
    сейвов перед перезаписью).
  - Анализ сохранений: число слотов, свежее сохранение, сводка текстовых
    конфигов/сейвов (`.json`, `.xml`, `.ini`, `.cfg`), сравнение версий.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from noah.actions.registry import Action, register
from noah.backup import backups_dir, resolve_backup_root
from noah.paths import app_data_dir, safe_zip_write

_SAVE_EXTS = {".sav", ".save", ".ess", ".sl2", ".fos", ".sfs", ".vdf", ".slot", ".dat"}
_TEXT_META_EXTS = {".json", ".xml", ".ini", ".cfg", ".yaml", ".yml", ".txt"}
_SAVE_NAME_HINTS = ("save", "auto", "quick", "slot", "profile", "checkpoint", "campaign")
_SKIP_DIR_NAMES = {
    "microsoft", "windows", "temp", "cache", "crash", "nvidia", "intel", "amd",
    "google", "mozilla", "packages", "common files", "noah",
}
DEFAULT_KEEP = 10


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_\-]+", "_", str(name or "").strip().lower())
    return s.strip("_") or "game"


def _config_path() -> Path:
    return app_data_dir() / "gamesaves_config.json"


def _load_config() -> dict:
    p = _config_path()
    if not p.is_file():
        return {"games": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("games"), dict):
            return data
    except Exception:
        pass
    return {"games": {}}


def _save_config(cfg: dict) -> None:
    p = _config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def game_saves_backups_dir(slug: str = "") -> Path:
    root = backups_dir(resolve_backup_root()) / "game_saves"
    if slug:
        root = root / _slugify(slug)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _default_save_roots() -> list[Path]:
    home = Path.home()
    cands: list[Path] = [
        home / "Saved Games",
        home / "Documents" / "My Games",
        home / "Мои документы" / "My Games",
    ]
    if os.name == "nt":
        for env_key in ("USERPROFILE", "LOCALAPPDATA", "APPDATA"):
            v = os.environ.get(env_key, "").strip()
            if v:
                p = Path(v)
                cands.append(p / "Saved Games" if env_key == "USERPROFILE" else p)
        locallow = home / "AppData" / "LocalLow"
        cands.append(locallow)
        for steam_base in (
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam" / "userdata",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Steam" / "userdata",
        ):
            cands.append(steam_base)
    else:
        cands.extend([
            home / ".local" / "share" / "Steam" / "userdata",
            home / ".config" / "unity3d",
            home / ".local" / "share",
        ])
    uniq: list[Path] = []
    seen: set[str] = set()
    for p in cands:
        try:
            rp = p.resolve()
        except Exception:
            continue
        if rp.is_dir():
            k = str(rp).lower()
            if k not in seen:
                seen.add(k)
                uniq.append(rp)
    return uniq


def _looks_like_save_dir(folder: Path, max_files: int = 400) -> tuple[bool, int, int]:
    """(похожа ли папка на сейвы, найдено_признаков, всего_файлов)."""
    hits = 0
    total = 0
    for root, dirs, fnames in os.walk(folder, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in _SKIP_DIR_NAMES]
        for fn in fnames:
            total += 1
            low = fn.lower()
            ext = Path(fn).suffix.lower()
            if ext in _SAVE_EXTS or any(h in low for h in _SAVE_NAME_HINTS):
                hits += 1
            if total >= max_files:
                return hits > 0, hits, total
    return hits > 0, hits, total


def scan_game_saves(roots: list[str | Path] | None = None, max_results: int = 30) -> list[dict]:
    """Автопоиск папок сохранений игр (только чтение)."""
    scan_roots = [Path(r).resolve() for r in roots if Path(r).is_dir()] if roots is not None else _default_save_roots()
    found: list[dict] = []
    seen_paths: set[str] = set()

    for root in scan_roots:
        try:
            subs = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for sub in subs:
            if not sub.is_dir() or sub.is_symlink():
                continue
            if sub.name.lower() in _SKIP_DIR_NAMES or sub.name.startswith("."):
                continue
            ok, hits, total = _looks_like_save_dir(sub)
            if ok and total > 0:
                sp = str(sub.resolve())
                if sp.lower() in seen_paths:
                    continue
                seen_paths.add(sp.lower())
                found.append({
                    "game": sub.name,
                    "slug": _slugify(sub.name),
                    "path": sp,
                    "root": str(root),
                    "save_hits": hits,
                    "total_files": total,
                })
                if len(found) >= max_results:
                    return found
    return found


def _folder_manifest(folder: Path) -> dict[str, dict]:
    """Словарь rel_path -> {size, sha256, mtime} для всех файлов папки."""
    manifest: dict[str, dict] = {}
    for root, _dirs, fnames in os.walk(folder, followlinks=False):
        for fn in sorted(fnames):
            fp = Path(root) / fn
            try:
                st = fp.stat()
            except OSError:
                continue
            rel = str(fp.relative_to(folder)).replace("\\", "/")
            h = hashlib.sha256()
            try:
                with open(fp, "rb") as f:
                    for chunk in iter(lambda: f.read(65536), b""):
                        h.update(chunk)
                digest = h.hexdigest()
            except OSError:
                digest = ""
            manifest[rel] = {
                "size": int(st.st_size),
                "sha256": digest,
                "mtime": float(st.st_mtime),
            }
    return manifest


def _read_zip_manifest(zip_path: Path) -> dict[str, dict]:
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            if "noah_save_meta.json" in zf.namelist():
                meta = json.loads(zf.read("noah_save_meta.json").decode("utf-8"))
                return dict(meta.get("files") or {})
            out: dict[str, dict] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                out[info.filename] = {"size": int(info.file_size), "sha256": ""}
            return out
    except Exception:
        return {}


def _resolve_game_entry(game: str, path: str = "") -> tuple[str, str, Path | None]:
    cfg = _load_config()
    games = cfg.get("games") or {}
    if path:
        p = Path(path).expanduser()
        g_name = str(game or p.name or "game").strip()
        return _slugify(g_name), g_name, p

    key = str(game or "").strip()
    slug = _slugify(key)
    if slug in games:
        entry = games[slug]
        return slug, str(entry.get("name") or key), Path(entry["path"])
    for k, entry in games.items():
        if str(entry.get("name") or "").strip().lower() == key.lower():
            return k, str(entry.get("name") or key), Path(entry["path"])
    return slug, key or slug, None


def create_game_backup(
    game: str,
    path: str = "",
    *,
    only_if_changed: bool = False,
    keep: int = DEFAULT_KEEP,
) -> dict:
    """Создать ZIP-бэкап сохранений игры с ротацией и дедупликацией."""
    slug, g_name, save_dir = _resolve_game_entry(game, path)
    if save_dir is None or not save_dir.is_dir():
        return {"ok": False, "error": f"Папка сохранений для «{game}» не найдена (укажите path или добавьте add_path)."}

    manifest = _folder_manifest(save_dir)
    if not manifest:
        return {"ok": False, "error": f"Папка сохранений «{save_dir}» пуста."}

    bdir = game_saves_backups_dir(slug)
    existing = sorted(bdir.glob("save_*.zip"), reverse=True)
    if only_if_changed and existing:
        prev_manifest = _read_zip_manifest(existing[0])
        prev_sig = {k: (v.get("size"), v.get("sha256")) for k, v in prev_manifest.items()}
        cur_sig = {k: (v.get("size"), v.get("sha256")) for k, v in manifest.items()}
        if prev_sig == cur_sig:
            return {"ok": True, "skipped_unchanged": True, "game": g_name, "latest": existing[0].name}

    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    seq = 0
    zp = bdir / f"save_{stamp}_{seq:02d}.zip"
    while zp.exists():
        seq += 1
        zp = bdir / f"save_{stamp}_{seq:02d}.zip"
    meta = {
        "game": g_name,
        "slug": slug,
        "source_path": str(save_dir.resolve()),
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "files_count": len(manifest),
        "total_bytes": sum(v["size"] for v in manifest.values()),
        "files": manifest,
    }
    try:
        with tempfile.TemporaryDirectory(prefix=".noah-save-", dir=bdir) as work:
            staged = Path(work) / "backup.zip"
            with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for rel in sorted(manifest):
                    safe_zip_write(zf, save_dir / rel, arcname=rel)
                zf.writestr("noah_save_meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
            os.replace(staged, zp)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Не удалось создать бэкап сохранений: {exc}"}

    keep_n = max(1, int(keep or DEFAULT_KEEP))
    all_zips = sorted(bdir.glob("save_*.zip"), reverse=True)
    removed = 0
    for old in all_zips[keep_n:]:
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass

    return {
        "ok": True,
        "skipped_unchanged": False,
        "game": g_name,
        "slug": slug,
        "archive": zp.name,
        "path": str(zp),
        "files_count": len(manifest),
        "total_bytes": meta["total_bytes"],
        "rotated": removed,
    }


def restore_game_backup(game: str, archive: str = "latest", path: str = "") -> dict:
    """Безопасно восстановить сохранения игры из бэкапа (с защитой от zip-slip и пре-бэкапом)."""
    slug, g_name, save_dir = _resolve_game_entry(game, path)
    bdir = game_saves_backups_dir(slug)
    zips = sorted(bdir.glob("save_*.zip"), reverse=True)
    if not zips:
        return {"ok": False, "error": f"Нет бэкапов сохранений для «{g_name}»."}

    target_zip: Path | None = None
    arch_q = str(archive or "latest").strip()
    if arch_q in ("", "latest", "last", "последний"):
        target_zip = zips[0]
    else:
        cand = bdir / os.path.basename(arch_q)
        if cand.is_file():
            target_zip = cand
    if target_zip is None:
        return {"ok": False, "error": f"Архив «{arch_q}» не найден."}

    if save_dir is None:
        try:
            with zipfile.ZipFile(target_zip, "r") as zf:
                if "noah_save_meta.json" in zf.namelist():
                    meta = json.loads(zf.read("noah_save_meta.json").decode("utf-8"))
                    if meta.get("source_path"):
                        save_dir = Path(meta["source_path"])
        except Exception:
            pass
    if save_dir is None:
        return {"ok": False, "error": "Неизвестен путь назначения для восстановления сохранений."}

    pre_bak = None
    work = None
    preserve_work = False
    replaced: list[tuple[Path, Path | None]] = []
    try:
        root_res = save_dir.resolve()
        root_res.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".noah-game-restore-", dir=root_res.parent))
        pending: dict[Path, Path] = {}
        with zipfile.ZipFile(target_zip) as zf:
            for info in zf.infolist():
                if info.is_dir() or info.filename == "noah_save_meta.json":
                    continue
                rel = Path(info.filename.replace("\\", "/"))
                dst = root_res / rel
                if (not rel.parts or rel.is_absolute() or rel.drive or ":" in str(rel)
                        or ".." in rel.parts or dst.resolve() != dst or dst in pending):
                    raise ValueError(f"Небезопасный путь внутри архива: {info.filename}")
                staged = work / f"new-{len(pending)}"
                with zf.open(info) as src, staged.open("wb") as out:
                    shutil.copyfileobj(src, out)
                pending[dst] = staged
        if not pending:
            raise ValueError("В архиве нет сохранений.")

        # Validate every destination before rotating snapshots or changing live files.
        for dst in pending:
            if (dst.exists() and not dst.is_file()) or any(
                parent in pending or (parent.exists() and not parent.is_dir())
                for parent in dst.parents
            ):
                raise ValueError("Не удалось подготовить путь сохранения.")
        if root_res.is_dir() and any(p.is_file() for p in root_res.rglob("*")):
            res_pre = create_game_backup(g_name, path=str(root_res), only_if_changed=False,
                                         keep=max(DEFAULT_KEEP, len(zips) + 1))
            if not res_pre.get("ok"):
                raise OSError("Не удалось создать пре-бэкап; сохранения не изменены.")
            pre_bak = res_pre["archive"]

        for dst, staged in pending.items():
            dst.parent.mkdir(parents=True, exist_ok=True)
            old = None
            if dst.exists():
                old = work / f"old-{len(replaced)}"
                os.replace(dst, old)
            replaced.append((dst, old))
            os.replace(staged, dst)
        restored_files = len(replaced)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        for dst, old in reversed(replaced):
            try:
                if old is not None:
                    os.replace(old, dst)
                else:
                    dst.unlink(missing_ok=True)
            except OSError:
                preserve_work = True
        result = {"ok": False, "error": str(exc), "pre_backup": pre_bak}
        if preserve_work:
            result["recovery_dir"] = str(work)
        return result
    finally:
        if work is not None and not preserve_work:
            shutil.rmtree(work, ignore_errors=True)

    return {
        "ok": True,
        "game": g_name,
        "archive": target_zip.name,
        "target_dir": str(root_res),
        "restored_files": restored_files,
        "pre_backup": pre_bak,
    }


def analyze_game_saves(game: str, path: str = "", preview_chars: int = 1200) -> dict:
    """Анализ текущей папки сохранений игры + метаданные и текстовые конфиги."""
    slug, g_name, save_dir = _resolve_game_entry(game, path)
    if save_dir is None or not save_dir.is_dir():
        return {"ok": False, "error": f"Папка сохранений для «{game}» не найдена."}

    manifest = _folder_manifest(save_dir)
    if not manifest:
        return {"ok": False, "error": f"В папке «{save_dir}» нет файлов."}

    total_bytes = sum(v["size"] for v in manifest.values())
    latest_rel, latest_info = max(manifest.items(), key=lambda kv: kv[1].get("mtime", 0.0))
    latest_dt = _dt.datetime.fromtimestamp(latest_info["mtime"]).strftime("%d.%m.%Y %H:%M:%S")

    text_previews: list[dict] = []
    remaining = max(200, int(preview_chars or 1200))
    for rel in sorted(manifest.keys()):
        if Path(rel).suffix.lower() not in _TEXT_META_EXTS:
            continue
        fp = save_dir / rel
        try:
            txt = fp.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            continue
        if not txt:
            continue
        snippet = txt[: min(400, remaining)]
        text_previews.append({"file": rel, "snippet": snippet})
        remaining -= len(snippet)
        if remaining <= 0 or len(text_previews) >= 4:
            break

    bdir = game_saves_backups_dir(slug)
    zips = sorted(bdir.glob("save_*.zip"), reverse=True)
    diff_summary = None
    if zips:
        diff_summary = compare_manifests(_read_zip_manifest(zips[0]), manifest)

    return {
        "ok": True,
        "game": g_name,
        "slug": slug,
        "path": str(save_dir),
        "files_count": len(manifest),
        "total_bytes": total_bytes,
        "latest_file": latest_rel,
        "latest_mtime": latest_dt,
        "backups_count": len(zips),
        "latest_backup": zips[0].name if zips else "",
        "diff_from_latest_backup": diff_summary,
        "text_previews": text_previews,
    }


def compare_manifests(old_m: dict[str, dict], new_m: dict[str, dict]) -> dict:
    old_keys = set(old_m.keys())
    new_keys = set(new_m.keys())
    added = sorted(new_keys - old_keys)
    removed = sorted(old_keys - new_keys)
    changed = sorted(
        k for k in (old_keys & new_keys)
        if old_m[k].get("size") != new_m[k].get("size")
        or (old_m[k].get("sha256") and new_m[k].get("sha256") and old_m[k]["sha256"] != new_m[k]["sha256"])
    )
    old_sz = sum(int(v.get("size") or 0) for v in old_m.values())
    new_sz = sum(int(v.get("size") or 0) for v in new_m.values())
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "size_delta_bytes": new_sz - old_sz,
    }


def auto_backup_tracked_games(only_if_changed: bool = True, keep: int = DEFAULT_KEEP) -> dict:
    """Фоновый бэкап всех отслеживаемых игр (создаёт архив только при изменении файлов)."""
    cfg = _load_config()
    games = cfg.get("games") or {}
    created = 0
    skipped = 0
    errors = 0
    for slug, entry in games.items():
        res = create_game_backup(
            str(entry.get("name") or slug),
            path=str(entry.get("path") or ""),
            only_if_changed=bool(only_if_changed),
            keep=keep,
        )
        if not res.get("ok"):
            errors += 1
        elif res.get("skipped_unchanged"):
            skipped += 1
        else:
            created += 1
    return {"total": len(games), "created": created, "skipped": skipped, "errors": errors}


def game_saves(
    action: str = "list",
    game: str = "",
    path: str = "",
    archive: str = "latest",
    archive_b: str = "",
    only_if_changed: bool = False,
    keep: int = DEFAULT_KEEP,
) -> str:
    """Единое действие управления сохранениями игр: scan/list/add_path/remove_path/backup/backups/restore/analyze/compare."""
    act = str(action or "list").strip().lower()

    if act == "scan":
        found = scan_game_saves()
        if not found:
            return "Автопоиск: папки с сохранениями игр в стандартных местах не обнаружены."
        lines = [f"Найдено папок с сохранениями игр: {len(found)}:"]
        for i, it in enumerate(found[:20], 1):
            lines.append(
                f"  {i}. {it['game']} ({it['save_hits']} сейв-файлов из {it['total_files']}) → {it['path']}"
            )
        return "\n".join(lines)

    if act == "list":
        cfg = _load_config()
        games = cfg.get("games") or {}
        if not games:
            return "Отслеживаемых игр пока нет. Запустите action='scan' или добавьте через action='add_path'."
        lines = [f"Отслеживаемые игры ({len(games)}):"]
        for slug, entry in sorted(games.items()):
            b_cnt = len(list(game_saves_backups_dir(slug).glob("save_*.zip")))
            lines.append(f"  • {entry.get('name', slug)} [{slug}]: {entry.get('path')} (бэкапов: {b_cnt})")
        return "\n".join(lines)

    if act == "add_path":
        p = Path(str(path or "")).expanduser()
        if not str(path or "").strip() or not p.is_dir():
            return f"Укажите существующую папку сохранений игры (получено: {path!r})."
        g_name = str(game or p.name).strip()
        slug = _slugify(g_name)
        cfg = _load_config()
        cfg["games"][slug] = {"name": g_name, "path": str(p.resolve())}
        _save_config(cfg)
        return f"Игра «{g_name}» ({slug}) добавлена: {p.resolve()}"

    if act == "remove_path":
        slug = _slugify(game)
        cfg = _load_config()
        if slug not in cfg["games"]:
            return f"Игра «{game}» не найдена в списке отслеживания."
        removed = cfg["games"].pop(slug)
        _save_config(cfg)
        return f"Игра «{removed.get('name', slug)}» удалена из отслеживания (бэкапы сохранены)."

    if act == "backup":
        res = create_game_backup(game, path=path, only_if_changed=bool(only_if_changed), keep=keep)
        if not res.get("ok"):
            return f"Бэкап не выполнен: {res.get('error')}"
        if res.get("skipped_unchanged"):
            return f"Сохранения «{res['game']}» не изменились — оставлен последний бэкап {res['latest']}."
        sz_kb = round(res["total_bytes"] / 1024, 1)
        return (
            f"Бэкап сохранений «{res['game']}» создан: {res['archive']} "
            f"({res['files_count']} файлов, {sz_kb} КБ, удалено старых по ротации: {res['rotated']})."
        )

    if act == "backups":
        slug, g_name, _ = _resolve_game_entry(game, path)
        if game:
            zips = sorted(game_saves_backups_dir(slug).glob("save_*.zip"), reverse=True)
            if not zips:
                return f"Бэкапов для «{g_name}» пока нет."
            lines = [f"Бэкапы «{g_name}» ({len(zips)}):"]
            for i, z in enumerate(zips[:15], 1):
                sz_kb = round(z.stat().st_size / 1024, 1)
                lines.append(f"  {i}. {z.name} ({sz_kb} КБ)")
            return "\n".join(lines)
        root = backups_dir(resolve_backup_root()) / "game_saves"
        if not root.is_dir():
            return "Бэкапов сохранений игр пока нет."
        lines = ["Бэкапы сохранений игр:"]
        for sub in sorted(root.iterdir()):
            if sub.is_dir():
                cnt = len(list(sub.glob("save_*.zip")))
                if cnt:
                    lines.append(f"  • {sub.name}: {cnt} архив(ов)")
        return "\n".join(lines) if len(lines) > 1 else "Бэкапов сохранений игр пока нет."

    if act == "restore":
        res = restore_game_backup(game, archive=archive, path=path)
        if not res.get("ok"):
            details = f"Восстановление не выполнено: {res.get('error')}"
            if res.get("recovery_dir"):
                details += f" Исходные файлы сохранены в: {res['recovery_dir']}."
            return details
        extra = f" (пре-бэкап: {res['pre_backup']})" if res.get("pre_backup") else ""
        return (
            f"Сохранения «{res['game']}» восстановлены из {res['archive']} "
            f"в {res['target_dir']} ({res['restored_files']} файлов){extra}."
        )

    if act == "analyze":
        res = analyze_game_saves(game, path=path)
        if not res.get("ok"):
            return f"Анализ не выполнен: {res.get('error')}"
        sz_kb = round(res["total_bytes"] / 1024, 1)
        lines = [
            f"Анализ сохранений «{res['game']}» ({res['path']}):",
            f"• Файлов/слотов: {res['files_count']} ({sz_kb} КБ)",
            f"• Последнее сохранение: {res['latest_file']} ({res['latest_mtime']})",
            f"• Бэкапов: {res['backups_count']} (последний: {res['latest_backup'] or 'нет'})",
        ]
        diff = res.get("diff_from_latest_backup")
        if diff:
            lines.append(
                f"• Отличие от последнего бэкапа: +{len(diff['added'])} / "
                f"~{len(diff['changed'])} / -{len(diff['removed'])} "
                f"(дельта {diff['size_delta_bytes']:+d} байт)"
            )
        for tp in res.get("text_previews") or []:
            lines.append(f"--- {tp['file']} ---\n{tp['snippet']}")
        return "\n".join(lines)

    if act == "compare":
        slug, g_name, save_dir = _resolve_game_entry(game, path)
        bdir = game_saves_backups_dir(slug)
        zips = sorted(bdir.glob("save_*.zip"), reverse=True)
        if not zips:
            return f"Нет бэкапов для сравнения по игре «{g_name}»."
        z1 = bdir / os.path.basename(archive) if archive not in ("", "latest") else zips[0]
        if not z1.is_file():
            return f"Бэкап не найден: {archive}"
        if archive_b:
            z2 = bdir / os.path.basename(archive_b)
            if not z2.is_file():
                return f"Бэкап не найден: {archive_b}"
            diff = compare_manifests(_read_zip_manifest(z2), _read_zip_manifest(z1))
            label = f"{z2.name} → {z1.name}"
        else:
            if save_dir is None or not save_dir.is_dir():
                return f"Не найдена текущая папка сохранений для «{g_name}»."
            diff = compare_manifests(_read_zip_manifest(z1), _folder_manifest(save_dir))
            label = f"{z1.name} → текущее состояние"
        return (
            f"Сравнение сохранений «{g_name}» ({label}):\n"
            f"• Новых файлов: {len(diff['added'])} ({', '.join(diff['added'][:8]) or 'нет'})\n"
            f"• Изменено: {len(diff['changed'])} ({', '.join(diff['changed'][:8]) or 'нет'})\n"
            f"• Удалено: {len(diff['removed'])} ({', '.join(diff['removed'][:8]) or 'нет'})\n"
            f"• Изменение размера: {diff['size_delta_bytes']:+d} байт"
        )

    return "Неизвестное action для game_saves."


register(Action(
    name="game_saves",
    description="Сохранения игр: автопоиск (scan), список (list), добавление папки (add_path), "
                "бэкап с ротацией (backup/backups), восстановление (restore), анализ и сравнение (analyze/compare).",
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["scan", "list", "add_path", "remove_path", "backup", "backups", "restore", "analyze", "compare"],
            },
            "game": {"type": "string", "description": "Название или slug игры"},
            "path": {"type": "string", "description": "Путь к папке сохранений (опционально)"},
            "archive": {"type": "string", "description": "Имя архива бэкапа или 'latest'"},
            "archive_b": {"type": "string", "description": "Второй архив для сравнения"},
            "only_if_changed": {"type": "boolean", "description": "Пропускать бэкап, если файлы не изменились"},
            "keep": {"type": "integer", "description": "Сколько бэкапов сохранять при ротации (по умолчанию 10)"},
        },
        "required": ["action"],
    },
    risk=lambda args: "safe" if str((args or {}).get("action") or "list").strip().lower() in ("scan", "list", "backups", "analyze", "compare") else "confirm",
    func=game_saves,
))
