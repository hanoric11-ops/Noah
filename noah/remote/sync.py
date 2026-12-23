"""Модуль полной синхронизации ПК и вызова тяжёлых функций Ноя.

Обеспечивает единый интерфейс для веб-пульта, VPS-релея, Telegram-моста и
Android-клиента NoahMobile:
  • Сессии и история чатов (Memory SQLite);
  • Профили (переключение, список, привязки);
  • Долгосрочная память (поиск / запоминание / статистика KnowledgeStore);
  • Напоминания и уведомления (ReminderStore);
  • Контакты, проекты, привычки (PersonalStore);
  • Мониторинг ПК (CPU, RAM, диск, батарея, мозг, релей) и скриншот экрана;
  • Резервные копии (список / создание ZIP-бэкапа);
  • Асинхронный реестр тяжёлых задач ПК (Studio, AppGen, ArchMap, RAG,
    Fine-tune, Code Review, Skill Forge, Browser Use) с выдачей артефактов;
  • Чанковая сборка больших файлов PairDrop (для передачи через VPS-релей).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from noah.paths import app_data_dir

_HEAVY_LOCK = threading.Lock()
_HEAVY_JOBS: dict[str, dict[str, Any]] = {}
_MAX_HEAVY_HISTORY = 40
_HEAVY_RETRY_SECONDS = 15 * 60
_HEAVY_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")


class HeavyJobRequestError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


_CHUNK_LOCK = threading.Lock()
_SHARE_CHUNKS: dict[str, dict[str, Any]] = {}
_MOBILE_SHARE_CHUNKS: dict[tuple[str, str], dict[str, Any]] = {}


def active_profile_name() -> str:
    try:
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
        return str(((cfg.get("profiles") or {}).get("active")) or "default").strip() or "default"
    except Exception:
        return "default"


def profiles_snapshot() -> dict[str, Any]:
    try:
        from noah.config import load as load_cfg
        cfg = load_cfg() or {}
        prof = cfg.get("profiles") or {}
        active = str(prof.get("active") or "default").strip() or "default"
        known = list(prof.get("known") or ["default"])
        if active not in known:
            known.insert(0, active)
        data = prof.get("data") or {}
        uname = str((data.get(active) or {}).get("user_name") or cfg.get("user_name") or "")
        return {"ok": True, "active": active, "known": known, "user_name": uname}
    except Exception as exc:
        return {"ok": False, "active": "default", "known": ["default"], "error": str(exc)}


def switch_profile_local(name: str) -> dict[str, Any]:
    clean = str(name or "").strip()[:48]
    if not clean:
        return {"ok": False, "error": "Имя профиля не задано."}
    from noah.config import load as load_cfg, save as save_cfg
    cfg = load_cfg() or {}
    prof = cfg.setdefault("profiles", {})
    known = prof.setdefault("known", ["default"])
    if clean not in known:
        known.append(clean)
    prof.setdefault("data", {}).setdefault(clean, {})
    prof["active"] = clean
    save_cfg(cfg)
    return {"ok": True, "active": clean, "known": known}


# ------------------------------------------------------------------ сессии чата
def _memory_db_path() -> Path:
    return Path(app_data_dir()) / "memory.db"


def list_chat_sessions(limit: int = 40) -> list[dict[str, Any]]:
    from noah.memory import Memory
    mem = Memory(_memory_db_path(), profile=active_profile_name())
    try:
        return mem.list_sessions(limit=limit)
    finally:
        mem.close()


def get_session_messages(session_id: str, limit: int = 200) -> list[dict[str, Any]]:
    from noah.memory import Memory
    mem = Memory(_memory_db_path(), profile=active_profile_name())
    try:
        if not session_id:
            sessions = mem.list_sessions(limit=1)
            if not sessions:
                return []
            session_id = str(sessions[0]["session"])
        return mem.get_history(session_id, limit=limit)
    finally:
        mem.close()


def delete_chat_session(session_id: str) -> int:
    from noah.memory import Memory
    mem = Memory(_memory_db_path(), profile=active_profile_name())
    try:
        return int(mem.delete_session(session_id))
    finally:
        mem.close()


# ------------------------------------------------------------------ память / знания
def memory_snapshot(query: str = "", limit: int = 25) -> dict[str, Any]:
    mem: dict[str, Any] = {"facts": 0, "reflections": 0, "note": "", "items": []}
    try:
        from noah.mind.memory import KnowledgeStore
        db = Path(app_data_dir()) / "mind" / "memory.db"
        if db.is_file():
            store = KnowledgeStore(str(db))
            try:
                st = store.stats()
                mem["facts"] = int(st.get("notes", 0))
                mem["reflections"] = int(st.get("reflections", 0))
                q = str(query or "").strip()
                prof = active_profile_name()
                if q and hasattr(store, "search_notes"):
                    mem["items"] = store.search_notes(q, limit=limit, profile=prof)
                elif hasattr(store, "recent_notes"):
                    mem["items"] = store.recent_notes(limit=limit, profile=prof)
            finally:
                store.close()
    except Exception as exc:
        mem["note"] = f"разум недоступен: {exc}"
    return mem


def remember_fact(text: str, topic: str = "общие факты") -> dict[str, Any]:
    val = str(text or "").strip()
    if not val:
        return {"ok": False, "error": "Пустой текст факта."}
    try:
        from noah.mind.memory import KnowledgeStore
        db = Path(app_data_dir()) / "mind" / "memory.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        store = KnowledgeStore(str(db))
        try:
            nid = store.remember(
                val,
                topic=str(topic or "мобильный"),
                kind="факт",
                importance=3,
                source="remote",
                profile=active_profile_name(),
            )
            return {"ok": True, "id": nid, "message": "Сохранено в общую память ПК."}
        finally:
            store.close()
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ------------------------------------------------------------------ личное + напоминания
def personal_snapshot() -> dict[str, Any]:
    from noah.personal import PersonalStore
    db = Path(app_data_dir()) / "personal.db"
    ps = PersonalStore(db, profile=active_profile_name())
    try:
        return {
            "prefs": ps.prefs_list(),
            "habits": ps.prefs_list(category="привычки"),
            "contacts": ps.contacts_list(),
            "projects": ps.projects_list(),
            "skills": ps.skills_list(),
        }
    finally:
        ps.close()


def mutate_personal(
    kind: str,
    action: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    from noah.personal import PersonalStore
    db = Path(app_data_dir()) / "personal.db"
    ps = PersonalStore(db, profile=active_profile_name())
    act = str(action or "add").lower()
    try:
        if kind == "contacts":
            if act == "delete":
                ok = ps.contacts_delete(int(payload.get("id") or 0))
                return {"ok": ok, "contacts": ps.contacts_list()}
            cid = ps.contacts_add(
                str(payload.get("name") or ""),
                str(payload.get("phone") or ""),
                str(payload.get("email") or ""),
                str(payload.get("note") or ""),
            )
            return {"ok": bool(cid), "id": cid, "contacts": ps.contacts_list()}
        if kind == "projects":
            if act == "delete":
                ok = ps.projects_delete(int(payload.get("id") or 0))
                return {"ok": ok, "projects": ps.projects_list()}
            pid = ps.projects_add(
                str(payload.get("name") or ""),
                str(payload.get("path") or ""),
                str(payload.get("note") or ""),
            )
            return {"ok": bool(pid), "id": pid, "projects": ps.projects_list()}
        if kind in ("habits", "prefs"):
            cat = "привычки" if kind == "habits" else str(payload.get("category") or "прочее")
            if act == "delete":
                ok = ps.prefs_delete(int(payload.get("id") or 0))
                return {"ok": ok, "items": ps.prefs_list(category=cat if kind == "habits" else None)}
            val = str(payload.get("value") or payload.get("text") or "").strip()
            pid = ps.prefs_add(cat, val)
            return {"ok": bool(pid), "id": pid, "items": ps.prefs_list(category=cat if kind == "habits" else None)}
        return {"ok": False, "error": f"Неизвестный раздел: {kind}"}
    finally:
        ps.close()


def reminders_snapshot() -> dict[str, Any]:
    from noah.reminders import ReminderStore, fmt_local
    db = Path(app_data_dir()) / "reminders.db"
    rs = ReminderStore(db, profile=active_profile_name())
    try:
        items = rs.pending(limit=40)
        for it in items:
            it["due_str"] = fmt_local(float(it["due_ts"]))
        notifs = rs.notifications(limit=30)
        return {"ok": True, "items": items, "notifications": notifs}
    finally:
        rs.close()


def mutate_reminder(action: str, payload: dict[str, Any]) -> dict[str, Any]:
    from noah.reminders import ReminderStore, fmt_local, parse_due, parse_reminder_input
    db = Path(app_data_dir()) / "reminders.db"
    rs = ReminderStore(db, profile=active_profile_name())
    act = str(action or "add").lower()
    try:
        if act == "done":
            rs.mark_done(int(payload.get("id") or 0))
            return {"ok": True, "items": rs.pending(limit=40)}
        if act == "delete":
            ok = rs.delete(int(payload.get("id") or 0))
            return {"ok": ok, "items": rs.pending(limit=40)}
        raw_text = str(payload.get("text") or "").strip()
        raw_when = str(payload.get("when") or "").strip()
        if not raw_text:
            return {"ok": False, "error": "Укажите текст напоминания."}
        clean_text, parsed_when = parse_reminder_input(raw_text)
        due_expr = raw_when or parsed_when or "+1h"
        ts = parse_due(due_expr)
        if ts is None:
            return {"ok": False, "error": f"Не распознал время «{due_expr}»."}
        rid = rs.add(clean_text or raw_text, ts)
        items = rs.pending(limit=40)
        for it in items:
            it["due_str"] = fmt_local(float(it["due_ts"]))
        return {
            "ok": True,
            "id": rid,
            "due_str": fmt_local(ts),
            "items": items,
            "message": f"Напомню «{clean_text or raw_text}» ({fmt_local(ts)}).",
        }
    finally:
        rs.close()


# ------------------------------------------------------------------ скриншот и бэкапы
_MOBILE_SCREEN_LOCK = threading.Lock()


def capture_mobile_screen() -> bytes:
    """Capture the first monitor in memory, without creating a saved screenshot."""
    from io import BytesIO
    from mss import mss
    from PIL import Image

    with _MOBILE_SCREEN_LOCK, mss() as grabber:
        shot = grabber.grab(grabber.monitors[1])
        image = Image.frombytes("RGB", shot.size, shot.rgb)
        image.thumbnail((1280, 720))
        payload = BytesIO()
        image.save(payload, format="JPEG", quality=75)
        return payload.getvalue()


def capture_pc_screenshot() -> dict[str, Any]:
    """Снять скриншот ПК и вернуть путь/имя (без раскрытия приватных путей)."""
    try:
        from noah.actions.system import take_screenshot
        sdir = Path(app_data_dir()) / "screenshots"
        sdir.mkdir(parents=True, exist_ok=True)
        fname = f"pc_{int(time.time())}.png"
        target = sdir / fname
        out = str(take_screenshot(save_path=str(target)) or "")
        if target.is_file() and target.stat().st_size > 0:
            return {
                "ok": True,
                "name": target.name,
                "path": str(target),
                "size": int(target.stat().st_size),
                "url": f"/api/screenshot?raw=1&file={target.name}",
                "message": out,
            }
        m = re.search(r"([A-Za-z]:\\[^\n]+|/[^\n]+\.(?:png|jpg|jpeg))", out)
        if m and Path(m.group(1)).is_file():
            p = Path(m.group(1))
            return {
                "ok": True,
                "name": p.name,
                "path": str(p),
                "size": int(p.stat().st_size),
                "url": f"/api/screenshot?raw=1&file={p.name}",
                "message": out,
            }
        return {"ok": False, "message": out or "Не удалось сделать снимок экрана."}
    except Exception as exc:
        return {"ok": False, "message": f"Ошибка снимка экрана: {exc}"}


def resolve_screenshot_file(filename: str) -> Path | None:
    clean = os.path.basename(str(filename or "").replace("\\", "/")).strip()
    if not clean or clean.startswith("."):
        return None
    cand = Path(app_data_dir()) / "screenshots" / clean
    if cand.is_file():
        return cand
    return None


def backups_list() -> list[dict[str, Any]]:
    from noah import backup
    return backup.list_backups(backup.resolve_backup_root())


def create_pc_backup(tag: str = "mobile") -> dict[str, Any]:
    from noah import __version__, backup
    root = backup.resolve_backup_root()
    z = backup.create_backup(root, tag=str(tag or "mobile"), version=__version__)
    backup.rotate(root, 8)
    return {
        "ok": z.is_file(),
        "name": z.name,
        "size_kb": int(z.stat().st_size / 1024) if z.is_file() else 0,
        "items": backup.list_backups(root),
        "message": f"Резервная копия создана: {z.name}",
    }


# ------------------------------------------------------------------ чанковый PairDrop
def save_share_chunk(
    *,
    upload_id: str,
    name: str,
    seq: int,
    total: int,
    data_b64: str,
    max_bytes: int = 25 * 1024 * 1024,
    mobile_scope: str = "",
) -> dict[str, Any]:
    from noah.remote_share import _safe_share_name, _share_dir, list_shared_files, MAX_SHARE_FILES

    ok_name, clean_name, err = _safe_share_name(name)
    if not ok_name:
        return {"ok": False, "message": err}
    uid = re.sub(r"[^A-Za-z0-9_-]", "", str(upload_id or ""))[:40]
    if not uid:
        return {"ok": False, "message": "Нужен upload_id."}
    if total <= 0 or total > 512 or seq < 0 or seq >= total:
        return {"ok": False, "message": "Некорректные seq/total."}
    part_b64 = re.sub(r"\s+", "", str(data_b64 or ""))
    if not part_b64 or not re.fullmatch(r"[A-Za-z0-9+/=]+", part_b64):
        return {"ok": False, "message": "Некорректный base64 чанка."}

    if mobile_scope and len(part_b64) > 480 * 1024:
        return {"ok": False, "message": "Чанк больше 480 КиБ."}
    max_b64_len = 4 * ((max_bytes + 2) // 3)
    now = time.monotonic()
    uploads = _MOBILE_SHARE_CHUNKS if mobile_scope else _SHARE_CHUNKS
    key = (mobile_scope, uid) if mobile_scope else uid
    with _CHUNK_LOCK:
        ttl = 300 if mobile_scope else 3600
        for stale in [k for k, v in uploads.items() if now - v["ts"] > ttl]:
            uploads.pop(stale, None)
        if key not in uploads:
            if mobile_scope and (len(uploads) >= 8 or sum(k[0] == mobile_scope for k in uploads) >= 2):
                return {"ok": False, "message": "Слишком много незавершённых загрузок."}
            if not mobile_scope and len(uploads) >= 32:
                uploads.pop(min(uploads, key=lambda k: uploads[k]["ts"]), None)
        st = uploads.setdefault(key, {"name": clean_name, "total": total, "parts": {}, "b64_len": 0, "ts": now})
        if st["name"] != clean_name or int(st["total"]) != total:
            return {"ok": False, "message": "Параметры чанка не совпадают с началом загрузки."}
        old_part = st["parts"].get(seq, "")
        if mobile_scope and old_part and old_part != part_b64:
            return {"ok": False, "message": "Содержимое чанка изменилось. Начните загрузку заново."}
        st["ts"] = now
        st["b64_len"] += len(part_b64) - len(old_part)
        if st["b64_len"] > max_b64_len:
            uploads.pop(key, None)
            return {"ok": False, "message": "Файл больше 25 МБ."}
        st["parts"][seq] = part_b64
        if len(st["parts"]) < total:
            return {"ok": True, "partial": True, "received": len(st["parts"]), "total": total}
        uploads.pop(key, None)
        full_b64 = "".join(st["parts"][i] for i in range(total))

    try:
        full = base64.b64decode(full_b64, validate=True)
    except Exception:
        return {"ok": False, "message": "Некорректный итоговый base64 файла."}
    if len(full) > max_bytes:
        return {"ok": False, "message": "Файл больше 25 МБ."}

    if len(list_shared_files(skip_links=bool(mobile_scope))) >= MAX_SHARE_FILES:
        return {"ok": False, "message": f"Лимит папки обмена ({MAX_SHARE_FILES} файлов)."}
    target = _share_dir() / clean_name
    if mobile_scope:
        try:
            with target.open("xb") as stream:
                stream.write(full)
        except FileExistsError:
            return {"ok": False, "message": "Файл с таким именем уже существует."}
        except OSError:
            return {"ok": False, "message": "Не удалось сохранить файл."}
    else:
        target.write_bytes(full)
    return {
        "ok": True,
        "partial": False,
        "name": clean_name,
        "size": len(full),
        "message": f"Файл «{clean_name}» ({len(full)} Б) собран и сохранён локально.",
    }


# ------------------------------------------------------------------ тяжёлые фичи ПК
_SAFE_ARTIFACT_EXTS = frozenset({
    ".md", ".txt", ".pdf", ".docx", ".xlsx", ".csv", ".fb2", ".html",
    ".svg", ".png", ".jpg", ".jpeg", ".webp", ".mp4", ".wav", ".ogg",
    ".mp3", ".json", ".zip", ".py",
})


def _extract_artifacts(output_text: str) -> list[dict[str, Any]]:
    """Найти созданные безопасные файлы-результаты в текстовом отчёте действия."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    rx = re.compile(r"([A-Za-z]:\\[^\s\"'<>|]+|/[^\s\"'<>|]+)")
    for m in rx.finditer(str(output_text or "")):
        raw = m.group(1).rstrip(".,;:)]}")
        if raw in seen:
            continue
        p = Path(raw)
        if not p.is_file():
            continue
        if p.suffix.lower() not in _SAFE_ARTIFACT_EXTS:
            continue
        if p.name.lower() in (
            "noah.token", "config.json", "secrets.json", "supervisor_ipc.json",
            "selfdev_evolution_runtime.json", "selfdev_usage_runtime.json",
            "main_runtime.json",
        ):
            continue
        try:
            sz = int(p.stat().st_size)
        except OSError:
            continue
        if sz <= 0 or sz > 32 * 1024 * 1024:
            continue
        seen.add(raw)
        found.append({"name": p.name, "path": str(p.resolve()), "size": sz})
    return found[:8]


def _run_heavy_target(kind: str, prompt: str, params: dict[str, Any], confirmed: bool) -> str:
    from noah.actions import REGISTRY, effective_risk, execute
    from noah.actions.registry import ActionFailure

    k = str(kind or "").strip().lower()
    p = dict(params or {})
    txt = str(prompt or p.get("prompt") or p.get("topic") or p.get("query") or "").strip()

    def _call(_action_name: str, /, **kw) -> str:
        if _action_name not in REGISTRY:
            return ActionFailure(f"Действие «{_action_name}» не зарегистрировано.", "error")
        return execute(_action_name, kw, confirmed=confirmed is True)

    if k == "studio":
        mode = str(p.get("mode") or "book").strip().lower()
        if mode == "book":
            return _call(
                "studio_book",
                topic=txt or "Заметки и идеи",
                title=str(p.get("title") or ""),
                chapters=max(1, min(12, int(p.get("chapters") or 2))),
                words_per_chapter=max(80, min(1500, int(p.get("words_per_chapter") or 250))),
                fmt=str(p.get("fmt") or "md"),
                use_llm=bool(p.get("use_llm", True)),
            )
        if mode == "image":
            return _call("studio_generate_image", prompt=txt or "minimalist studio illustration")
        if mode == "video":
            return _call("studio_video", prompt=txt or "calm atmospheric timelapse")
        if mode == "movie":
            return _call("studio_movie", prompt=txt or "short visual story")
        if mode == "text":
            return _call("studio_text", prompt=txt or "Сформируй краткую сводку.")
        if mode == "gallery":
            return _call("studio_gallery", limit=int(p.get("limit") or 20))
        return _call("studio_status")

    if k == "appgen":
        mode = str(p.get("mode") or "generate").strip().lower()
        if mode == "list":
            return _call("appgen_list")
        from noah.actions.appgen import appgen_suggest_name
        raw_name = str(p.get("name") or "").strip()
        name = raw_name or appgen_suggest_name(description=txt or "MobileApp")
        return _call(
            "appgen_generate",
            name=name,
            description=str(p.get("description") or txt or name),
            kind=str(p.get("kind") or "web"),
            template=str(p.get("template") or "default"),
            use_llm=bool(p.get("use_llm", True)),
        )

    if k == "archmap":
        fmt = str(p.get("fmt") or "svg").strip().lower()
        repo_path = str(p.get("repo_path") or p.get("path") or "").strip()
        return _call("archmap_generate", fmt=fmt, repo_path=repo_path, description=txt)

    if k == "rag":
        mode = str(p.get("mode") or ("ingest" if p.get("path") else "query")).strip().lower()
        from noah.mind.knowledge import SemanticLayer
        from noah.mind.memory import KnowledgeStore
        db = Path(app_data_dir()) / "mind" / "memory.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        store = KnowledgeStore(str(db))
        try:
            layer = SemanticLayer(store, profile=active_profile_name())
            if mode == "ingest":
                doc_path = str(p.get("path") or txt).strip()
                res = layer.ingest_document(doc_path, source="remote", topic=p.get("topic"))
                if res.get("status") != "ok":
                    return ActionFailure("Документ не добавлен: нет доступного текста для индексации.")
                return f"RAG индексация: {res}"
            q = txt or str(p.get("query") or "")
            res = layer.retrieve(q, top_k=int(p.get("top_k") or 6))
            notes = res.get("notes") or res.get("items") or []
            if not notes:
                return f"RAG поиск «{q}»: совпадений не найдено."
            lines = [f"RAG поиск «{q}» ({len(notes)} совп.):"]
            for n in notes[:6]:
                lines.append(f"• {str(n.get('content') or n)[:240]}")
            return "\n".join(lines)
        finally:
            store.close()

    if k == "finetune":
        mode = str(p.get("mode") or "check").strip().lower()
        if mode == "prepare":
            return _call(
                "brain_finetune_prepare",
                vram_gb=float(p.get("vram_gb") or 5.5),
                fmt=str(p.get("fmt") or "sharegpt"),
                unlimited=bool(p.get("unlimited", False)),
            )
        if mode == "run":
            return _call(
                "brain_finetune_run",
                script_path=str(p.get("script_path") or ""),
                dry_run=bool(p.get("dry_run", True)),
            )
        return _call("brain_finetune_check")

    if k == "review":
        return _call(
            "code_review_gate",
            path=str(p.get("path") or ""),
            code=str(p.get("code") or ""),
            project_dir=str(p.get("project_dir") or txt or ""),
            use_llm=bool(p.get("use_llm", True)),
        )

    if k == "skill":
        return _call(
            "skill_forge",
            action=str(p.get("mode") or "create"),
            name=str(p.get("name") or txt[:32] or "custom_skill"),
            goal=txt or str(p.get("goal") or ""),
        )

    if k == "browser":
        if not txt:
            return _call("browser_status")
        return _call("browser_search", task=txt)

    if k == "screenshot":
        res = capture_pc_screenshot()
        if res.get("ok") is not True:
            return ActionFailure(str(res.get("message") or "Не удалось сделать снимок экрана."))
        return str(res.get("path") or res.get("message") or "")

    if k == "action":
        aname = str(p.get("name") or txt).strip()
        aargs = p.get("args") if isinstance(p.get("args"), dict) else {}
        if aname not in REGISTRY:
            return ActionFailure(f"Неизвестное действие: {aname}", "error")
        try:
            from noah.config import load as load_config
            policy_cfg = load_config(strict_policy=True)
            if not isinstance(policy_cfg, dict):
                raise ValueError("Invalid action permissions")
        except Exception:
            return ActionFailure("Политика разрешений недоступна; действие не запущено.", "error")
        risk = effective_risk(aname, aargs, policy_cfg)
        if risk == "deny":
            return ActionFailure(f"Действие «{aname}» запрещено настройками разрешений пользователя.", "denied")
        if risk == "confirm" and not confirmed:
            return ActionFailure(f"Действие «{aname}» требует подтверждения (confirmed=True).", "confirmation_required")
        return execute(aname, aargs, confirmed=confirmed is True)

    return ActionFailure(f"Неизвестная тяжёлая операция: {k}", "error")


def start_heavy_job(
    *,
    kind: str,
    prompt: str = "",
    params: dict[str, Any] | None = None,
    confirmed: bool = False,
    sync_wait_s: float = 0.0,
    request_id: str | None = None,
    request_scope: object = None,
) -> dict[str, Any]:
    """Reserve a job before starting work; retries reuse its existing handle."""
    key = signature = None
    kind = str(kind or "").strip().lower()
    prompt = str(prompt or "")
    params = params or {}
    confirmed = confirmed is True
    if request_id is not None:
        if not isinstance(request_id, str) or not _HEAVY_REQUEST_ID.fullmatch(request_id):
            raise HeavyJobRequestError(400, "Некорректный request_id тяжёлой задачи.")
        key = (request_scope, request_id)
        try:
            wire = json.dumps([kind, prompt, params, confirmed], ensure_ascii=True,
                              sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise HeavyJobRequestError(400, "Некорректные параметры тяжёлой задачи.") from exc
        signature = hashlib.sha256(wire.encode("utf-8")).digest()
        params = json.loads(wire)[2]
    existing = None
    with _HEAVY_LOCK:
        now = time.monotonic()
        if key is not None:
            existing = next((j for j in _HEAVY_JOBS.values()
                             if j.get("_request_key") == key and
                             (j["status"] == "running" or j.get("_retry_until", 0) > now)), None)
            if existing is not None and existing["_signature"] != signature:
                raise HeavyJobRequestError(409, "Этот request_id уже использован с другими параметрами.")
        if existing is None:
            if len(_HEAVY_JOBS) >= _MAX_HEAVY_HISTORY:
                evictable = [j for j in _HEAVY_JOBS.values()
                             if j["status"] != "running" and j.get("_retry_until", 0) <= now]
                if not evictable:
                    raise HeavyJobRequestError(429, "Очередь задач занята; попробуйте позже.")
                oldest = min(evictable, key=lambda j: j["created_ts"])
                _HEAVY_JOBS.pop(oldest["job_id"])
            job_id = f"job_{uuid.uuid4().hex[:10]}"
            ev = threading.Event()
            job: dict[str, Any] = {
                "job_id": job_id,
                "kind": kind,
                "prompt": prompt[:160],
                "status": "running",
                "created_ts": round(time.time(), 2),
                "finished_ts": 0.0,
                "elapsed_s": 0.0,
                "summary": "",
                "error": "",
                "artifacts": [],
                "_done": ev,
                "_request_key": key,
                "_signature": signature,
            }
            _HEAVY_JOBS[job_id] = job
    if existing is not None:
        if sync_wait_s > 0:
            existing["_done"].wait(timeout=float(sync_wait_s))
        with _HEAVY_LOCK:
            return _public_job(existing)

    def _worker() -> None:
        t0 = time.time()
        try:
            out = _run_heavy_target(job["kind"], prompt, params or {}, confirmed)
            from noah.actions.registry import ActionFailure
            status = out.status if isinstance(out, ActionFailure) else "done"
            if status == "done" and isinstance(out, str) and out.lstrip().startswith("{"):
                try:
                    payload = json.loads(out)
                except ValueError:
                    payload = None
                if isinstance(payload, dict) and payload.get("ok") is False:
                    status = "error"
            arts = _extract_artifacts(out) if status == "done" else []
            with _HEAVY_LOCK:
                job["status"] = status
                job["summary"] = str(out)[:8000] if status == "done" else ""
                job["error"] = str(out)[:8000] if status != "done" else ""
                job["artifacts"] = arts
                if key is not None:
                    job["_retry_until"] = time.monotonic() + _HEAVY_RETRY_SECONDS
                job["finished_ts"] = round(time.time(), 2)
                job["elapsed_s"] = round(time.time() - t0, 2)
        except Exception as exc:
            with _HEAVY_LOCK:
                job["status"] = "error"
                job["error"] = f"{type(exc).__name__}: {exc}"
                if key is not None:
                    job["_retry_until"] = time.monotonic() + _HEAVY_RETRY_SECONDS
                job["finished_ts"] = round(time.time(), 2)
                job["elapsed_s"] = round(time.time() - t0, 2)
        finally:
            ev.set()
            try:
                from noah.remote_live import push
                push({"type": "heavy.done", "job_id": job_id, "kind": job["kind"], "status": job["status"]})
            except Exception:
                pass

    try:
        threading.Thread(target=_worker, daemon=True, name=f"noah-heavy-{job_id}").start()
    except RuntimeError:
        with _HEAVY_LOCK:
            job["status"] = "error"
            job["error"] = "Не удалось запустить обработчик задачи."
            job["finished_ts"] = round(time.time(), 2)
            if key is not None:
                job["_retry_until"] = time.monotonic() + _HEAVY_RETRY_SECONDS
        ev.set()
    if sync_wait_s > 0:
        ev.wait(timeout=float(sync_wait_s))
    with _HEAVY_LOCK:
        return _public_job(job)


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in job.items() if not k.startswith("_")}
    arts = []
    for idx, a in enumerate(out.get("artifacts") or []):
        arts.append({
            "index": idx,
            "name": a["name"],
            "size": a["size"],
            "url": f"/api/heavy/{out['job_id']}/artifact/{idx}",
        })
    out["artifacts"] = arts
    return out


def get_heavy_job(job_id: str) -> dict[str, Any] | None:
    with _HEAVY_LOCK:
        job = _HEAVY_JOBS.get(str(job_id))
        if job is None:
            return None
        return _public_job(job)


def list_heavy_jobs(limit: int = 20) -> list[dict[str, Any]]:
    with _HEAVY_LOCK:
        items = sorted(_HEAVY_JOBS.values(), key=lambda j: j["created_ts"], reverse=True)
        return [_public_job(j) for j in items[:limit]]


def get_heavy_artifact_path(job_id: str, index: int) -> Path | None:
    with _HEAVY_LOCK:
        job = _HEAVY_JOBS.get(str(job_id))
        if job is None:
            return None
        arts = job.get("artifacts") or []
        if index < 0 or index >= len(arts):
            return None
        p = Path(str(arts[index].get("path") or ""))
        return p if p.is_file() else None


def collect_full_sync(
    *,
    pending_confirms: list[dict[str, Any]] | None = None,
    relay_status: dict[str, Any] | None = None,
    session_id: str = "",
) -> dict[str, Any]:
    """Собрать единый снимок состояния ПК для полной синхронизации с телефоном."""
    from noah.remote_live import collect_pc_monitor
    from noah.remote_share import list_shared_files

    sessions = list_chat_sessions(limit=25)
    cur_sid = session_id or (sessions[0]["session"] if sessions else "")
    history = get_session_messages(cur_sid, limit=120) if cur_sid else []
    pers = personal_snapshot()
    rems = reminders_snapshot()
    return {
        "ok": True,
        "ts": round(time.time(), 2),
        "profile": profiles_snapshot(),
        "monitor": collect_pc_monitor(),
        "relay": relay_status if relay_status is not None else {},
        "active_session": cur_sid,
        "sessions": sessions,
        "history": history,
        "memory": memory_snapshot(limit=20),
        "reminders": rems.get("items") or [],
        "notifications": rems.get("notifications") or [],
        "contacts": pers.get("contacts") or [],
        "projects": pers.get("projects") or [],
        "habits": pers.get("habits") or [],
        "pending_confirms": list(pending_confirms or []),
        "share_files": list_shared_files(),
        "heavy_jobs": list_heavy_jobs(limit=12),
        "backups": backups_list()[:10],
    }
