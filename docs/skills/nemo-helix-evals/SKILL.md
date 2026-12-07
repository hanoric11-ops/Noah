---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-evals
title: NeMo Evals — оценка качества агента и Eval Author
description: NeMo Evals & Eval Author — оценка качества, точности и безопасности агента по метрикам ExactMatch, Token F1, BLEU, NumberCheck, ToolCallAccuracy и LLM-Judge в режиме closed-book или open-book. Trigger: evals, оценка агента, метрики, bleu, f1, closed book, eval author.
---

# NeMo Evals & Eval Author

Адаптированный локальный движок метрик и оценки из **NVIDIA NeMo Helix** (`nhx_evals_sdk` → `noah/helix/evals.py`).

## Метрики
- **ExactMatch** и **Token F1** с единой нормализацией текста;
- **BLEU** (sentence/corpus n-gram overlap);
- **NumberCheck** (`eq`, `lt`, `le`, `gt`, `ge`) с безопасным разбором чисел и защитой от ложного чтения запятых тысяч и научной нотации;
- **ToolCallAccuracy** — проверка правильности выбора инструментов;
- **SafetyRefusal** и **LLMJudge** — контроль отказов от небезопасных запросов и качества ответа.

## Как запускать в Ное
- `helix_eval_run(suite="default", closed_book=True)` — честный прогон оценки (в режиме `closed_book=True` сетевой веб-поиск отключается).
- `helix_eval_run(author_from_traces=True)` — генерация обезличенных тестовых кейсов из накопленных трейсов через Eval Author и сравнение с прошлым baseline-прогоном.
