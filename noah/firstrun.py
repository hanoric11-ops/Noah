"""Визард первого запуска Ной (пункт 1: standalone exe + авто-модель).

Пользовательский сценарий (29.11.2026, пункт 1):
  1) при первом запуске Ной сверяется с железом пользователя;
  2) РЕКОМЕНДУЕТ локальную модель, лучше подходящую для его функционала;
  3) пользователь выбирает модель — начинается автоматическая загрузка
     модели в корень программы (прогресс в панели по закону dlman);
  4) после установки Ной работает с этой моделью БЕЗ Ollama
     (llama.cpp сервер запускается сам — noah/llama_server.py);
  5) в настройках можно отказаться от облачных (route_mode = local_only)
     или наоборот — cloud_first / local_first.

Функции:
  • needs_wizard()      — показать визард? (см. modelstore.needs_wizard);
  • wizard_plan()       — железо + рекомендации (для отображения);
  • run_wizard()        — оркестрация: probe → рекомендации → выбор →
                          установка → выбор модели → route-mode → done.
                          Колбэки progress(p, note) и choose(ids) позволяют
                          вешать это на GUI/консоль без повторной логики.
"""
from __future__ import annotations

import logging

from noah import hwprobe
from noah.modelstore import (hardware_line, install, model,
                             recommend, select, status_line)
from noah import modelstore as _ms

log = logging.getLogger("noah.firstrun")


def needs_wizard() -> bool:
    """Нужно ли показывать визард первого запуска (см. modelstore)."""
    return _ms.needs_wizard()


def wizard_plan() -> dict:
    """Железо + рекомендации + состояние — для панели/консоли."""
    prof = hwprobe.probe()
    recs = recommend(prof)
    return {
        "needed": needs_wizard(),
        "hardware": prof,
        "hardware_line": hardware_line(prof),
        "recommendations": [
            {"id": spec.id, "name": spec.name, "description": spec.description,
             "size_gb": spec.size_gb, "reason": reason}
            for spec, reason in recs
        ],
        "status": status_line(),
    }


def run_wizard(choose=None, progress=None, route_mode: str = "local_first") -> dict:
    """Показать визард и провести первого запуска.

    choose(recommendations: list[dict]) -> str | None:
        колбэк выбора модели (GUI/консоль). Если None — берётся первая
        рекомендация (автоприём — визард не блокирует пользователя).
    progress(p: float, note: str):
        прогресс загрузки модели (по закону dlman).

    Результат — отчёт dict: ok, chosen, installed, message.
    """
    plan = wizard_plan()
    recs = plan.get("recommendations") or []
    if not recs:
        return {
            "ok": False,
            "message": ("Железо не позволяет ни одну модель каталога "
                        "(не хватает ОЗУ/VRAM/диска) — используйте облачные "
                        "мозги или ослабьте требования диска."),
        }

    chosen_id = None
    if choose is not None:
        try:
            chosen_id = choose(recs)
        except Exception as e:                                     # noqa: BLE001
            log.warning("колбэк выбора упал (%s) — автовыбор первой модели", e)
    if not chosen_id or not model(chosen_id):
        chosen_id = recs[0]["id"]
        log.info("визард: выбрана автоматически лучшая рекомендация %s", chosen_id)

    spec = model(chosen_id)
    # 1) загрузка модели в корень программы
    install(chosen_id, progress=progress)
    # 2) выбор модели + настройка route-mode
    select(chosen_id, route_mode=route_mode)
    return {
        "ok": True,
        "chosen": chosen_id,
        "chosen_name": spec.name,
        "message": (f"Модель {spec.name} установлена и выбрана. Ной работает "
                    "с ней локально — без Ollama, всё внутри программы. "
                    "Облачные мозги: настройки → маршрут (local_only/cloud_first)."),
    }
