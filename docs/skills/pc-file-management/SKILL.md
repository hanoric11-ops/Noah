---
name: pc-file-management
description: Works with files and folders on the PC: search, read, organize, move. Use when the user asks to find, open, organize or manage files.
---

1. Начинай с file_index_search — индекс дисков даёт быстрый поиск по имени.
2. Для списка файлов/папок — list_files, find_files, file_info.
3. Для чтения — read_text_file; для создания/перемещения/удаления —
   create_folder, move_file, copy_file, delete_to_trash (confirm).
4. После действий проверяй результат и честно отчитывайся.

Gotchas:
• Удаление и перемещение — действия confirm: требуют подтверждения.
• Никогда не указывай пути вне проектных папок без спроса.
• Используй индекс, а не перебор диска, чтобы не грузить ПК.
