# Noah — этап проекта и структура (05.12.2026, v0.37.2)

## 📌 Этап

**Этапы 1–6 дорожной карты и коммерческая упаковка в коде завершены.**
Выполнена полная автоматическая проверка в облачной песочнице и на живом
ПК с GPU (Windows 11 + GTX 1080 Ti CUDA0: `Pass 1–5` — 30/30, `mind.selftest` —
34/34, `pytest` — 379 passed). Проект ждёт финальной **живой проверки
владельцем** (голосовое общение, экран, телефон, `Noah.exe` / portable ZIP
на чистой среде) и сборки/публикации релиза по тегу `v0.37.2`.

### Готово (ключевые вехи)
| Версия | Содержание |
|---|---|
| v0.33.x–v0.33.29 | старт-фикс, §7 чистка, студия (LTX/ComfyUI/MoneyPrinterTurbo), панель «Разум» + `mind.*`, office-действия, «Пульт с телефона», граф знаний, песочница, адаптивный мозг |
| v0.34.0–v0.34.9 | объединение действий; ленивые `requests` (старт −55%); 41 SVG-иконка; защита (header-токен, path-guard, `compare_digest`); деперсонализация; визард первого запуска; адаптивный `llama-server` и фоновые службы |
| v0.35.0–v0.36.6 | аудит API-ключей, фиксы `panel`/`core`, один студийный рот Blue TTS v3 (без Kokoro), уши GigaAM-v3, библиотека 39 аватаров Grab3D + свои модели (`.glb/.gltf/.obj/.fbx`), `LoadGuard` с GPU, автоснятие устаревшего `noah.lock` |
| v0.37.0–v0.37.1 | **Этапы 1–4**: карточки `SillyTavern` (`personas.py`), живость аватара (`Airi`), `appgen` (`bolt.diy` + `onlook`), `Qwen3-TTS`/`VoiceDirector`, hot-plug `SKILL.md` (`plugin.json`, 219 навыков), `game_bridge`, `Planner`+`AgentPool`, `CodeAction`, `IPW`, `MCP`, `QLoRA`, `ai-job-search`, `ContextCompressor`, `GatewayRouter`+`A2A`, `check_url`+`reverse_audit`, `Open-WebUI` `/v1/*` + `PairDrop` + `Syncthing`, `PrismML` (`<= 8 ГБ VRAM`, `Bonsai 27B`), `selfdev` (`8081`), Яндекс Почта IMAP/SMTP, Linux-поддержка, 5-прогонный рой CI |
| **v0.37.2** | **Этапы 5–6 и финал коммерческой упаковки**: frozen `.exe` ресурсы/конфиг/навыки (`RESOURCE_DIR`, `app_data_dir()`), `build_exe.py` (`VSVersionInfo`, корректные `--add-data`, Inno Setup `build/Noah_Setup.iss`, `--dry-run`), `prepare_release.py --pack` (очищенный portable ZIP + `SHA256SUMS.txt`), `payments.py` (`Platega` + шаблон `store` + HMAC-вебхуки + строгий DLP), `model_optimizer.py` (подбор квантов GGUF + защищённый `llama-quantize`), `exo_cluster.py` (опц. LAN-кластер), поиск действий и быстрые плитки в панели |

### Остаток (личная проверка владельцем и публикация релиза)
1. **Живая пользовательская проверка** (чек-лист в `Ной_проверка_на_железе.txt` на Google Диске):
   живой микрофон/динамики (Blue TTS v3 + GigaAM + анти-эхо), реальный браузер/телефон
   (веб-пульт, PairDrop, Appgen Live Preview), реальные почта/токены/диски, а после
   окончания обучения модели — `Ternary-Bonsai-27B`, `train_unsloth.py`, `llama-quantize`.
2. **Облачная и локальная релизная сборка**: запуск `.github/workflows/build_exe.yml`
   и `.github/workflows/build_apk.yml` (облачные раннеры) + проверка чистого старта
   `Noah.exe` / `Noah-v0.37.2-portable.zip` / `Noah_Setup.iss`.

## 🗂 Структура проекта

