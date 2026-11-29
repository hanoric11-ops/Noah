---
name: pc-automation-routines
description: Automates repetitive PC routines: steps, scripts, schedules. Use when the user wants to automate a recurring task.
---

1. Определи рутину и шаги.
2. Разбей на простые действия (открыть, запустить, напомнить).
3. Скомбинируй через существующие действия (start_program, open_path,
   add_reminder).
4. При необходимости — подсказка о PowerShell с подтверждением.

Gotchas:
• Начинай с простых действий, не прыгай сразу к скриптам.
• Все изменения системы — с подтверждением.
• Режим: после автоматизации проверь результат.
