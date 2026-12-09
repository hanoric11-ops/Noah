"""Ядро данных и живой телеметрии Командного центра (Блок 1, clean-room).

Отделено от Qt и легко тестируется на любой ОС:
  • HomeWidgetsStore — локальные задачи (счётчик "выполнено из всего") и
    быстрые заметки/покупки с атомарным сохранением по профилям;
  • collect_system_metrics / format_system_mood — честная телеметрия ПК
    (CPU, RAM, GPU, VRAM, диск, аптайм) с коротким кэшем для nvidia-smi;
  • scan_cleanup_summary — безопасный подсчёт освобождаемого временного места;
  • get_home_weather — кэшированный запрос прогноза для карточки погоды.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from noah import config as cfgmod
from noah import hwprobe
from noah.paths import app_data_dir

_MAX_TASKS = 120
_MAX_NOTES = 120
_MAX_PARKED = 40
_MAX_TITLE_LEN = 240

_GPU_CACHE_LOCK = threading.Lock()
_GPU_CACHE: dict[str, object] = {"ts": 0.0, "name_ts": 0.0, "gpu_name": None, "load": None}

_CLEANUP_CACHE_LOCK = threading.Lock()
_CLEANUP_CACHE: dict[str, object] = {"ts": 0.0, "data": None}

_WEATHER_CACHE_LOCK = threading.Lock()
_WEATHER_CACHE: dict[str, dict] = {}


def _clean_text_field(raw: object, max_len: int = _MAX_TITLE_LEN) -> str:
    txt = str(raw or "").replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    return " ".join(txt.split())[:max_len]


def _sanitize_profile(profile: str | None) -> str:
    txt = str(profile or "").strip()
    if not txt:
        return "default"
    ascii_part = re.sub(r"[^a-zA-Z0-9_-]+", "_", txt).strip("_")
    if txt.isascii() and ascii_part:
        return ascii_part[:48]
    import hashlib
    h = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:8]
    prefix = (ascii_part[:20] + "_") if ascii_part else "p_"
    return f"{prefix}{h}"[:48]


def _fmt_bytes(n: int) -> str:
    val = float(max(0, int(n)))
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if val < 1024.0 or unit == "ТБ":
            return f"{val:.1f} {unit}" if unit in ("ГБ", "ТБ") else f"{val:.0f} {unit}"
        val /= 1024.0
    return f"{val:.1f} ТБ"


class HomeWidgetsStore:
    """Персистентное хранилище задач и заметок Командного центра."""

    def __init__(self, data_dir: Path | str | None = None, profile: str = "default") -> None:
        self._dir = Path(data_dir) if data_dir is not None else app_data_dir()
        self._profile = _sanitize_profile(profile)
        fname = "home_widgets.json" if self._profile == "default" else f"home_widgets_{self._profile}.json"
        self._path = self._dir / fname
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def _load_unlocked(self) -> dict:
        if not self._path.is_file():
            return {"version": 1, "tasks": [], "notes": [], "parked": []}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return {"version": 1, "tasks": [], "notes": [], "parked": []}
        if not isinstance(raw, dict):
            return {"version": 1, "tasks": [], "notes": [], "parked": []}
        tasks = [t for t in (raw.get("tasks") or []) if isinstance(t, dict) and t.get("title")]
        notes = [n for n in (raw.get("notes") or []) if isinstance(n, dict) and n.get("text")]
        parked = [p for p in (raw.get("parked") or []) if isinstance(p, dict) and p.get("title")]
        return {"version": 1, "tasks": tasks[:_MAX_TASKS], "notes": notes[:_MAX_NOTES], "parked": parked[:_MAX_PARKED]}

    def _save_unlocked(self, data: dict) -> None:
        from noah.atomic_io import atomic_write_json

        self._dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self._path, data, indent=2)

    @staticmethod
    def _build_snapshot(data: dict) -> dict:
        tasks = list(data.get("tasks") or [])
        notes = list(data.get("notes") or [])
        parked = list(data.get("parked") or [])
        total = len(tasks)
        done = sum(1 for t in tasks if bool(t.get("done")))
        if total == 0:
            summary = "0 из 0"
        else:
            summary = f"{done} из {total}"
        return {
            "tasks": tasks,
            "notes": notes,
            "parked": parked,
            "tasks_done": done,
            "tasks_total": total,
            "tasks_summary": summary,
            "notes_total": len(notes),
            "parked_total": len(parked),
        }

    def snapshot(self) -> dict:
        with self._lock:
            return self._build_snapshot(self._load_unlocked())

    def add_task(self, title: str) -> dict:
        clean = _clean_text_field(title)
        if not clean:
            return {"ok": False, "error": "Введите текст задачи.", **self.snapshot()}
        with self._lock:
            data = self._load_unlocked()
            tasks = data["tasks"]
            if len(tasks) >= _MAX_TASKS:
                return {"ok": False, "error": f"Достигнут лимит задач ({_MAX_TASKS}).", **self._build_snapshot(data)}
            item = {
                "id": uuid.uuid4().hex[:10],
                "title": clean,
                "done": False,
                "created_ts": int(time.time()),
            }
            tasks.insert(0, item)
            self._save_unlocked(data)
            return {"ok": True, "item": item, **self._build_snapshot(data)}

    def toggle_task(self, task_id: str) -> dict:
        tid = str(task_id or "").strip()
        with self._lock:
            data = self._load_unlocked()
            found = None
            for item in data["tasks"]:
                if str(item.get("id")) == tid:
                    item["done"] = not bool(item.get("done"))
                    item["updated_ts"] = int(time.time())
                    found = item
                    break
            if found is None:
                return {"ok": False, "error": "Задача не найдена.", **self._build_snapshot(data)}
            self._save_unlocked(data)
            return {"ok": True, "item": found, **self._build_snapshot(data)}

    def delete_task(self, task_id: str) -> dict:
        tid = str(task_id or "").strip()
        with self._lock:
            data = self._load_unlocked()
            before = len(data["tasks"])
            data["tasks"] = [t for t in data["tasks"] if str(t.get("id")) != tid]
            if len(data["tasks"]) == before:
                return {"ok": False, "error": "Задача не найдена.", **self._build_snapshot(data)}
            self._save_unlocked(data)
            return {"ok": True, **self._build_snapshot(data)}

    def clear_done_tasks(self) -> dict:
        with self._lock:
            data = self._load_unlocked()
            before = len(data["tasks"])
            data["tasks"] = [t for t in data["tasks"] if not bool(t.get("done"))]
            removed = before - len(data["tasks"])
            if removed > 0:
                self._save_unlocked(data)
            return {"ok": True, "removed": removed, **self._build_snapshot(data)}

    def add_note(self, text: str, category: str = "note") -> dict:
        clean = _clean_text_field(text)
        if not clean:
            return {"ok": False, "error": "Введите текст заметки.", **self.snapshot()}
        cat = "shopping" if str(category or "").strip().lower() in ("shopping", "покупки", "shop") else "note"
        with self._lock:
            data = self._load_unlocked()
            notes = data["notes"]
            if len(notes) >= _MAX_NOTES:
                return {"ok": False, "error": f"Достигнут лимит заметок ({_MAX_NOTES}).", **self._build_snapshot(data)}
            item = {
                "id": uuid.uuid4().hex[:10],
                "text": clean,
                "category": cat,
                "done": False,
                "created_ts": int(time.time()),
            }
            notes.insert(0, item)
            self._save_unlocked(data)
            return {"ok": True, "item": item, **self._build_snapshot(data)}

    def toggle_note(self, note_id: str) -> dict:
        nid = str(note_id or "").strip()
        with self._lock:
            data = self._load_unlocked()
            found = None
            for item in data["notes"]:
                if str(item.get("id")) == nid:
                    item["done"] = not bool(item.get("done"))
                    found = item
                    break
            if found is None:
                return {"ok": False, "error": "Заметка не найдена.", **self._build_snapshot(data)}
            self._save_unlocked(data)
            return {"ok": True, "item": found, **self._build_snapshot(data)}

    def delete_note(self, note_id: str) -> dict:
        nid = str(note_id or "").strip()
        with self._lock:
            data = self._load_unlocked()
            before = len(data["notes"])
            data["notes"] = [n for n in data["notes"] if str(n.get("id")) != nid]
            if len(data["notes"]) == before:
                return {"ok": False, "error": "Заметка не найдена.", **self._build_snapshot(data)}
            self._save_unlocked(data)
            return {"ok": True, **self._build_snapshot(data)}

    # ── Park & Resume Checkpoints (Блок 9) ───────────────────────────────
    def park_task(
        self,
        title: str,
        *,
        context: str = "",
        active_window: str = "",
        open_apps: list[str] | None = None,
        note: str = "",
    ) -> dict:
        clean = _clean_text_field(title)
        if not clean:
            return {"ok": False, "error": "Укажите название задачи для откладывания.", **self.snapshot()}
        with self._lock:
            data = self._load_unlocked()
            parked = data.setdefault("parked", [])
            item = {
                "id": uuid.uuid4().hex[:10],
                "title": clean,
                "context": str(context or "").strip()[:500],
                "active_window": str(active_window or "").strip()[:160],
                "open_apps": [str(a).strip()[:64] for a in (open_apps or []) if str(a).strip()][:12],
                "note": str(note or "").strip()[:300],
                "parked_ts": int(time.time()),
                "resumed_ts": 0,
                "status": "parked",
            }
            parked.insert(0, item)
            data["parked"] = parked[:_MAX_PARKED]
            self._save_unlocked(data)
            return {"ok": True, "item": item, **self._build_snapshot(data)}

    def resume_task(self, checkpoint_id: str = "") -> dict:
        cid = str(checkpoint_id or "").strip()
        with self._lock:
            data = self._load_unlocked()
            parked = data.get("parked") or []
            target = None
            if cid:
                for it in parked:
                    if str(it.get("id")) == cid:
                        target = it
                        break
            else:
                for it in parked:
                    if it.get("status", "parked") == "parked":
                        target = it
                        break
                if target is None and parked:
                    target = parked[0]
            if target is None:
                return {"ok": False, "error": "Отложенных задач пока нет.", **self._build_snapshot(data)}
            target["status"] = "resumed"
            target["resumed_ts"] = int(time.time())
            self._save_unlocked(data)
            parts = [f"Возврат к задаче: «{target.get('title')}»"]
            if target.get("active_window"):
                parts.append(f"окно: {target['active_window']}")
            if target.get("context"):
                parts.append(f"контекст: {target['context']}")
            if target.get("note"):
                parts.append(f"заметка: {target['note']}")
            if target.get("open_apps"):
                parts.append("приложения: " + ", ".join(target["open_apps"][:5]))
            return {
                "ok": True,
                "item": dict(target),
                "summary": " | ".join(parts),
                **self._build_snapshot(data),
            }

    def delete_parked(self, checkpoint_id: str) -> dict:
        cid = str(checkpoint_id or "").strip()
        with self._lock:
            data = self._load_unlocked()
            parked = data.get("parked") or []
            before = len(parked)
            data["parked"] = [p for p in parked if str(p.get("id")) != cid]
            if len(data["parked"]) == before:
                return {"ok": False, "error": "Отложенный чекпоинт не найден.", **self._build_snapshot(data)}
            self._save_unlocked(data)
            return {"ok": True, **self._build_snapshot(data)}

    def list_parked(self) -> list[dict]:
        with self._lock:
            return list(self._load_unlocked().get("parked") or [])

    @staticmethod
    def profile_path(data_dir: Path | str | None, profile: str) -> Path:
        root = Path(data_dir) if data_dir is not None else app_data_dir()
        prof = _sanitize_profile(profile)
        fname = "home_widgets.json" if prof == "default" else f"home_widgets_{prof}.json"
        return root / fname

    @classmethod
    def rename_profile(cls, data_dir: Path | str | None, old: str, new: str) -> bool:
        src = cls.profile_path(data_dir, old)
        dst = cls.profile_path(data_dir, new)
        if src == dst or not src.is_file():
            return False
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.is_file():
                dst.unlink()
            src.replace(dst)
            return True
        except Exception:
            return False

    @classmethod
    def delete_profile(cls, data_dir: Path | str | None, name: str) -> bool:
        p = cls.profile_path(data_dir, name)
        if not p.is_file():
            return False
        try:
            p.unlink()
            return True
        except Exception:
            return False


def _safe_metric_float(val: object, default: float | None = 0.0) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def format_system_mood(metrics: dict) -> str:
    """Сформировать честную статус-строку Ноя по реальной нагрузке ПК."""
    if not isinstance(metrics, dict):
        return "Система работает ровно — ресурсов с запасом."
    disk_free = _safe_metric_float(metrics.get("disk_free_gb"), default=None)
    disk_pct = float(_safe_metric_float(metrics.get("disk_used_pct"), 0.0) or 0.0)
    cpu_pct = float(_safe_metric_float(metrics.get("cpu_pct"), 0.0) or 0.0)
    ram_pct = float(_safe_metric_float(metrics.get("ram_pct"), 0.0) or 0.0)
    vram_pct = float(_safe_metric_float(metrics.get("gpu_vram_pct"), 0.0) or 0.0)

    if disk_free is not None and (disk_free < 12.0 or disk_pct >= 93.0):
        return f"Маловато места на диске ({disk_free:.1f} ГБ свободно) — можно проверить очистку."
    if vram_pct >= 88.0:
        return f"Видеопамять почти заполнена ({vram_pct:.0f}%) — тяжёлые локальные модели лучше не наслаивать."
    if ram_pct >= 88.0 or cpu_pct >= 86.0:
        return f"Высокая нагрузка (ЦП {cpu_pct:.0f}%, ОЗУ {ram_pct:.0f}%) — работаю максимально экономно."
    if cpu_pct >= 60.0 or ram_pct >= 72.0:
        return "Заметная нагрузка на систему — держу процессы под контролем."
    return "Система работает ровно — ресурсов с запасом."


def _read_gpu_cached(gpu_ttl_sec: float = 25.0) -> tuple[str | None, dict | None]:
    now = time.monotonic()
    with _GPU_CACHE_LOCK:
        cached_name = _GPU_CACHE.get("gpu_name")
        name_ts = float(_GPU_CACHE.get("name_ts") or 0.0)
        cached_load = _GPU_CACHE.get("load")
        load_ts = float(_GPU_CACHE.get("ts") or 0.0)
    if (now - name_ts) > 300.0:
        try:
            prof = hwprobe.probe() or {}
            cached_name = prof.get("gpu_name")
        except Exception:
            cached_name = None
        with _GPU_CACHE_LOCK:
            _GPU_CACHE["gpu_name"] = cached_name
            _GPU_CACHE["name_ts"] = time.monotonic()
    if (now - load_ts) > gpu_ttl_sec:
        try:
            cached_load = hwprobe.nvidia_load()
        except Exception:
            cached_load = None
        with _GPU_CACHE_LOCK:
            _GPU_CACHE["load"] = cached_load
            _GPU_CACHE["ts"] = time.monotonic()
    return (str(cached_name) if cached_name else None, dict(cached_load) if isinstance(cached_load, dict) else None)


def collect_system_metrics(include_gpu: bool = True, include_disk: bool = True) -> dict:
    """Собрать реальную телеметрию ПК: CPU, RAM, аптайм, диск, GPU/VRAM, настроение."""
    cpu_pct = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0
    ram_pct = 0.0
    uptime_hours = 0.0

    try:
        import psutil  # noqa: PLC0415
        cpu_pct = round(float(psutil.cpu_percent(interval=None)), 1)
        vm = psutil.virtual_memory()
        ram_used_gb = round(float(vm.used) / (1024 ** 3), 1)
        ram_total_gb = round(float(vm.total) / (1024 ** 3), 1)
        ram_pct = round(float(vm.percent), 1)
        uptime_hours = round(max(0.0, (time.time() - float(psutil.boot_time())) / 3600.0), 1)
    except Exception:
        pass

    disk_free_gb = None
    disk_total_gb = None
    disk_used_pct = None
    if include_disk:
        try:
            root = str(app_data_dir())
            if not os.path.exists(root):
                root = os.path.abspath(os.sep)
            du = shutil.disk_usage(root)
            disk_free_gb = round(float(du.free) / (1024 ** 3), 1)
            disk_total_gb = round(float(du.total) / (1024 ** 3), 1)
            if du.total > 0:
                disk_used_pct = round(100.0 * float(du.used) / float(du.total), 1)
        except Exception:
            pass

    gpu_name = None
    gpu_util_pct = None
    gpu_vram_used_gb = None
    gpu_vram_total_gb = None
    gpu_vram_pct = None
    if include_gpu:
        gpu_name, load = _read_gpu_cached()
        if load:
            try:
                raw_util = load.get("util_pct")
                if raw_util is not None:
                    u_f = float(raw_util)
                    if math.isfinite(u_f):
                        gpu_util_pct = round(max(0.0, min(100.0, u_f)), 1)
                used_mb = float(load.get("vram_used_mb") or 0.0)
                total_mb = float(load.get("vram_total_mb") or 0.0)
                if math.isfinite(used_mb) and math.isfinite(total_mb):
                    gpu_vram_used_gb = round(max(0.0, used_mb) / 1024.0, 1)
                    gpu_vram_total_gb = round(max(0.0, total_mb) / 1024.0, 1)
                    if total_mb > 0:
                        gpu_vram_pct = round(100.0 * max(0.0, used_mb) / total_mb, 1)
            except Exception:
                pass

    metrics = {
        "cpu_pct": cpu_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "ram_pct": ram_pct,
        "uptime_hours": uptime_hours,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "disk_used_pct": disk_used_pct,
        "gpu_name": gpu_name,
        "gpu_util_pct": gpu_util_pct,
        "gpu_vram_used_gb": gpu_vram_used_gb,
        "gpu_vram_total_gb": gpu_vram_total_gb,
        "gpu_vram_pct": gpu_vram_pct,
    }
    metrics["mood_line"] = format_system_mood(metrics)
    return metrics


def scan_cleanup_summary(max_age_days: int = 7, ttl_sec: float = 45.0, force: bool = False) -> dict:
    """Безопасный подсчёт временных файлов и crash-дампов без удаления."""
    now = time.monotonic()
    if not force and ttl_sec > 0:
        with _CLEANUP_CACHE_LOCK:
            cached = _CLEANUP_CACHE.get("data")
            ts = float(_CLEANUP_CACHE.get("ts") or 0.0)
            if (
                isinstance(cached, dict)
                and cached.get("max_age_days") == max_age_days
                and (now - ts) < ttl_sec
            ):
                return dict(cached)

    try:
        from noah.actions import cleanup as clmod  # noqa: PLC0415
        temp_dirs = clmod._temp_dirs()
        crash_dir = clmod._crash_dir()
        dir_size_fn = clmod._dir_size
    except Exception:
        temp_dirs = []
        crash_dir = ""
        dir_size_fn = None

    total_files = 0
    total_bytes = 0
    if callable(dir_size_fn):
        for td in temp_dirs:
            cnt, sz = dir_size_fn(td)
            total_files += int(cnt)
            total_bytes += int(sz)
        c_cnt, c_sz = dir_size_fn(crash_dir) if crash_dir else (0, 0)
        total_files += int(c_cnt)
        total_bytes += int(c_sz)
    else:
        c_sz = 0

    human = _fmt_bytes(total_bytes)
    if total_bytes <= 0:
        summary = "Временные каталоги чистые — удалять сейчас нечего."
    else:
        summary = f"Во временных папках: ~{human} ({total_files} файлов, старше {max_age_days} дн. можно очистить безопасно)."

    out = {
        "ok": True,
        "max_age_days": int(max_age_days),
        "reclaimable_bytes": int(total_bytes),
        "reclaimable_human": human,
        "temp_files": int(total_files),
        "crash_bytes": int(c_sz),
        "summary": summary,
        "scanned_ts": int(time.time()),
    }
    with _CLEANUP_CACHE_LOCK:
        _CLEANUP_CACHE["ts"] = time.monotonic()
        _CLEANUP_CACHE["data"] = dict(out)
    return out


def _resolve_profile_city(explicit_city: str = "", config: dict | None = None) -> str:
    c = str(explicit_city or "").strip()
    if c:
        return c
    cfg = config if isinstance(config, dict) else cfgmod.load()
    prof = cfg.get("profiles", {}) or {}
    active = str(prof.get("active") or "default")
    pdata = (prof.get("data") or {}).get(active, {}) or {}
    return str(pdata.get("user_city") or cfg.get("user_city") or "").strip()


def _summarize_weather_text(raw: str, city: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return f"Погода для {city}: нет данных."
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) == 1:
        return lines[0][:220]
    return " · ".join(lines[:2])[:240]


def get_home_weather(
    city: str = "",
    force: bool = False,
    auto_fetch: bool = False,
    cache_ttl_sec: float = 1800.0,
    config: dict | None = None,
) -> dict:
    """Кэшированная погода для виджета Главной без лишних сетевых запросов."""
    resolved = _resolve_profile_city(city, config=config)
    if not resolved:
        return {
            "ok": False,
            "configured": False,
            "city": "",
            "summary": "Город не указан — введите город или задайте его в профиле.",
            "raw": "",
        }

    key = resolved.lower()
    now = time.monotonic()
    with _WEATHER_CACHE_LOCK:
        entry = _WEATHER_CACHE.get(key)
        if entry and not force:
            ttl = cache_ttl_sec if entry.get("ok") else 180.0
            if (now - float(entry.get("ts") or 0.0)) < ttl:
                return dict(entry["data"])

    if not force and not auto_fetch:
        return {
            "ok": False,
            "configured": True,
            "pending": True,
            "city": resolved,
            "summary": f"{resolved}: нажмите ↻ чтобы загрузить погоду",
            "raw": "",
        }

    try:
        from noah.actions.web import get_weather  # noqa: PLC0415
        raw = str(get_weather(resolved) or "").strip()
    except Exception as exc:
        raw = f"Ошибка: {exc}"

    low_raw = raw.lower()
    err_prefixes = (
        "ошибка", "не удалось", "не найден", "укажите город",
        "error", "failed", "timeout", "unavailable",
    )
    ok = bool(raw) and not low_raw.startswith(err_prefixes)
    summary = raw if not ok else _summarize_weather_text(raw, resolved)
    out = {
        "ok": ok,
        "configured": True,
        "pending": False,
        "city": resolved,
        "summary": summary,
        "raw": raw,
        "updated_ts": int(time.time()),
    }
    with _WEATHER_CACHE_LOCK:
        _WEATHER_CACHE[key] = {"ts": time.monotonic(), "ok": ok, "data": dict(out)}
    return out


def clear_weather_cache() -> None:
    with _WEATHER_CACHE_LOCK:
        _WEATHER_CACHE.clear()


def build_home_snapshot(
    *,
    store: HomeWidgetsStore | None = None,
    profile: str = "default",
    city: str = "",
    weather_force: bool = False,
    weather_auto: bool = False,
    cleanup_force: bool = False,
    include_system: bool = True,
    config: dict | None = None,
) -> dict:
    """Собрать единый снимок для панели Командного центра и Островка."""
    st = store or HomeWidgetsStore(profile=profile)
    snap = st.snapshot()
    try:
        from noah.media_control import get_media_status  # noqa: PLC0415
        media = get_media_status(cache_ttl=3.0)
    except Exception as exc:
        media = {"ok": False, "playing": False, "status_text": f"Медиа недоступно: {exc}"}

    weather = get_home_weather(
        city=city,
        force=weather_force,
        auto_fetch=weather_auto,
        config=config,
    )
    system = collect_system_metrics() if include_system else {}
    cleanup = scan_cleanup_summary(force=True) if cleanup_force else scan_cleanup_summary(force=False)

    return {
        "ok": True,
        "profile": _sanitize_profile(getattr(st, "_profile", profile)),
        **snap,
        "media": media,
        "weather": weather,
        "system": system,
        "cleanup": cleanup,
    }
