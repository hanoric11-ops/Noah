---
name: archify-diagrams
description: Creates clear system architecture maps, component diagrams, data flows and sequence charts in Mermaid or ASCII. Use when explaining architecture, designing subsystems, or documenting workflows.
---

Архитектурные схемы и диаграммы (`archify-diagrams`, паттерн `archify`).

1. **Структура схемы**:
   - Выделяй границы подсистем, направления потоков данных, очереди/шины, хранилища и точки контроля безопасности.
   - Используй валидный `Mermaid` (`flowchart TD` / `sequenceDiagram`) или компактный ASCII для терминала.
2. **Согласованность с кодом**:
   - Проверяй реальные модули и зависимости (например, через `archmap` или чтение файлов), не выдумывая несуществующих сервисов.
3. **Читаемость**:
   - Делай не более 12–15 узлов на одну диаграмму; крупные системы декомпозируй на обзорную карту и схемы отдельных модулей.
