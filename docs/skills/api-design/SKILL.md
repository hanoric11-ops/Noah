---
name: api-design
description: Designs REST and RPC APIs: endpoints, payloads, errors, auth. Use when the user asks to design or document an API.
---

1. Определь ресурсы и их эндпоинты (GET/POST/PUT/DELETE).
2. Продумай схемы запросов/ответов (JSON) и состояния ошибок.
3. Добавь валидацию и ограничения (размеры, типы).
4. Опиши авторизацию и верни примеры вызовов.

Gotchas:
• REST-названия должны быть понятными и ресурсными, не глаголами.
• Верни одинаковые структуры ошибок, чтобы их читать.
