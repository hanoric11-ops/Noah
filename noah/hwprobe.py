"""Проба железа Ной (v0.9.28) — принцип хозяина об аппаратной автоадаптации.

Хозяин (закон проекта, с v0.9.28): «сильно не привязывайся к моему железу —
данный ИИ я планирую предоставить друзьям, соответственно все текущие и
будущие аспекты должны подстраиваться под систему и считывать её данные,
чтобы не происходило сбоев; это же решает проблему, если я решу сменить
железо».

Что это значит на практике:
  • Ной НИКОГДА не считает, что у него есть видеокарта/нет видеокарты,
    «как у хозяина» — он КАЖДЫЙ РАЗ ЧИТАЕТ систему: CPU, ядра, ОЗУ,
    свободное место, GPU и видеопамять (через nvidia-smi, тихо и без
    исключений: нет утилиты/нет NVIDIA — значит GPU-режима нет);
  • на основе пробы выбираются режимы: рецепты установки студии
    (GPU-колёса torch cu118 / CPU-колёса), а в будущем — выбор голосовых
    движков и квантизации моделей;
  • проба кешируется на сутки (nvidia-smi не дёргаем каждую минуту) и
    пишется в data/hwprobe.json — видно и человеку, и панели;
  • ничего не «догадывается молча»: итог пробы — одна честная строка
    в чёрный ящик (журнал), как это видел хозяин в v0.9.27.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("noah.hwprobe")

CACHE_NAME = "hwprobe.json"
CACHE_TTL_S = 24 * 60 * 60          # сутки; смена железа подхватится сама
GPU_MIN_VRAM_GB = 6.0               # ниже — XTTS на GPU тесно, честный CPU

_lock = threading.Lock()
_mem_cache: dict | None = None
_mem_cache_at = 0.0


# ------------------------------------------------------------- детекторы

def _nvidia_gpu() -> tuple[str | None, float]:
    """GPU через nvidia-smi: (имя, VRAM ГБ) или (None, 0.0). Не бросает."""
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            [exe, "--query-gpu=name,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=8, creationflags=flags)
    except Exception:
        return None, 0.0
    if getattr(r, "returncode", 1) != 0:
        return None, 0.0
    lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    if not lines or "," not in lines[0]:
        return None, 0.0
    name, _, mb = lines[0].rpartition(",")
    name = name.strip().strip('"')
    try:
        vram_gb = round(float(mb.strip()) / 1024.0, 1)
    except Exception:
        return None, 0.0
    if not name or vram_gb <= 0.0:
        return None, 0.0
    return name, vram_gb


def nvidia_load() -> dict | None:
    """Текущая нагрузка видеокарты: {util_pct, vram_used_mb, vram_total_mb}.

    v0.36.4 «Нагрузка — не только ЦП»: хозяин сказал, что Ной может
    использовать и видеокарту, поэтому и мерить надо ВСЁ, чем он занят.
    Читаем nvidia-smi (быстро, тихо, без исключений); нет NVIDIA/утилиты —
    None, и тогда нагрузка честно считается по ЦП и ОЗУ.
    """
    exe = shutil.which("nvidia-smi") or r"C:\Windows\System32\nvidia-smi.exe"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(
            [exe, "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, creationflags=flags)
    except Exception:
        return None
    if getattr(r, "returncode", 1) != 0:
        return None
    lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    if not lines:
        return None
    try:
        util, used, total = [x.strip().strip('"') for x in lines[0].split(",")]
        return {"util_pct": float(util),
                "vram_used_mb": float(used),
                "vram_total_mb": float(total)}
    except Exception:
        return None


def _ram_gb() -> float:
    try:
        import psutil  # noqa: PLC0415
        return round(psutil.virtual_memory().total / (1 << 30), 1)
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import ctypes  # noqa: PLC0415

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                if stat.ullTotalPhys > 0:
                    return round(stat.ullTotalPhys / (1 << 30), 1)
        except Exception:
            pass
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for ln in f:
                if ln.startswith("MemTotal:"):
                    return round(int(ln.split()[1]) / (1 << 20), 1)
    except Exception:
        pass
    return 0.0


def _cpu_str() -> str:
    parts = []
    try:
        parts.append(str(os.cpu_count() or 0) + " ядер")
    except Exception:
        pass
    p = (platform.processor() or platform.machine() or "").strip()
    if p:
        parts.append(p[:60])
    return " / ".join(parts) if parts else "неизвестен"


def _disk_free_gb(where: Path) -> float:
    try:
        return round(shutil.disk_usage(str(where)).free / (1 << 30), 1)
    except Exception:
        return 0.0


# ------------------------------------------------------------ сама проба

def probe(force: bool = False) -> dict:
    """Проба системы (кешируется на сутки) — см. докстринг модуля.

    Ключи: cpu, cpu_cores, ram_gb, disk_free_gb, gpu_name, gpu_vram_gb,
    studio_mode ("gpu"/"cpu"), probed (ISO-время).
    """
    global _mem_cache, _mem_cache_at
    with _lock:
        now = time.time()
        if (not force and _mem_cache is not None
                and now - _mem_cache_at < CACHE_TTL_S):
            return dict(_mem_cache)
        cached = _read_cache()
        if not force and cached and _cache_age_s(cached) < CACHE_TTL_S:
            _mem_cache, _mem_cache_at = cached, now
            return dict(cached)

        gpu_name, gpu_vram = _nvidia_gpu()
        try:
            from noah.paths import data_root  # noqa: PLC0415
            free_gb = _disk_free_gb(data_root())
        except Exception:
            free_gb = 0.0
        vmode = "gpu" if gpu_vram >= GPU_MIN_VRAM_GB else "cpu"
        prof = {
            "cpu": _cpu_str(),
            "cpu_cores": int(os.cpu_count() or 0),
            "ram_gb": _ram_gb(),
            "disk_free_gb": free_gb,
            "gpu_name": gpu_name,
            "gpu_vram_gb": gpu_vram,
            # v0.12.0: «режим речи» (было studio_mode — ключ оставлен
            # для совместимости старых кешей data/hwprobe.json)
            "voice_mode": vmode,
            "studio_mode": vmode,
            "probed": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _mem_cache, _mem_cache_at = prof, now
        _write_cache(prof)
        return dict(prof)


def _cache_file() -> Path | None:
    try:
        from noah.paths import data_root  # noqa: PLC0415
        return data_root() / CACHE_NAME
    except Exception:
        return None


def _read_cache() -> dict | None:
    try:
        f = _cache_file()
        if f is None or not f.exists():
            return None
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("probed") else None
    except Exception:
        return None


def _cache_age_s(prof: dict) -> float:
    try:
        t = time.mktime(time.strptime(prof["probed"], "%Y-%m-%d %H:%M:%S"))
        return max(0.0, time.time() - t)
    except Exception:
        return CACHE_TTL_S * 2.0


def _write_cache(prof: dict) -> None:
    try:
        f = _cache_file()
        if f is not None:
            f.write_text(json.dumps(prof, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    except Exception:
        pass


def invalidate() -> None:
    """Сбросить кеш пробы (для «диагностика установки» и тестов)."""
    global _mem_cache, _mem_cache_at
    with _lock:
        _mem_cache, _mem_cache_at = None, 0.0
        try:
            f = _cache_file()
            if f is not None and f.exists():
                f.unlink()
        except Exception:
            pass


# ------------------------------------------------------------------- текст

def summary_line(prof: dict | None = None) -> str:
    """Одна честная строка пробы — в журнал (как это видел хозяин v0.9.27)."""
    p = prof or probe()
    if p.get("gpu_name"):
        gpu = (f"видеокарта: {p['gpu_name']} "
               f"({p['gpu_vram_gb']:.0f} ГБ видеопамяти)")
        mode = "быстрый — на видеокарте (GPU)"
    else:
        gpu = "видеокарта NVIDIA не найдена"
        mode = "надёжный — на процессоре (CPU)"
    return (f"железо: проба системы — {gpu}; ОЗУ {p.get('ram_gb', 0):.0f} ГБ; "
            f"ЦП: {p.get('cpu', 'неизвестен')}; на диске свободно "
            f"{p.get('disk_free_gb', 0):.0f} ГБ · режим студии: {mode}")
