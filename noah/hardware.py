"""Аппаратная автоадаптация Ной (v0.12.0) — закон хозяина о железе.

Хозяин (закон проекта): «сильно не привязывайся к моему железу — данный
ИИ я планирую предоставить друзьям, соответственно все текущие и будущие
аспекты должны подстраиваться под систему и считывать её данные».

Проба системы — в noah/hwprobe.py (CPU/ядра/ОЗУ/диск/GPU+VRAM через
nvidia-smi, кеш на сутки). Этот модуль — СЛОЙ РЕШЕНИЙ поверх пробы:
что железо означает для голоса Voicebox и что честно сказать хозяину.

Важно: за CPU/GPU у Voicebox отвечает САМ сервер (CUDA/DirectML/CPU
с каскадным падением вниз) — Ной не ломает чужую логику, а только
информирует и предупреждает. Хардкода под конкретную машину нет.
"""
from __future__ import annotations

from noah import hwprobe

# Ориентиры Voicebox (по документации модели Chatterbox Multilingual
# ~3 ГБ видеопамяти; минимум системы 8 ГБ ОЗУ / 5 ГБ диска):
RAM_MIN_GB = 8.0
DISK_MIN_GB = 10.0        # модель речи 3,2 ГБ + запас (Whisper ~1,5 ГБ)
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
                    "пойдёт на видеокарте, быстро")
        return (f"видеокарта {p['gpu_name']} ({vram:.0f} ГБ) — Voicebox "
                "сам выберет: видеокарта или процессор")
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
        out.append(f"На диске свободно {disk:.0f} ГБ — модель речи "
                   f"(~3,2 ГБ) и модель распознавания могут не поместиться, "
                   "освободите место.")
    if not p.get("gpu_name"):
        out.append("Голос будет синтезироваться на процессоре — первая "
                   "фраза может готовиться заметно дольше; это нормально.")
    return out


def verdict_lines() -> list[str]:
    """2–4 строки для чата: что Ной думает о железе под Voicebox."""
    p = profile()
    lines = [f"Железо: {voice_mode_line(p)}.",
             f"ОЗУ {p.get('ram_gb', 0):.0f} ГБ, на диске свободно "
             f"{p.get('disk_free_gb', 0):.0f} ГБ."]
    lines.extend(warnings(p))
    return lines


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
