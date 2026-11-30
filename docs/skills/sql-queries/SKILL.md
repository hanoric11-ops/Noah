---
name: sql-queries
description: Writes and optimizes SQL queries: joins, aggregation, indexes. Use when the user asks to query or analyze a database with SQL.
---

1. Уточни схему: таблицы, столбцы, связи.
2. Напиши запрос шаблонно: SELECT с нужными столбцами, WHERE, GROUP BY.
3. Сначала запросы с индексами на внешние ключи.
4. Проверь правильность результата на небольшом наборе данных.

Gotchas:
• Избегайте SELECT *, когда нужны конкретные столбцы.
• При больших данных — думайте об индексах и оптимизации.
