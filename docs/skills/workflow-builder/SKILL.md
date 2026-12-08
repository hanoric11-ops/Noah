---
name: workflow-builder
title: Визуальный конструктор сценариев (Workflow Builder)
description: Создание и запуск многошаговых локальных сценариев (Trigger → Step 1 → Step 2) с расписанием, системными порогами, шаблонами и экспортом в n8n.
---

# Визуальный Workflow Builder Ноя

Позволяет строить цепочки действий Ноя с триггерами по расписанию, изменению файла или системной нагрузке (RAM/диск/CPU).

## Действие `workflow_builder`

- `action="templates"` — показать готовые шаблоны (`system_health_watch`, `companion_pulse`, `dev_quick_audit`).
- `action="create_from_template", template_id="..."` — создать сценарий из шаблона.
- `action="add_step", workflow_id="...", step_title="...", step_action="..."` — добавить шаг в цепочку.
- `action="run", workflow_id="..."` — запустить сценарий с отчётом по каждому шагу.
- `action="export_n8n", workflow_id="..."` — экспортировать цепочку в формат узлов n8n JSON.
