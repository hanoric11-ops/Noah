---
name: pc-clipboard-work
description: Works with clipboard: read, write, history, restore. Use when the user needs clipboard operations.
---

1. Последнее содержимое — read_clipboard.
2. История буфера — clipboard_history.
3. Сохранение в буфер — write_clipboard (confirm, если данные).
4. Возврат предыдущего — restore_previous_clip.

Gotchas:
• Буфер обмена может содержать личные данные — не передавай в
  интернет без спроса.
• Запись в буфер — действие confirm.
