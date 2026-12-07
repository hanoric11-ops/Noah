---
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
name: nemo-helix-guardrails
title: NeMo Guardrails и PII Shield — защита от jailbreak и утечек
description: NeMo Guardrails & PII Shield — защита от jailbreak, prompt-injection, Base64/zero-width обфускации, а также контекстный сканер и анонимайзер PII и API-ключей (карты Луна, AWS, OpenAI, Anthropic, GitHub, NVIDIA, JWT). Trigger: guardrails, jailbreak, pii, утечка секретов, инъекция промпта.
---

# NeMo Guardrails & PII/Secret Shield

Адаптированный контур входной/выходной защиты из **NVIDIA NeMo Helix** (`noah/helix/guardrails.py`, `noah/helix/pii_shield.py`).

## Что проверяет
1. **Jailbreak & Prompt Injection Detector** (`helix_guardrail_check`):
   - Переопределение системных инструкций (RU/EN), роли вроде DAN / Developer Mode;
   - Попытки извлечения системного промпта и API-ключей;
   - Скрытые инъекции в Base64 и zero-width символы обфускации;
   - Обезвреживание недоверенных вложений/документов (`sanitize_untrusted_text`).
2. **PII & Secret Shield** (`helix_pii_scan`):
   - Контекстные детекторы с окном ±80 символов и проверкой карт по Луну;
   - Поиск и маскировка ключей `nvapi-`, `sk-`, `sk-ant-`, `ghp_`, `github_pat_`, `glpat-`, `AKIA`, `AIza`, `hf_`, `gsk_`, `xox*`, `sk_live_`, JWT, приватных ключей и токенов Telegram.
3. **Closed-Book Middleware**: изоляция сетевых инструментов на время закрытых тестов.
