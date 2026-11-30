# Noah — этап проекта и структура (30.11.2026, v0.36.3)

## 📌 Этап

**Финальная фаза коммерциализации и стойкости.** Все требования
пользователя (1–13) и клиповая капа 29.11.2026 реализованы. Проект
находится в состоянии: **функционально закончен, ждёт финальной
runtime-проверки и exe-сборки на ПК**.

### Готово (ключевые вехи)
| Версия | Содержание |
|---|---|
| v0.33.x–v0.33.29 | старт-фикс, §7 чистка, 210 SKILL.md, студия (LTX/ComfyUI), панель «Разум» + bus-протокол `mind.*`, office-действия, «Пульт с телефона», «Мобильный ассистент», видео MoneyPrinterTurbo, граф знаний, песочница, адаптивный мозг |
| v0.34.0–v0.34.8 | объединение действий 80→54; ленивые requests (старт −55%); 2026-ые SVG-иконки; защита (header-токен, path-guard, ExecutionPolicy, compare_digest); деперсонализация → коммерческий продукт; финальная валидация 210 навыков; exe-инфраструктура (runtime_check, prepare_release, версионная метка + целостность) |
| v0.34.9 | standalone exe: визард первого запуска, авто-модель без Ollama (llama.cpp внутри программы), адаптивные фоновые службы |
| v0.35.0 | чекап: аудит API-ключей, упрощение настроек, исправление 47 дубликатов в `_RU_KEYWORDS` и багов panel/core |
| v0.36.1 | панель открывается снова (Q pixmap.fill(QByteArray) убран) + тихая шина + честный FixPython |
| v0.36.3 | 4-пунктная поставка: этап/структура, **свои модели аватаров**, whitelist-исключения для всех ссылок проекта, полный чекап |

### Остаток (требует ПК с живым железом)
1. **Runtime-проверка**: compression/auto-continue/overflow, Blue TTS v3,
   voice commands, быстрые ответы, выбор аватару, single instance, бэкапы.
2. **Финальная exe-сборка**: PyInstaller + bundled llama-server,
   проверка запуска Noah.exe на другом железе.
3. **Финальная упаковка коммерческого продукта**: релиз-сборка +
   сверка `prepare_release.py`.

## 🗂 Структура проекта

