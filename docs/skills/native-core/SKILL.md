---
name: native-core
title: Нативное C++20-ядро (Native Core) с Python fallback
description: Кросс-платформенные C++20 модули (noah_native_io, noah_native_index, noah_game_layer) для низкоуровневого VAD/AEC, быстрого подсчёта файлов и сглаживания координат с 100% Python fallback.
---

# Нативное C++20-ядро Ноя (Native Core, Блок 7)

Необязательный слой ускорения на C++20 (`native/`), собираемый под Windows x64 (`.dll`) и Linux x64 (`.so`) без внешних зависимостей.

## Модули

- **`noah_native_io`**: вычисление RMS int16 и детектор голосовой активности (VAD), адаптивное вычитание эха (AEC) и хэш глобальных сочетаний клавиш.
- **`noah_native_index`**: быстрый обход ФС `std::filesystem` (с пропуском `.git`/`.venv`/`node_modules`) и FNV-1a.
- **`noah_game_layer`**: EMA-сглаживание координат оверлея/аватара, зажим рамки к границам экрана и зонд графического стека.
- **Прозрачный Python fallback**: публичный facade `noah/native_core.py` автоматически переключается на Python, если бинарники не собраны или задан `NOAH_DISABLE_NATIVE=1`.
- **Внутренняя структура Python**: `noah/_native_core/registry.py` владеет поиском библиотек и контрактами ABI; `audio.py`, `index.py` и `game.py` разделяют домены и их fallback. Потребителям следует импортировать только публичный `noah.native_core`, не приватные модули.
