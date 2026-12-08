---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-compass
title: NeMo Compass — анализ трейсов и сбоев агента
description: NeMo Compass — анализ трейсов диалогов и вызовов инструментов Ноя, выявление повторяющихся сбоев, аномалий задержек, нарушений политик и формирование устойчивых Insights и eval-кейсов. Trigger: compass, трейсы, инсайты, анализ сбоев, trace analysis.
---

# NeMo Compass (Анализ трейсов и сбоев агента)

Адаптированный локальный модуль анализа производственных трейсов агента из **NVIDIA NeMo Helix** (`noah/helix/traces.py`).

## Когда применять
- Когда инструмент или диалог периодически сбоит, отвечает слишком долго или возвращает пустой ответ.
- Перед обновлением промптов или моделей, чтобы найти повторяющиеся паттерны отказов.

## Инструменты Ноя
1. `helix_compass_analyze(min_cases=3, limit=200)` — запускает анализ четырёх категорий сигналов:
   - `tool-issues` — повторяющиеся ошибки/отклонения вызовов инструментов;
   - `latency-and-anomalies` — скачки задержек, пустые ответы и сбои генерации;
   - `safety-and-guardrails` — частые срабатывания защиты;
   - `ethos-divergence` — попытки выхода за политики доступа/белые списки.
2. Порог повторяемости (`min_cases`, по умолчанию 3): единичные наблюдения честно выводятся как `below_threshold`, а повторяющиеся сохраняются как устойчивые `Insights` со списком `evidence_trace_ids`.
3. `helix_eval_run(author_from_traces=True)` — автоматически преобразует найденные проблемные трейсы в регрессионный eval-набор (Eval Author).