```
Noah/
├── run_noah.py            # лаунчер: graphical/hidden/console, single-instance,
│                          #   очистка зомби-экземпляра, one-process exe-режим
├── VERSION.txt            # версия (одна строка)
├── config.json            # пользовательская конфигурация (merge с DEFAULTS)
├── requirements.txt       # зависимости
├── docs/
│   ├── PROJECT_STAGE.md   # этот документ (этап + структура)
│   ├── API_KEYS.md        # аудит API-ключей (что требует, что без)
│   ├── AVATARS.md         # аватары: библиотека + свои модели
│   ├── architecture-layers.md
│   └── skills/            # 210 SKILL.md + MANIFEST.md
├── scripts/
│   ├── build_exe.py       # сборка Noah.exe (PyInstaller, версионная метка,
│   │                      #   bundlng llama-server, целостность)
│   └── prepare_release.py # подготовка релиза (следы, сводка, манифEST)
├── noah/
│   ├── core.py            # NoahCore: служба ядра на шине (chat, память,
│   │                      #   действия, Разум, фоновые службы)
│   ├── hub.py / bus.py    # шина сообщений (WebSocket, локальная)
│   ├── main.py            # точка входа → run_noah
│   ├── config.py          # DEFAULTS + load/save
│   ├── paths.py           # единый источник пути данных
│   ├── journal.py         # чёрный ящик (data/boot/journal.log)
│   ├── runtime_check.py   # runtime-манифест + is_frozen() (exe)
│   ├── hardware.py / hwprobe.py   # проба железа (CPU/ОЗУ/GPU/VRAM/диск)
│   ├── modelstore.py      # каталог моделей, рекомендации, установка
│   ├── llama_server.py    # управляемый llama.cpp сервер (без Ollama)
│   ├── firstrun.py        # визард первого запуска
│   ├── dlman.py           # менеджер загрузок (прогресс, журнал, atomic)
│   ├── supervisor.py      # надзиратель: DLP, whitelist, socket-guard
│   ├── supervisor_worker.py  # изолированный runner
│   ├── systemwatch.py     # системный наблюдатель
│   ├── loadguard.py       # контроль нагрузки процесса
│   ├── bgops.py           # координатор фоновых служб (адаптивные интервалы)
│   ├── tasks.py           # TaskManager (надзиратель, наблюдатель, selfdev)
│   ├── memory.py / personal.py / reminders.py  # память, профили, напоминания
│   ├── skills.py          # SkillRegistry: 210 SKILL.md + русские триггеры
│   ├── mind/              # Разум: память, саморазвитие (evolution), модули
│   ├── voice*.py / stt_gigaam.py / wake.py     # голос: рот, уши, будилка
│   ├── speech_synthesis.py / voice_engine.py   # движки речи (Kokoro, Blue TTS)
│   ├── screensense.py     # зрение (снимки экрана)
│   ├── fileindex.py       # проводник (индекс файлов)
│   ├── backup.py          # бэкапы при обновлении
│   ├── workspace.py       # outbox-доставка задач
│   ├── web.py             # поиск (DuckDuckGo/Bing), погода (Open-Meteo)
│   ├── cliplog.py         # буфер обмена
│   ├── build_log.py       # трекер саморазвития
│   ├── remote/            # пульт с телефона (RemoteServer, mobile-страница)
│   ├── brains/            # llamacpp / ollama_local / openai_cloud + Router
│   ├── ui/                # panel.py (GUI), icons.py (SVG), avatar_lib.py
│   │                      #   (библиотека + свои модели), render_sprites.py
│   └── actions/           # действия: brain, models, avatar, studio,
│                          #   office, web, files, system, reminders, sandbox,
│                          #   appgen, archmap, n8n, browser_use, telegram,
│                          #   discord, gmail, code_review, vision, clip...
└── tests/                 # тесты: функционал, безопасность,
                           #   валидация навыков, whitelist, чекап
```

## 🏗 Архитектура (как это работает)

1. **Лаунчер** (`run_noah.py`) → **шина** (hub, поток) → **ядро**
   (`serve_forever`, поток) → **GUI** (panel, главный поток) или консоль.
   exe-режим — всё в одном процессе.
2. **Мозги**: `Router` выбирает локальный (llama.cpp внутри программы /
   Ollama) или облачный (Groq/OpenRouter/GLM) по `route_mode` и ролям;
   маркет-модель — визард первого запуска ставит модель по железу.
3. **Фоновые службы** (`bgops`): надзиратель, наблюдатель, контроль
   нагрузки, проводник, саморазвитие — даемные потоки с адаптивными
   интервалами (в простое 0–3%, при запросе — интенсивно).
4. **Надзиратель** (`supervisor`): неприкосновенный whitelist хостов +
   DLP-фильтры + socket-guard — правила в коде, из конфига не меняются.
5. **Данные**: все большие файлы в `data/` (модели, речь, аватары);
   базы в `data/` рядом с программой; журнал в `data/boot/`.

## ✅ Состояние чекапов (v0.36.3)

- **Тесты:** 212+ (включая whitelist, навыки, модели, аватары, bgops).
- **pyflakes:** чист (остались только intentional availability-probes).
- **210 SKILL.md:** валидны, MANIFEST консистентен.
- **67 действий** в REGISTRY: все с уровнями риска (safe/confirm).
- **Whitelist:** все хосты проекта в исключении (для полноценной работы).
- **Аватары:** библиотека (android, samuray) + свои модели (файл/папка).
