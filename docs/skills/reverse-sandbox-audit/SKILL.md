---
name: reverse-sandbox-audit
description: Performs static, read-only security inspection of unfamiliar binaries, scripts or configs inside an isolated sandbox without executing untrusted payloads. Use when auditing unknown files or suspicious code safely.
---

Безопасный статический аудит файлов в песочнице (`reverse-sandbox-audit`).

1. **Только статика и изоляция**:
   - Никогда не запускай непроверенный бинарник или скрипт на основной системе; работай через чтение заголовков, строк, AST (`code_review`, `code_action`) и изолированную песочницу.
2. **Поиск индикаторов риска**:
   - Проверяй скрытые сетевые вызовы, автозапуск, чтение токенов/переменных окружения, динамическое исполнение (`eval`, `exec`, `ctypes`, `subprocess`), обфускацию base64/zlib.
3. **Отчёт владельцу**:
   - Перечисли найденные артефакты с точными путями/строками и безопасные шаги дальнейшей проверки.
