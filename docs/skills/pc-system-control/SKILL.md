---
name: pc-system-control
description: Controls the PC: processes, programs, power, screen, volume. Use when the user asks to manage the computer.
---

1. Процессы — list_processes (чтение); close_process (confirm, по
     идентификатору процесса).
2. Запуск программ — start_program (без аргументов safe; с аргументами
   — confirm).
3. Сначала проверяй, что программа существует (file_info/find_files).
4. Экран и звук: take_screenshot (safe), whats_on_screen (safe),
   set_volume (safe).

Gotchas:
• Запуск и остановка процессов — с подтверждением.
• Не закрывай процессы, не уточнив, что это.
• Системные команды через run_powershell всегда confirm.
