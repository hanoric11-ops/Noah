---
name: noah-data-management
title: Данные и память Ноя
description: Управление внутренними данными Ноя: базы знаний, резервные копии, файлы памяти и очистка.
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
