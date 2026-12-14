"""Кэш телеметрии GPU (имя и нагрузка) для виджетов и Островка.

Вынесен из ``noah.home_widgets``: ``noah.island_tools`` читает кэш для
строки статуса, а home_widgets зависит от media_control — прямой импорт
замыкал цикл. Тесты патчат ``noah.home_widgets._read_gpu_cached``, поэтому
home_widgets переэкспортирует имя.
"""
from __future__ import annotations

import threading
import time

from noah import hwprobe

_GPU_CACHE_LOCK = threading.Lock()
_GPU_CACHE: dict[str, object] = {"ts": 0.0, "name_ts": 0.0, "gpu_name": None, "load": None}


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
