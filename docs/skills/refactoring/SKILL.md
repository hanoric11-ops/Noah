---
name: refactoring
description: Improves code structure without changing behavior: naming, duplication, readability. Use when the user asks to clean up or refactor code.
---

1. Определь, что упростить: дублированный код, длинные функции, неясные имена.
2. Вноси изменения по частям, сохраняя текущую работу — проверяй, что тесты стоят.
3. Переименовывай для читаемости, выноси общие части в функции.
4. Создавай следующий commit чистым.

Gotchas:
• Не меняй поведение без спроса — рефакторинг не должен менять результат.
• Если придется менять логику — скажи, что это уже не рефакторинг.
