---
name: superpowers-workflow
description: Applies disciplined engineering workflow: clarify scope, write step-by-step implementation plan, follow test-driven development, debug root cause and verify with real checks. Use when building features, refactoring, or fixing bugs.
---

Дисциплинированный цикл разработки (`superpowers-workflow`, паттерн `obra/superpowers`).

1. **Уточнение и план до кода**:
   - Перед изменениями зафиксируй цель, ограничения, затронутые модули и критерии приёмки.
   - Если задача составная, разбей её на проверяемые шаги (через `agent_plan` или чеклист).
2. **TDD и минимальные точечные правки**:
   - Сначала сформулируй или напиши проверяемый тест/ожидание для крайних случаев, затем реализуй минимально достаточный код.
   - Не делай лишних переписываний смежных модулей.
3. **Поиск первопричины и верификация**:
   - При сбоях ищи первопричину по стеку, воспроизводи минимальным случаем и проверяй регрессии.
   - Считай задачу завершённой только после прохождения реальных тестов и проверок границ.
