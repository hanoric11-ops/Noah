---
name: noah-structure
title: Архитектура и устройство Ноя
description: Знание внутренней структуры Ноя: модули, действия, шина сообщений и хранение данных.
---

1. Структура: noah/ — core.py (ядро), bus.py (шина), brains/ (мозг
     по ролям), actions/ (действия), mind/ (Разум), voice_engine/
     (голос), ui/ (интерфейс), supervisor.py (надзиратель),
     skills.py (навыки), backup.py (бэкапы).
2. Действия (tools) — из реестра noah.actions; вызываются через
   execute(name, args), видны мозгу через get_tools_schema().
3. Данные — в data/ рядом с программой (app_data_dir), базы:
   memory.db, mind/, cliplog, reminders, fileindex.
4. Безопасность — supervisor.py: whitelist хостов, DLP, самокопие;
   жёсткие правила в коде, config.json их не меняет.

Gotchas:
• Не переписывай код саморазвитием — только файлы-предложения.
• Правила безопасности — в supervisor.py, не в config.
• Все чтения и действия — через реестр действий, не напрямую.
