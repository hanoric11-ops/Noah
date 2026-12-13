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

## Проверка производительности

`benchmark_native_core.py` сначала проверяет численный паритет, затем сравнивает native-вызовы и Python/NumPy fallback на временных PCM-буферах. Для поиска host-specific crossover запускайте режим, который временно принудительно включает доступные native kernels выше обычных лимитов диспетчеризации; настройки восстанавливаются после бенчмарка:

```bash
PYTHONPATH=. .venv/bin/python scripts/benchmark_native_core.py \
  --measure-native-crossover \
  --sample-counts 12288 16384 24576 32768 48000 65536 \
  --decimation-steps 2 --linear-resample-rates 22050 \
  --iterations 1000 --repeats 7 --warmup 100
```

Результаты зависят от хоста и служат основанием для локальной настройки диспетчеризации, а не CI-порогом. ABI и Python fallback при таком измерении не меняются.
