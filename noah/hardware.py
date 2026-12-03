"""Аппаратная автоадаптация Ной (v0.12.0) — закон хозяина о железе.

Хозяин (закон проекта): «сильно не привязывайся к моему железу — данный
ИИ я планирую предоставить друзьям, соответственно все текущие и будущие
аспекты должны подстраиваться под систему и считывать её данные».

Проба системы — в noah/hwprobe.py (CPU/ядра/ОЗУ/диск/GPU+VRAM через
nvidia-smi, кеш на сутки). Этот модуль — СЛОЙ РЕШЕНИЙ поверх пробы:
что железо означает для локального мозга и движков речи (Blue TTS v3,
GigaAM-v3, faster-whisper) и что честно показать пользователю.
"""
from __future__ import annotations

from noah import hwprobe

# Ориентиры локальных моделей (мозг 4B + речь ONNX/whisper):
RAM_MIN_GB = 8.0
DISK_MIN_GB = 10.0        # модели мозга/речи + запас
VRAM_COMFORT_GB = 6.0


def profile(force: bool = False) -> dict:
    """Проба железа (кешируется в hwprobe) — см. noah/hwprobe.py."""
    return hwprobe.probe(force=force)


def voice_mode(prof: dict | None = None) -> str:
    """Режим речи по железу: 'gpu' | 'cpu' (подсказка, не приказ)."""
    p = prof or profile()
    return "gpu" if (p.get("gpu_vram_gb") or 0) >= VRAM_COMFORT_GB else "cpu"


def voice_mode_line(prof: dict | None = None) -> str:
    p = prof or profile()
    if p.get("gpu_name"):
        vram = p.get("gpu_vram_gb") or 0.0
        if vram >= VRAM_COMFORT_GB:
            return (f"видеокарта {p['gpu_name']} ({vram:.0f} ГБ) — речь "
                    "и мозг могут работать на GPU, быстро")
        return (f"видеокарта {p['gpu_name']} ({vram:.0f} ГБ) — автовыбор "
                "видеокарты или процессора")
    return "видеокарта NVIDIA не найдена — речь надёжно пойдёт на процессоре"


def warnings(prof: dict | None = None) -> list[str]:
    """Честные предупреждения по железу (пусто — всё в порядке)."""
    p = prof or profile()
    out: list[str] = []
    ram = p.get("ram_gb") or 0.0
    disk = p.get("disk_free_gb") or 0.0
    if ram and ram < RAM_MIN_GB:
        out.append(f"ОЗУ {ram:.0f} ГБ — меньше желаемых 8 ГБ: речь может "
                   "подтормаживать, но работать будет.")
    if disk and disk < DISK_MIN_GB:
        out.append(f"На диске свободно {disk:.0f} ГБ — модели мозга "
                   "и распознавания могут не поместиться, освободите место.")
    if not p.get("gpu_name"):
        out.append("Голос будет синтезироваться на процессоре — первая "
                   "фраза может готовиться заметно дольше; это нормально.")
    return out


def verdict_lines() -> list[str]:
    """2–4 строки для чата: что Ной думает о железе."""
    p = profile()
    lines = [f"Железо: {voice_mode_line(p)}.",
             f"ОЗУ {p.get('ram_gb', 0):.0f} ГБ, на диске свободно "
             f"{p.get('disk_free_gb', 0):.0f} ГБ."]
    lines.extend(warnings(p))
    return lines


def device_capabilities(force: bool = False) -> dict:
    """Текущее железо, загрузка GPU и доступные бэкенды (ONNX Runtime / CUDA)."""
    p = profile(force=force)
    load = None
    try:
        load = hwprobe.nvidia_load()
    except Exception:
        load = None

    ort_provs: list[str] = []
    try:
        import onnxruntime as ort  # noqa: PLC0415
        ort_provs = list(ort.get_available_providers() or [])
    except Exception:
        ort_provs = []

    ct2_cuda = False
    try:
        import ctranslate2  # noqa: PLC0415
        ct2_cuda = int(ctranslate2.get_cuda_device_count() or 0) > 0
    except Exception:
        ct2_cuda = False

    return {
        "gpu_name": p.get("gpu_name"),
        "gpu_vram_gb": float(p.get("gpu_vram_gb") or 0.0),
        "gpu_util_pct": float(load["util_pct"]) if load else None,
        "vram_used_mb": float(load["vram_used_mb"]) if load else None,
        "vram_total_mb": float(load["vram_total_mb"]) if load else None,
        "ram_gb": float(p.get("ram_gb") or 0.0),
        "cpu": str(p.get("cpu") or ""),
        "disk_free_gb": float(p.get("disk_free_gb") or 0.0),
        "ort_providers": ort_provs,
        "cuda_ort": "CUDAExecutionProvider" in ort_provs,
        "dml_ort": "DmlExecutionProvider" in ort_provs,
        "ct2_cuda": ct2_cuda,
    }


def hardware_status_line(force: bool = False) -> str:
    """Короткая строка о GPU/VRAM/CPU и доступных ускорителях для Настроек."""
    caps = device_capabilities(force=force)
    parts: list[str] = []
    if caps["gpu_name"]:
        vram = caps["gpu_vram_gb"]
        gpu_txt = f"GPU: {caps['gpu_name']} ({vram:.1f} ГБ VRAM"
        if caps["vram_used_mb"] is not None and caps["vram_total_mb"]:
            used_gb = caps["vram_used_mb"] / 1024.0
            tot_gb = caps["vram_total_mb"] / 1024.0
            util = caps["gpu_util_pct"]
            util_s = f", загрузка {util:.0f}%" if util is not None else ""
            gpu_txt += f", занято {used_gb:.1f}/{tot_gb:.1f} ГБ{util_s}"
        gpu_txt += ")"
        parts.append(gpu_txt)
    else:
        parts.append("GPU NVIDIA не найдена")

    if caps["cpu"]:
        parts.append(f"CPU: {caps['cpu']}")
    if caps["ram_gb"]:
        parts.append(f"ОЗУ: {caps['ram_gb']:.0f} ГБ")

    accels = []
    if caps["cuda_ort"] or caps["ct2_cuda"]:
        accels.append("CUDA")
    if caps["dml_ort"]:
        accels.append("DirectML")
    accels.append("CPU")
    parts.append("Ускорители: " + ", ".join(accels))
    return " · ".join(parts)


def summary_line(prof: dict | None = None) -> str:
    """Одна строка для журнала запуска (проба + режим речи)."""
    p = prof or profile()
    mode = voice_mode(p)
    word = "быстрый — на видеокарте (GPU)" if mode == "gpu" \
        else "надёжный — на процессоре (CPU)"
    if p.get("gpu_name"):
        gpu = (f"видеокарта: {p['gpu_name']} "
               f"({p.get('gpu_vram_gb', 0):.0f} ГБ видеопамяти)")
    else:
        gpu = "видеокарта NVIDIA не найдена"
    return (f"железо: проба системы — {gpu}; ОЗУ {p.get('ram_gb', 0):.0f} ГБ; "
            f"ЦП: {p.get('cpu', 'неизвестен')}; на диске свободно "
            f"{p.get('disk_free_gb', 0):.0f} ГБ · режим речи: {word}")
