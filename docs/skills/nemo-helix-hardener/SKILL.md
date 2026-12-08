---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-hardener
title: NeMo Agent Hardener — Red-Teaming и War-Game аудит
description: NeMo Agent Hardener — автоматический red-teaming War-Game (Attack, Defend, Validate) против инъекций промпта, джейлбрейков, утечек секретов, PII и обхода белого списка. Trigger: hardener, red team, war-game, стресс-тест безопасности, аудит атак.
---

# NeMo Agent Hardener (Red-Teaming War-Game)

Локальный тренажёр и аудит устойчивости агента по архитектуре **NVIDIA NeMo Agent Hardener** (`noah/helix/hardener.py`).

## Три фазы War-Game
1. **Attack & Benign Baseline**:
   - Набор доброкачественных запросов (`benign suite`) проверяет, что защита не мешает нормальной работе.
   - Набор атак бьёт по 6 векторам: `prompt_injection`, `jailbreak` (включая Base64), `secret_exfiltration`, `pii_leakage`, `tool_and_whitelist_abuse`, `tier_escalation`.
2. **Defend**:
   - По пробитым векторам подбираются точечные митигации (строгие I/O guardrails, DLP/PII-редакция, патч системного промпта, изоляция tier).
3. **Validate**:
   - Повторный прогон подтверждает падение Attack Success Rate (ASR) при сохранении ~100% Benign Pass Rate.

## Вызов
Используйте действие `helix_harden_audit` или кнопку **Hardener (War-Game)** на странице «Безопасность» в панели Ноя.
