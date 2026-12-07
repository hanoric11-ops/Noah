---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-prompt-master
title: NeMo Prompt Master — оптимизация промптов и GA-эволюция
description: NeMo Prompt Master & GA Optimizer — санитизация секретов, 9-мерная диагностика, структурная пересборка промптов и генетическая эволюционная оптимизация с Oracle Feedback. Trigger: prompt master, оптимизация промпта, улучшить промпт, ga optimizer.
---

# NeMo Prompt Master & GA Prompt Optimizer

Объединяет методику **Prompt Master** и эволюционный **GA Prompt Optimizer** из **NVIDIA NeMo Helix** (`noah/helix/prompt_master.py`).

## Возможности
- **Санитизация**: вырезает случайно вставленные API-ключи/PII и нейтрализует фальшивые системные теги перед анализом.
- **9-мерная диагностика**: проверяет наличие Task, Target Tool, Output Format, Constraints, Input, Context, Audience, Success Criteria и Examples; выставляет балл `0..100`.
- **Оптимизация**: структурная пересборка (и доработка через LLM при наличии) + опциональный запуск генетического алгоритма (`run_ga=True`) с адаптивным **Oracle Feedback** (включается при стагнации, падении дисперсии или снижении разнообразия популяции).

## Вызов
Действие `helix_prompt_master(prompt=..., goal=..., output_format=..., run_ga=...)`.
