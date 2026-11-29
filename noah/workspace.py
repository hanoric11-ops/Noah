"""Workspace Contract Ноя (адаптация Sutando workspace-contract, v0.33.2).

Файловая система как протокол обмена между осолированными процессами/
интеграциями. Inspired by Sutando's workspace contract:
    workspace/
        tasks/      — входящий queue (bridge пишет, ядро читает)
        results/    — исходящий queue (ядро пишет, bridge доставляет)
        state/      — кросс-процессный JSON (один писатель на файл)
        relay/      — заметки для смены сессии (continuity)
        build_log.md — done/in-flight/next snapshot (саморазвитие)

Пункты внедрения:
- §2 Workspace queue-протокол (tasks/results + архивация).
- §7 Outbox-доставка (CONFIRMED / NOT_DELIVERED / OUTCOME_UNKNOWN).

Workspace — пользовательские данные, НЕ код. Все пути внутри data/ (gitignored).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

# ---- папки workspace -----------------------------------------------------
TASKS_DIR = "tasks"
RESULTS_DIR = "results"
STATE_DIR = "state"
RELAY_DIR = "relay"
BUILD_LOG = "build_log.md"

# ---- протокол задач (task envelope) -------------------------------------
# {"id", "ts", "channel", "tier", "kind", "payload", "status"}
# status: pending | claimed | done | failed


def ws_root(data_dir: str | Path | None = None) -> Path:
    """Корень workspace. По умолчанию — <DATA_DIR>/workspace."""
    from noah import DATA_DIR
    base = Path(data_dir) if data_dir else Path(DATA_DIR)
    return base / "workspace"


def _ensure_dirs(root: Path) -> None:
    for d in (TASKS_DIR, RESULTS_DIR, STATE_DIR, RELAY_DIR):
        (root / d).mkdir(parents=True, exist_ok=True)


# ===================================================================== TASK
def write_task(root: Path | None = None, *, channel: str = "local",
               tier: str = "owner", kind: str = "task",
               payload: str = "", task_id: str | None = None) -> dict:
    """Записать задачу во входящий queue (bridge → ядро).

    Возвращает envelope. Протокол: tasks/task-{id}.txt (JSON-строка).
    """
    root = Path(root) if root else ws_root()
    _ensure_dirs(root)
    tid = task_id or f"task-{uuid.uuid4().hex[:12]}"
    env = {
        "id": tid,
        "ts": time.time(),
        "channel": str(channel or "local"),
        "tier": str(tier or "owner"),
        "kind": str(kind or "task"),
        "payload": str(payload or ""),
        "status": "pending",
    }
    (root / TASKS_DIR / f"{tid}.txt").write_text(
        json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return env


def claim_task(root: Path | None = None) -> dict | None:
    """Забрать одну pending-задачу (ядро → queue). Помечаем claimed."""
    root = Path(root) if root else ws_root()
    tasks_dir = root / TASKS_DIR
    if not tasks_dir.is_dir():
        return None
    candidates = sorted(tasks_dir.glob("task-*.txt"),
                        key=lambda p: p.stat().st_mtime)
    for p in candidates:
        try:
            env = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if env.get("status") != "pending":
            continue
        env["status"] = "claimed"
        env["claimed_ts"] = time.time()
        p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
        return env
    return None


def complete_task(env: dict, root: Path | None = None, *,
                  result: str = "") -> dict:
    """Завершить задачу: status=done, исходящий queue (results/)."""
    root = Path(root) if root else ws_root()
    _ensure_dirs(root)
    env = dict(env)
    env["status"] = "done"
    env["done_ts"] = time.time()
    tid = env.get("id", "task")
    (root / TASKS_DIR / f"{tid}.txt").write_text(
        json.dumps(env, ensure_ascii=False), encoding="utf-8")
    # Исходящий ответ — в results/ (bridge доставит)
    return write_result(root, task_id=tid, channel=env.get("channel", "local"),
                        tier=env.get("tier", "owner"), body=result)


# ===================================================================== RESULT
def write_result(root: Path | None = None, *, task_id: str,
                 channel: str = "local", tier: str = "owner",
                 body: str = "") -> dict:
    """Записать результат в исходящий queue (ядро → bridge)."""
    root = Path(root) if root else ws_root()
    _ensure_dirs(root)
    rid = f"res-{task_id}"
    env = {
        "id": rid,
        "task_id": task_id,
        "ts": time.time(),
        "channel": str(channel or "local"),
        "tier": str(tier or "owner"),
        "body": str(body or ""),
        "delivery": "pending",  # см. outbox ниже
    }
    (root / RESULTS_DIR / f"{rid}.txt").write_text(
        json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return env


def list_results(root: Path | None = None, limit: int = 50) -> list[dict]:
    """Список неразобранных результатов (bridge polls)."""
    root = Path(root) if root else ws_root()
    rd = root / RESULTS_DIR
    if not rd.is_dir():
        return []
    out = []
    for p in sorted(rd.glob("res-*.txt"), key=lambda x: x.stat().st_mtime,
                    reverse=True)[:max(1, int(limit))]:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


# ===================================================================== STATE
def write_state(name: str, data: dict, root: Path | None = None) -> Path:
    """Кросс-процессный status-JSON (один писатель на файл)."""
    root = Path(root) if root else ws_root()
    _ensure_dirs(root)
    p = root / STATE_DIR / f"{name}.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return p


def read_state(name: str, root: Path | None = None) -> dict | None:
    p = (Path(root) if root else ws_root()) / STATE_DIR / f"{name}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


# ===================================================================== RELAY
def write_relay(note: str, root: Path | None = None) -> Path:
    """Continuity-заметка для следующей сессии (session handoff)."""
    root = Path(root) if root else ws_root()
    _ensure_dirs(root)
    p = root / RELAY_DIR / f"relay-{int(time.time())}.md"
    p.write_text(note, encoding="utf-8")
    return p


# ===================================================================== ARCHIVE
def archive_old(root: Path | None = None, days: int = 30) -> int:
    """Архивировать старые задачи/логи в archive/<yyyy-mm>/ (rotation)."""
    root = Path(root) if root else ws_root()
    _ensure_dirs(root)
    cutoff = time.time() - max(1, int(days)) * 86400
    moved = 0
    now_ym = time.strftime("%Y-%m")
    for sub in (TASKS_DIR,):
        d = root / sub
        if not d.is_dir():
            continue
        for p in d.glob("*.txt"):
            try:
                if p.stat().st_mtime < cutoff:
                    ad = root / sub / "archive" / now_ym
                    ad.mkdir(parents=True, exist_ok=True)
                    p.rename(ad / p.name)
                    moved += 1
            except OSError:
                continue
    return moved


# ===================================================================== OUTBOX
# §7: протокол доставки — CONFIRMED / NOT_DELIVERED / OUTCOME_UNKNOWN
CONFIRMED = "CONFIRMED"
NOT_DELIVERED = "NOT_DELIVERED"
OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"


def claim_outbox(root: Path | None = None) -> dict | None:
    """Забрать один результат для доставки (bridge). Помечаем claimed."""
    root = Path(root) if root else ws_root()
    rd = root / RESULTS_DIR
    if not rd.is_dir():
        return None
    for p in sorted(rd.glob("res-*.txt"), key=lambda x: x.stat().st_mtime):
        try:
            env = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if env.get("delivery") == "pending":
            env["delivery"] = "claimed"
            env["claimed_ts"] = time.time()
            p.write_text(json.dumps(env, ensure_ascii=False),
                         encoding="utf-8")
            return env
    return None


def mark_delivered(env: dict, root: Path | None = None,
                   outcome: str = CONFIRMED) -> dict:
    """Фиксировать результат доставки.

    outcome: CONFIRMED (доставлено) / NOT_DELIVERED (провал) /
    OUTCOME_UNKNOWN (неизвестно — нужно повторить).
    """
    root = Path(root) if root else ws_root()
    if outcome not in (CONFIRMED, NOT_DELIVERED, OUTCOME_UNKNOWN):
        outcome = NOT_DELIVERED
    env = dict(env)
    env["delivery"] = outcome
    env["delivered_ts"] = time.time()
    rid = env.get("id", "res")
    p = root / RESULTS_DIR / f"{rid}.txt"
    if p.exists():
        p.write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")
    return env


def pending_outbox(root: Path | None = None, limit: int = 50) -> list[dict]:
    """Неразобранные + неподтверждённые результаты (для ретраев)."""
    root = Path(root) if root else ws_root()
    rd = root / RESULTS_DIR
    if not rd.is_dir():
        return []
    out = []
    for p in sorted(rd.glob("res-*.txt"), key=lambda x: x.stat().st_mtime):
        try:
            env = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if env.get("delivery") in ("pending", "claimed", OUTCOME_UNKNOWN):
            out.append(env)
    return out[:max(1, int(limit))]
