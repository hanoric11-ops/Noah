---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-safe-synth
title: NeMo Safe Synthesizer — синтез и очистка датасетов от PII
description: NeMo Safe Synthesizer & Data Designer — генерация синтетических eval и ShareGPT SFT-датасетов из сценариев и трейсов Ноя с обязательной очисткой PII и секретных ключей. Trigger: safe synthesizer, data designer, синтетический датасет, очистка jsonl.
---

# NeMo Safe Synthesizer & Data Designer

Модуль безопасного синтеза и обезличивания датасетов из **NVIDIA NeMo Helix** (`noah/helix/synthesizer.py`).

## Назначение
- Генерация воспроизводимых датасетов в форматах `eval` (JSONL для `helix_eval_run`) и `sharegpt` (для локального QLoRA/Unsloth дообучения в `noah/mind/finetune.py`).
- Сбор примеров из доменных шаблонов (`math_reasoning`, `safety_refusal`, `coding`, `general_qa`) и реальных успешных трейсов Ноя.
- Автоматическая фильтрация и замена всех PII и токенов/ключей через `noah.helix.pii_shield` перед записью в `data/helix/datasets/`.

## Вызов
Действие `helix_synth_dataset(domain="all", fmt="eval", count=20)` (с подтверждением записи файла).
