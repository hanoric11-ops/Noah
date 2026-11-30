---
name: spreadsheet-analysis
description: Analyzes spreadsheets (xlsx, csv): formulas, pivots, charts, data cleaning. Use when the user asks to process, analyze or clean table data.
---

1. Загружай данные: для xlsx — openpyxl/pandas; для csv — стандартный csv или pandas.
2. Сначала осмотри данные: размеры, столбцы, типы, пропущенные значения.
3. Считай ключевые метрики (итоги, средние, проценты) и настрой агрегации.
4. Для графиков — выбери вид (столбцы/линии/круг) по задаче.
5. Возвращай результат: числа, выводы, и где подобрать график.

Gotchas:
• Если данных много — считай по частям, не роняй память.
• Формулы: проверяй, что исходные формулы не переписаны в текст.
