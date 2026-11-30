---
name: ocr-extraction
description: Extracts text from images of documents (screenshots, photos) using vision or OCR. Use when the user provides a document image and asks to read it.
---

1. Если есть изображение файла — используй действие whats_on_screen или vision, чтобы прочитать текст.
2. Разбей документ на части, читай по частям для точности.
3. Восстанови структуру: заголовки, параграфи, таблицы.
4. Если текст нечёткий — перечитай его, подтверди и при необходимости уточни у пользователя.

Gotchas:
• Распознавание может ошибиться в цифрах и иероглифах — сверяй.
• Если нет файла с изображением — попросите его у пользователя.