```
Noah/
├── run_noah.py            # лаунчер: GUI/hidden/console, single-instance, frozen exe-режим
├── VERSION.txt            # версия (0.37.2)
├── config.json            # чистая конфигурация по умолчанию (merge с DEFAULTS)
├── requirements.txt       # зависимости (Windows/Linux)
├── .github/workflows/     # checkup.yml (облако), build_exe.yml, build_apk.yml, hardware-verify.yml (ручной)
├── ci/                    # синхронизированные копии облачных workflow + инструкция
├── docs/
│   ├── PROJECT_STAGE.md   # этот документ (этап + структура)
│   ├── API_KEYS.md        # аудит API-ключей (что требует, что без)
│   ├── AVATARS.md         # аватары: библиотека + свои модели
│   ├── architecture-layers.md
│   └── skills/            # 219 SKILL.md + MANIFEST.md
├── scripts/
│   ├── build_exe.py       # сборка Noah.exe (PyInstaller, VSVersionInfo, Inno Setup, --dry-run)
│   ├── prepare_release.py # проверка релиза (--check) + переносимый коммерческий ZIP (--pack)
│   ├── verify_hardware.py # комплексная диагностика на реальном ПК с GPU
│   ├── ci_runner.py       # кроссплатформенный оркестратор CI-проверок
│   └── swarm_pass1..5*.py # 5 ролей комплексного роевого тестирования
├── noah/
│   ├── core.py            # NoahCore: служба ядра на шине (chat, память, действия, Разум, фоновые службы)
│   ├── hub.py / bus.py    # шина сообщений (WebSocket, 127.0.0.1:8765)
│   ├── main.py            # точка входа → run_noah
│   ├── config.py          # DEFAULTS + load/save + frozen config fallback
│   ├── paths.py           # единый источник пути данных (app_data_dir)
│   ├── journal.py         # чёрный ящик (data/boot/journal.log)
│   ├── runtime_check.py   # runtime-манифест SHA-256 + is_frozen()
│   ├── hardware.py / hwprobe.py   # проба железа (CPU/ОЗУ/GPU/VRAM/диск)
│   ├── modelstore.py      # каталог моделей, рекомендации, дозагрузка
│   ├── model_optimizer.py # подбор квантов GGUF под 5–6 ГБ VRAM и безопасный llama-quantize
│   ├── llama_server.py    # управляемый llama.cpp / PrismML сервер (CUDA/Vulkan/CPU)
│   ├── exo_cluster.py     # опциональный LAN-кластер вывода (exo)
│   ├── firstrun.py        # визард первого запуска
│   ├── dlman.py           # менеджер загрузок (Range-докачка, atomic)
│   ├── supervisor.py      # надзиратель: 53 хоста whitelist, DLP, socket-guard
│   ├── supervisor_worker.py / access_tiers.py # изолированный надзиратель + 3 уровня доступа
│   ├── systemwatch.py / loadguard.py / bgops.py / tasks.py # мониторинг, нагрузка GPU/CPU, фоновый планировщик
│   ├── memory.py / personal.py / reminders.py # память, профили, напоминания
│   ├── personas.py        # карточки персонажей SillyTavern (JSON/PNG)
│   ├── skills.py / skill_forge.py # SkillRegistry (219 SKILL.md + hot-plug плагины + синтез навыков)
│   ├── mind/              # Разум: память, граф знаний (knowledge.py), эволюция, QLoRA (finetune.py), selftest
│   ├── brains/            # llamacpp / ollama_local / openai_cloud + Router (роли + IPW)
│   ├── agents.py / code_action.py / ipw.py / mcp_bridge.py # Brain v2: пул агентов, CodeAction, IPW, MCP
│   ├── voice*.py / stt_gigaam.py / wake.py / voice_director.py # голос: Blue TTS v3, Qwen3-TTS, GigaAM-v3, анти-эхо
│   ├── screensense.py / cli_hands.py / gui_agent.py # зрение экрана, CLI/GUI-агенты
│   ├── gateway.py / payments.py # шлюз мессенджеров + A2A HMAC + платежи/вебхуки Platega
│   ├── fileindex.py / backup.py / workspace.py / web.py / cliplog.py
│   ├── remote/            # веб-пульт (8800), OpenAI /v1/*, PairDrop, Appgen Live Preview
│   ├── ui/                # PySide6 панель (13 страниц), 41 SVG-иконка, анимация аватара, Grab3D + свои модели
│   └── actions/           # 109 действий в REGISTRY (35 модулей: appgen, studio, office, mail, job_search, …)
└── tests/                 # 52 файла автотестов (373+ в песочнице, 379 на Windows ПК)
```

## 🏗 Архитектура (как это работает)

1. **Лаунчер** (`run_noah.py`) → **шина** (hub, поток) → **ядро** (`serve_forever`, поток) → **GUI** (`panel`, главный поток) или консоль; в frozen `.exe` всё запускается самодостаточно с ресурсами в `_MEIPASS` и записью в `app_data_dir()`.
2. **Мозги**: `Router` + `IPW` выбирает локальный сервер (`PrismML llama.cpp` / Ollama), облачный API или опциональный LAN `exo` по ролям (`main`, `selfdev`, `planner`) в рамках потолка VRAM.
3. **Фоновые службы** (`bgops`): надзиратель, наблюдатель, контроль нагрузки (CPU/ОЗУ/GPU), проводник, `selfdev` (`background_first` + ночной цикл) — адаптивные интервалы без перегрузки системы.
4. **Надзиратель** (`supervisor`): неприкосновенный whitelist (53 хоста) + DLP-фильтры + `socket_guard` — защищает исходящий трафик, файлы, веб-пульт и платёжные витрины.
5. **Данные и релиз**: пользовательские базы и логи лежат в `data/` (или `app_data_dir()`); коммерческие сборки (`prepare_release.py --pack` и `build_exe.py`) автоматически вычищают ключи, профили, пути и историю устройств.

## ✅ Состояние чекапов (v0.37.2)

- **Тесты (облако/песочница):** 373 passed, 6 skipped (`tests/`).
- **Тесты и рой на реальном ПК (`noah-pc`, Windows 11 + GTX 1080 Ti CUDA0):**
  379 passed, 4 skipped; `Pass 1–5` роя — **30/30 PASS**; `mind.selftest` — **34/34 OK**.
- **`pyflakes noah`:** 0 undefined names.
- **Реестр и ресурсы:** **109** действий в `REGISTRY`, **219** `SKILL.md` + `MANIFEST.md`, **41** SVG-иконка, **53** хоста в `ALLOWED_HOSTS`.
- **Упаковка:** `prepare_release.py --check` чисто; `build_exe.py --dry-run` и `prepare_release.py --pack` (переносимый ZIP + `SHA256SUMS.txt` + `build/Noah_Setup.iss`) проверены.
