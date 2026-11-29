---
name: noah-self-management
description: Manages Noah itself: configuration, modules, skills, evolution. Use when the user or Noah needs to manage its own capabilities.
---

1. Конфигурация — config.json (роли мозга, навыки, настройки).
2. Навыки — SKILL.md в docs/skills и data/skills (SkillRegistry).
3. Модули — data/mind/modules/*.json (разум, модули по запросу).
4. Саморазвитие — mind/evolution.py (проверка себя, идеи, предложения).

Gotchas:
• Кода саморазвитием не правится — только файлы-предложения.
• Изменения конфига — через панель/настройки.
• Все действия системные — с подтверждением.
