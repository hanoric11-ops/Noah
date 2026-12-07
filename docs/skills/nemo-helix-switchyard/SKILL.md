---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-switchyard
title: NeMo Switchyard — умная маршрутизация моделей
description: NeMo Switchyard — интеллектуальная маршрутизация запросов между быстрой (efficient) и мощной (capable) моделями по стратегиям capability_router, stage_router (эскалация по уверенности) и random_routing. Trigger: switchyard, маршрутизация моделей, stage router, эскалация модели.
---

# NeMo Switchyard (Умная маршрутизация моделей)

Адаптированный роутер из **NVIDIA NeMo Helix** (`plugins/nemo-switchyard` → `noah/helix/switchyard.py`, интегрирован в `noah/brains/__init__.py`).

## Три стратегии
1. `capability_router` — лёгкие типовые запросы направляются в быструю модель (`efficient`), сложный код/планирование/RAG — в сильную (`capable`).
2. `stage_router` (`efficient_first`) — сначала отвечает быстрая модель; если уверенность ответа ниже `confidence_threshold` (короткий обрыв, неуверенность, незакрытый код), запрос автоматически эскалируется к сильной модели.
3. `random_routing` — вероятностное A/B распределение нагрузки (`strong_probability`).

## Настройка
Выбирается в **Настройки → Маршрутизация, поведение и безопасность → NeMo Switchyard** либо в `config.json` в секции `helix.switchyard` (строго соблюдает режим приватности при наличии данных карт и `local_only`).
