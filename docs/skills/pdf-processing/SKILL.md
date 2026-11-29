---
name: pdf-processing
description: Extracts text and tables from PDF files, fills PDF forms. Use when working with PDF documents or document extraction.
---
1. Открой PDF с помощью read_text_file или action для файлов.
2. Выдели текст по частям — каждый отрывок до 1000 символов.
3. Для таблиц переведи ячейки в строки.
4. Возвращай текст по частям, без потерь.

Gotchas: иногда PDF содержит изображения без текстового слоя — тогда
сообщи честно, что текст не извлечен.
