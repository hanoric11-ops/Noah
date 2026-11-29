---
name: noah-data-management
description: Manages Noah's data: databases, backups, memory, files. Use when the user manages Noah's data.
---

1. Пути данных — paths.py::app_data_dir() (data/ рядом с программой).
2. Бэкапы — backup.py: auto-snaphot (лимит 5), ручная загрузка.
3. Базы — memory.db (память диалогов), mind/memory.db (Разум),
   cliplog, reminders, fileindex.
4. Проверка и резерв — предложите проверку резерва.

Gotchas:
• Пути — через app_data_dir, а не hardcoded.
• Резерв — только с подтверждением.
• Не теряйте оригинальные данные.
