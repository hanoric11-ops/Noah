---
name: noah-security-audit
description: Audits and hardens Noah's own security: supervisor, whitelist, DLP, self-copies. Use when checking Noah's security.
---

1. Надзиратель — supervisor.py: whitelist ALLOWED_HOSTS, DLP-фильтры,
     самокопие scan_self_copies.
2. Проверка: все исходящие запросы только в whitelist.
3. Проверка самокопий — нет копий Ноя на дисках.
4. Отчёт: нарушения, рекомендации.

Gotchas:
• Белый список — только в коде supervisor.py, config не меняет.
• Никогда не разрешай отправлять коды/личные данные.
• Не трогайте правила безопасности без подтверждения.
