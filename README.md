<div align="center">

<img src="assets/readme/hero.svg" alt="Ной (Noah) v1.0 — приватный локальный ИИ-ассистент" width="100%"/>

<p align="center">
  <b>🇷🇺 Русский</b> &nbsp;|&nbsp; <a href="README.en.md">🇬🇧 English</a>
</p>

**ИИ-помощник, который живёт прямо на вашем компьютере — не в чужом облаке.**
Он слышит речь, отвечает живым голосом, говорит на **7 языках**, видит экран, управляет файлами и программами,
помнит ваши проекты и работает даже без интернета — на **Windows**, **Linux** и **Android**.

<br/>

<p align="center">
  <a href="https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-Setup-v1.0.exe">
    <img src="assets/readme/dl_windows.svg" alt="Скачать установщик Noah-Setup-v1.0.exe для Windows" width="275"/>
  </a>
  &nbsp;
  <a href="https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-v1.0-portable.zip">
    <img src="assets/readme/dl_portable.svg" alt="Скачать Portable ZIP" width="275"/>
  </a>
  &nbsp;
  <a href="https://github.com/hanoric11-ops/Noah/releases/download/v1.0/NoahMobile.apk">
    <img src="assets/readme/dl_android.svg" alt="Скачать NoahMobile.apk для Android" width="275"/>
  </a>
</p>

<p align="center">
  <a href="https://github.com/hanoric11-ops/Noah/releases/tag/v1.0">
    <img src="assets/readme/dl_releases.svg" alt="Все файлы релиза v1.0 и SHA256SUMS.txt" width="390"/>
  </a>
</p>

</div>

---

## ⚡ Почему Ной, а не обычный чат в браузере?

Большинство ИИ-сервисов живут на чужих серверах, берут ежемесячную подписку и умеют только писать текст в окне браузера. **Ной работает иначе:**

<div align="center">
  <img src="assets/readme/showcase.svg" alt="Четыре ключевые возможности Ноя" width="100%"/>
</div>

<br/>

| Возможность | Обычный облачный бот | **Ной v1.0 на вашем ПК** |
|---|---|---|
| **Приватность и данные** | Переписка и файлы уходят в облако | **Хранится локально в вашей папке `data/`** + DLP-фильтр |
| **Работа с компьютером** | Только копипаст ответов вручную | **146 встроенных действий:** файлы, офис, экран, ОС, игры, CLI, компаньоны, NeMo Helix |
| **Мультиязычность (i18n)** | Один общий язык без локальной речи | **Полный интерфейс и речь на 7 языках (`RU/EN/DE/FR/ES/UK/KK`)**, привязка к профилю + `Speaches` |
| **Голос и персонаж** | Нет или платная подписка | **Офлайн-речь** (`Blue TTS v3` + `GigaAM-v3` + `Qwen3-TTS`) и **живой 3D/2D-аватар** (`Сфера Ноя Core` / `Astral` + 39 3D-моделей) |
| **Адаптация под железо** | Зависимость от тарифа сервера | **`PrismML llama.cpp` (`CUDA / Vulkan / CPU`)**, `vram_cap_gb`, квантование GGUF |
| **Несколько человек за ПК** | Один общий аккаунт | **Изолированные профили** с уровнями доверия (`owner` / `verified` / `unverified`) |
| **Телефон и удалёнка** | Отдельный чат без доступа к ПК | **`NoahMobile.apk` + веб-пульт + OpenAI API + VPS-релей + Telegram-мост** |
| **Стоимость владения** | Ежемесячная подписка + лимиты | **Бесплатно для личного пользования**, без лимитов сообщений |

---

## 🎯 Полный обзор возможностей Ноя (v1.0)

Ниже перечислены все реальные модули и функции Ноя — кликните на нужный раздел, чтобы раскрыть детали:

<details>
<summary><b>🌍 Мультиязычность (`i18n`) и привязка языка к профилю</b> — 7 языков интерфейса/речи и сервер `Speaches`</summary>

- **7 поддерживаемых языков (`noah/i18n/`):** Русский (`ru`), English (`en`), Deutsch (`de`), Français (`fr`), Español (`es`), Українська (`uk`) и Қазақша (`kk`).
- **Локализация интерфейса (7 языков):** мгновенное переключение языка меню, разделов, кнопок и статусов прямо в настройках.
- **Язык для каждого пользователя:** у каждого профиля своя привязка языка интерфейса, голоса озвучки, речи распознавания и 3D-аватара.
- **Автомаршрутизация STT + `Speaches`:** для русской речи используется локальный `GigaAM-v3`, для других языков — `faster-whisper`, а при подключении OpenAI-совместимого аудиосервера **`Speaches`** (`/v1/audio/speech` и `/v1/audio/transcriptions`) Ной озвучивает и распознаёт речь на иностранных языках с автоматическим фолбэком на встроенные движки.

</details>

<details>
<summary><b>🧠 Локальный мозг, адаптация под железо и мультиагенты</b> — llama.cpp, квантование, роутинг, `Planner` и `MCP`</summary>

- **Мастер первого запуска (`firstrun`) и автопрофиль ПК:** автоматически определяет CPU, ОЗУ, видеокарту и VRAM, подсказывает подходящую GGUF-модель и разворачивает рабочий стек.
- **Встроенный `PrismML llama.cpp` (`CUDA 12.4` / `Vulkan` / `CPU`):** потолок видеопамяти (`vram_cap_gb = 8.0 ГБ`) с автовыгрузкой слоёв в ОЗУ, поддержка сверхплотных моделей **`Ternary-Bonsai-2.5-27B Q2_0`**, собственное квантование моделей через `llama-quantize` (`models_quant_plan` / `models_quantize`), а также `Ollama` и облачные API (`OpenAI`, `Anthropic`, `Gemini`, `DeepSeek`, `Groq`, `OpenRouter`, `Mistral`, `xAI` и любые совместимые эндпоинты).
- **Ролевая маршрутизация и метрики `IPW`:** отдельные модели под роли `chat`, `code`, `appgen`, `studio`, `rag`, `planner`, `guard`, `selfdev`, замеры скорости токенов и бюджета VRAM, а также выделенный порт `8081` для фонового саморазвития без конфликта с основным чатом.
- **Умный контроль нагрузки (`loadguard` + `bgops`):** 3-ресурсная регуляция (CPU + ОЗУ + GPU) удерживает 0–3% нагрузки в простое; при тяжёлой работе в науке/студии/обучении можно включить режим **`unlimited_heavy_mode`**.
- **Мультиагенты и инструменты кода:** DAG-планировщик **`Planner`** и пул 5 ролевых под-агентов (`planner`, `researcher`, `coder`, `reviewer`, `executor`), **`CodeActionExecutor`** (безопасный запуск Python с AST-проверкой), формальный **`MCP`-мост** (`Model Context Protocol`) и опциональный LAN-кластер **`exo`** для объединения нескольких ПК.

</details>

<details>
<summary><b>🎤 Голос, уши и дикция</b> — GigaAM-v3, Blue TTS v3, ударения, клонирование `Qwen3-TTS` и диагностика</summary>

- **Распознавание речи офлайн:** точный **`GigaAM-v3`** (int8) для русского языка и **`faster-whisper`** как многоязычный резерв, активация по кодовому слову («Ной») с автогейном и анти-эхом, а также окно живой проверки тракта **`Noah_VoiceDiag.bat`**.
- **Естественная озвучка (`Blue TTS v3`):** 15 голосов на 44,1 кГц без интернета, автоматическая расстановка русских ударений и буквы `ё` (встроенный словарь + пользовательские правки), нормализация чисел, дат и сокращений (`voice_human`) и фильтр кода перед чтением вслух.
- **Режиссёр речи и `Qwen3-TTS` (`VoiceDirector` + `voice_studio`):** разметка диалогов, пауз и эмоций (`[joy]`, `[calm]`, `[whisper]`), студийный бэкенд `Qwen3-TTS` (клонирование голоса по короткому WAV + `x_vector_only`, 9 дикторов `CustomVoice`, синтез по описанию `VoiceDesign`) и профилировщик задержек речи (`voice.latency_report`).

</details>

<details>
<summary><b>💼 Приложения (`appgen` + `UI/UX Pro Max`), Студия, Офис и Карьера</b> — 15 действий генерации ПО, фильмы, книги и резюме</summary>

- **Генератор приложений (`appgen` — 15 действий + `UI/UX Pro Max`):** 6 шаблонов (`default`, `landing`, `dashboard`, `portfolio`, `tool`, `store` с оплатой **`Platega`** и проверкой HMAC-вебхуков), встроенный локальный движок дизайн-систем **`ui_ux_design` (`UI/UX Pro Max`)** (палитры, шрифты, UX-правила и CSS/DTCG-токены для `design_query`), ветки дизайна (`appgen_branch`), итеративные правки и откат версий `.history/vN`, визуальный DOM/CSS-инспектор и темы, живой раннер с автоисправлением ошибок + превью `/app/<slug>/`.
- **Внутренняя Студия (`studio` — 12 действий):** генерация изображений (`ComfyUI`), видео (`LTX-Video`), роликов и фильмов по сценарию (`MoneyPrinterTurbo`), генерация многоглавных книг с удержанием сюжета (`studio_book`), менеджер локальных движков, пресеты стилей, история и галерея работ.
- **Офисные документы и работа с карьерой:** чтение, создание и редактирование `Word` (`.docx`), `Excel` (`.xlsx`), `PowerPoint` (`.pptx`) и `PDF` с защитой от макросов и zip-бомб (`office_safety.py`), плюс подбор вакансий, генерация резюме/сопроводительных писем и подготовка к собеседованию (`job_search`).
- **Карта архитектуры проектов (`archmap`):** строит граф зависимостей модулей любого репозитория в `SVG` и `PNG`.

</details>

<details>
<summary><b>🖥️ Компьютер, Зрение, Наука, Браузер, Компаньоны и Игры</b> — очистка ПК, Winhance, System Informer, 18 научных пакетов и 402 навыка</summary>

- **Зрение экрана (`screensense` + `vision`):** лёгкий фоновый наблюдатель экрана (<1% CPU, карликовые дельты без отправки наружу) и локальные OCR / VLM по запросу («прочитай ошибку в окне», `screen_events`).
- **Порядок на диске и управление ОС:** мгновенный индексатор файлов (`fileindex`), поиск дубликатов и самых тяжёлых папок, поиск и удаление остатков удалённых программ и временных файлов (`cleanup` — 8 действий), безопасная персонализация Windows/Linux (тема, обои, акцент, панель задач) с автобэкапом реестра и откатом в 1 клик (`os_personalize`, `os_backup`), менеджер системной оптимизации **`Winhance`** (с обязательным автобэкапом перед запуском), инспекция процессов/сети и интеграция **`System Informer`**, трекер буфера обмена (`cliplog`), менеджер загрузок с докачкой (`dlman`) и установка службой/в автозапуск (`install_service`).
- **Автоматизация, агенты ПК и компаньоны:** изолированный headless-браузер (`browser_use`), рабочие потоки **`n8n`**, изолированный кодинг-подрядчик **`Ouroboros`** (строго в песочнице `sandbox/ouroboros_workspaces` на порту `18765`), двусторонний мост карточек/OpenAI `/v1` с **`SillyTavern`**, безопасный запуск консольных утилит без инъекций (`cli_hands`) и экранный **`GUI`-агент** с обязательным подтверждением критичных кликов.
- **Наука, навыки и плагины:** ленивый установщик **18 научных библиотек** (`sci_packages` — биоинформатика, химия, физика/математика, анализ данных, нейронаука), **402 системных навыка `SKILL.md`** (включая `ui-ux-pro-max`, `nemo-helix-*`, бизнес, код, науку, ИТ, дизайн, финансы, быт) и горячая установка сторонних плагинов `plugin.json` без перезапуска.
- **Игры и сейвы (`game_saves` + `game_bridge`):** автопоиск папок сохранений игр на ПК, проверка и резервные ZIP-бэкапы сейвов, а также игровой мост для взаимодействия с поддерживаемыми играми.

</details>

<details>
<summary><b>🧩 Память, Профили и Безопасное саморазвитие</b> — граф знаний, `UpdateRecovery` и SFT/QLoRA</summary>

- **Изоляция профилей и уровни доступа:** каждый пользователь хранит собственные диалоги, факты, привычки, напоминания, проекты и контакты; доступ разделён на `owner` / `verified` / `unverified` + протокол доверия устройств `TOFU`.
- **Умная память (`Memory` + `KnowledgeStore`):** обратный полнотекстовый индекс диалогов, семантический граф знаний (триплеты + экспорт/импорт), фоновая консолидация фактов (`MemoryConsolidator`), сжатие длинного контекста (`ContextCompressor`) и аналитика привычек (`systemwatch`).
- **Саморазвитие `selfdev` под полным контролем:** режим `background_first` на отдельном порту `8081` и опциональный ночной цикл; любой предложенный патч проверяется в изолированном **`EvolutionWorktree`**, попадает в `data/mind/proposals/` с хэшами до/после и применяется только после вашего **ручного diff-ревью** — а система **`UpdateRecovery`** автоматически восстановит рабочее состояние при сбое старта.
- **Дообучение своей модели (`finetune`):** экспорт диалогов в SFT/QLoRA-датасет с предварительной DLP-очисткой секретов, генерация `train_unsloth.py` и запуск обучения.

</details>

<details>
<summary><b>🎭 Графическая панель (22 раздела) и Живой 3D-аватар</b> — Web3D VRM, 39 моделей и карточки персонажей</summary>

- **Панель управления (`PySide6`) из 22 разделов:** *Командный центр, Диалог, Напоминания, Память, Действия (с живым поиском и быстрыми плитками), Настройки, Журнал, Пользователи, Контакты, Навыки, Проекты, Проводник, Внешние модели, Поддержка, Разум, Студия, Приложения, Архитектура, Безопасность, Авто и Офис, Поиск и Агенты, Разум PRO* + 42 линейные SVG-иконки.
- **3D-сцена `Web3D` (`Three.js` + `@pixiv/three-vrm`):** встроенные голографические сферы в стиле J.A.R.V.I.S. (`android` — **Сфера Ноя Core**, `aria-3d` — **Сфера Ария Astral**) с плазменным ядром, 48-полосным эквалайзером речи и 420 частицами; **39** готовых 3D-моделей Grab3D с автоматическим 19-костным риггингом, расслаблением T-позы, жестами и заземлением, 360°-осмотр в предпросмотре и загрузка своих `.vrm`, `.glb`, `.gltf`, `.obj`, `.fbx`.
- **Персонажи (`personas` — 5 действий):** импорт, экспорт, выбор и редактирование карточек характера в форматах `JSON` (V1/V2/V3) и `PNG chara_card`.

</details>

<details>
<summary><b>📱 Веб-пульт, Android APK, VPS-релей и Шлюз общения</b> — PairDrop, Syncthing, Telegram, Почта и A2A</summary>

- **Веб-пульт (порт `8800`) и OpenAI API:** полнофункциональный браузерный интерфейс, совместимый API (`/v1/models`, `/v1/chat/completions`), живое превью сгенерированных приложений (`/app/<slug>/` с `SameSite`-cookie), LAN-обмен файлами (`PairDrop` `/api/share` + передача крупных файлов частями через релей или Telegram), подготовка пакетов синхронизации **`Syncthing`** (`sync_prepare_bundle`), сопряжение с телефоном по QR/токену (`/api/pairing`) и постановка тяжёлых фоновых задач с уведомлением о готовности.
- **Смартфон (`NoahMobile.apk`):** голосовой ввод и TTS прямо на Android, чат, память, напоминания, запрос скриншота с ПК, бэкапы, подтверждение критичных действий и переключение каналов связи (**LAN / VPS-релей / Telegram-мост**).
- **Автономный `VPS-релей` (`relay/noah_relay.py`):** помещается на VPS с 512 МБ RAM, один порт для HTTP + WS-туннеля ПК + WS-клиентов, HMAC-аутентификация и контроль доверенных устройств.
- **Шлюз мессенджеров и почты (`gateway`):** `Telegram` (включая резервный Telegram-мост к ПК), `Discord`, `Gmail`, почта по `IMAP/SMTP` (`Яндекс Почта`, `Mail.ru` с DLP-фильтром исходящих писем), а также подписанный межузловой протокол **`A2A`** с анти-реплей защитой.

</details>

<details>
<summary><b>🛡️ Безопасность, Надзиратель и Аудит кода</b> — `socket_guard`, DLP, песочница и реверс-проверка</summary>

- **Изолированный Надзиратель (`supervisor.py` + `supervisor_worker.py`):** отдельный процесс с очищенным окружением и IPC с HMAC, блокирующий неавторизованные сетевые обращения на уровне сокетов Python (`socket_guard`).
- **Жёсткий белый список доменов:** **86** проверенных хостов `ALLOWED_HOSTS` (редактируется только вручную в графической панели с обязательным журналом аудита) и сканирование самокопий на дисках.
- **DLP-фильтр и защита системы:** перехватывает пароли, токены, API-ключи и банковские карты перед уходом в сеть, письма, вебхуки, бэкапы и обучающие датасеты; запрещает запись в критические каталоги ОС; проверяет токены через `hmac.compare_digest` и блокирует двойной запуск через `noah.lock`.
- **Песочница и комплексный аудит безопасности (`sandbox` + `security_audit` + `code_review`):** изолированное выполнение Python и команд ОС (AST-фильтр + Win32 Job Object / лимиты памяти), проверка скриптов на вредоносность (`AST` + `VirusTotal`), 5-фазный статический аудит кодовых баз, проверка фишинговых URL и IDN-подмен (`check_url` + `urlscan.io`) и статический реверс-аудит бинарников PE/ELF и скриптов без запуска (`reverse_audit`).
- **Интеграция NVIDIA NeMo Helix (`noah/helix/`, 8 действий):**
  - **Guardrails & Jailbreak Detection:** защита входящих сообщений, внешних каналов и вложений от `prompt_injection`, `jailbreak`, Base64/zero-width обфускации и режим оценки `closed-book`.
  - **PII & Secret Shield + Anonymizer:** контекстный сканер утечек (карты с проверкой Луна, `nvapi-`, `sk-`, `ghp_`, `AKIA`, `AIza`, `JWT`, приватные ключи) и обезличивание логов/датасетов.
  - **Compass & Evals / Eval Author:** локальный `TraceRecorder` (`traces.db`), выявление повторяющихся сбоев инструментов и аномалий, генерация eval-кейсов из трейсов и метрики `ExactMatch`, `F1`, `BLEU`, `NumberCheck`, `ToolAcc`, `LLM-Judge`.
  - **Agent Hardener (War-Game):** автоматический red-teaming цикл *Attack → Defend → Validate* по 6 категориям угроз.
  - **Switchyard Routing & Prompt Master (+ GA):** стратегии маршрутизации `capability_router` / `stage_router` / `random_routing`, 9-мерная диагностика/оптимизация промптов и эволюционный `GA Prompt Optimizer` с `Oracle Feedback` + `Safe Synthesizer`.

</details>

---

## 🚀 Быстрый старт за 1 минуту

Выберите свою платформу, чтобы увидеть пошаговую инструкцию:

<details open>
<summary><b>🪟 Windows 10 / 11 (x64) — установщик, Noah.exe или запуск из исходников</b></summary>

**Самый быстрый способ:** запустите графический установщик [`Noah-Setup-v1.0.exe`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-Setup-v1.0.exe) (с выбором папки программы, диска для ИИ-моделей и профиля), либо скачайте автономный [`Noah.exe`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah.exe) / архив [`Noah-v1.0-portable.zip`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/Noah-v1.0-portable.zip).

**После установки не нужно отдельно ставить Python, Ollama или llama.cpp.** При первом запуске Noah автоматически подбирает и загружает локальный движок и ИИ-модель; для этого потребуется подключение к интернету и несколько гигабайт свободного места. Загрузка и подготовка выполняются в фоне. Без интернета локальный ИИ не сможет получить отсутствующие файлы; облачный режим, если выбран, требует интернет и собственный API-ключ. Это не офлайн-установщик: модель не включена в установочный файл.

**Запуск из исходного кода:**
```bat
git clone https://github.com/hanoric11-ops/Noah.git
cd Noah
```
1. При первом старте запустите **`Noah_FixPython.bat`** — развернёт встроенный Python в `runtime/` и поставит пакеты из `requirements.txt`.
2. Выберите удобный режим запуска:
   - **`Noah_GUI.bat`** — графическая панель с 3D-аватаром и треем;
   - **`Noah.bat`** — консольный режим (`python run_noah.py --console`);
   - **`Noah_VoiceDiag.bat`** — тест микрофона, динамиков и голосового тракта;
   - **`Noah_Selftest.bat`** — самопроверка памяти и подсистемы «Разум»;
   - `python run_noah.py --hidden` — тихий старт в системный трей.

</details>

<details>
<summary><b>🐧 Linux (Ubuntu / Debian / Arch / Fedora)</b></summary>

1. Установите системные пакеты:
   - **Ubuntu / Debian:**
     ```bash
     sudo apt update && sudo apt install -y python3 python3-venv python3-pip \
       portaudio19-dev ffmpeg libgl1 libegl1 libxcb-cursor0 libxkbcommon0 \
       libdbus-1-3 xclip wl-clipboard tesseract-ocr tesseract-ocr-rus grim
     ```
   - **Arch Linux:**
     ```bash
     sudo pacman -S --needed python python-pip portaudio ffmpeg \
       xclip wl-clipboard tesseract tesseract-data-rus grim
     ```
   - **Fedora:**
     ```bash
     sudo dnf install -y python3 python3-pip portaudio-devel ffmpeg \
       xclip wl-clipboard tesseract tesseract-langpack-rus grim
     ```
2. Клонируйте репозиторий и настройте виртуальное окружение:
   ```bash
   git clone https://github.com/hanoric11-ops/Noah.git
   cd Noah
   chmod +x *.sh
   ./noah_setup_linux.sh
   ```
3. Запускайте: `./noah_gui.sh` (графический интерфейс, `--hidden` для трея) или `./noah_console.sh` (консоль).

</details>

<details>
<summary><b>📱 Android + Удалённый доступ из любой точки мира (VPS-релей)</b></summary>

1. Установите [`NoahMobile.apk`](https://github.com/hanoric11-ops/Noah/releases/download/v1.0/NoahMobile.apk) на смартфон (Android 7.0+).
2. На компьютере откройте вкладку **«Настройки → Мобильный пульт»** (сервер на порту `8800`) и отсканируйте QR-код / укажите адрес ПК и токен доступа в приложении.
3. Чтобы управлять домашним компьютером через мобильный интернет без белого IP, поднимите лёгкий `relay/noah_relay.py` на любом минимальном VPS по инструкции в [`relay/README.md`](relay/README.md) (или используйте встроенный Telegram-мост).

</details>

<details>
<summary><b>🧩 Документация, ключи API и структура проекта</b></summary>

- **Документация и ключи:** [`docs/API_KEYS.md`](docs/API_KEYS.md) — подключение локальных и облачных моделей, `Speaches`, мессенджеров, почты, `VirusTotal` и `Platega` (пользовательские данные хранятся в `data/` или `NOAH_DATA_DIR`).
- **3D-аватары:** [`docs/AVATARS.md`](docs/AVATARS.md) — загрузка и настройка собственных VRM/GLB/FBX-моделей.
- **Каталог навыков:** [`docs/skills/MANIFEST.md`](docs/skills/MANIFEST.md) — справочник из 402 навыков `SKILL.md`.
- **Архитектура кода:** `noah/` (`core.py`, `companions.py`, `ui_ux.py`, `helix/` — NeMo Helix Guardrails/Compass/Evals/Hardener/Switchyard/Prompt Master, `brains/`, `actions/` — 39 модулей / 166 действий, `i18n/`, `mind/`, `ui/` + `web3d/` + `tooltips.py`, `remote/`, `speaches_client.py`, `supervisor.py` + `supervisor_worker.py`), `android/`, `relay/`, `scripts/`, `tests/`.

</details>

<details>
<summary><b>🌐 Проверенные ссылки моделей (HuggingFace, GitHub, 3D-аватары)</b></summary>

- **HuggingFace (GGUF / Vision / Речь):**
  - Чат и код: [`Qwen/Qwen3-8B-GGUF`](https://huggingface.co/Qwen/Qwen3-8B-GGUF), [`bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF`](https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF), [`Qwen/Qwen3-14B-GGUF`](https://huggingface.co/Qwen/Qwen3-14B-GGUF), [`unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF`](https://huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF), [`Qwen/Qwen2.5-7B-Instruct-GGUF`](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF), [`prism-ml/Ternary-Bonsai-2.5-27B-GGUF`](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF)
  - Зрение (Vision): [`ggml-org/Qwen2.5-VL-3B-Instruct-GGUF`](https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF), [`ggml-org/SmolVLM-500M-Instruct-GGUF`](https://huggingface.co/ggml-org/SmolVLM-500M-Instruct-GGUF)
  - Голос (TTS / STT): [`notmax123/BlueV3-onnx`](https://huggingface.co/notmax123/BlueV3-onnx), [`istupakov/gigaam-v3-onnx`](https://huggingface.co/istupakov/gigaam-v3-onnx), [`Qwen/Qwen3-TTS-12Hz-1.7B-Base`](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base)
  - Зеркало: [`hf-mirror.com`](https://hf-mirror.com)
- **GitHub (движки, код и 3D-коллекции):**
  - Проект Ной: [`hanoric11-ops/Noah`](https://github.com/hanoric11-ops/Noah)
  - Локальный движок: [`PrismML-Eng/llama.cpp`](https://github.com/PrismML-Eng/llama.cpp), [`ggml-org/llama.cpp`](https://github.com/ggml-org/llama.cpp)
  - Web3D и 3D-аватары: [`mrdoob/three.js`](https://github.com/mrdoob/three.js), [`pixiv/three-vrm`](https://github.com/pixiv/three-vrm), [`madjin/vrm-samples`](https://github.com/madjin/vrm-samples), [`khhvmc5g6f-eng/prior-mindset-assets`](https://github.com/khhvmc5g6f-eng/prior-mindset-assets), [`KhronosGroup/glTF-Sample-Assets`](https://github.com/KhronosGroup/glTF-Sample-Assets)
- **3D-каталоги и стандарты:** [`Grab3D.com`](https://grab3d.com), [`VRoid Hub`](https://hub.vroid.com), [`VRM.dev`](https://vrm.dev), [`Poly.pizza`](https://poly.pizza), [`Quaternius`](https://quaternius.com)

</details>

---

<div align="center">

## 💎 Поддержать проект и связаться с автором

Ной создаётся и развивается как независимый проект с открытыми исходниками — бесплатно для личного некоммерческого пользования.
**Ваша поддержка помогает тестировать новые локальные модели, улучшать голос и развивать мобильного компаньона!**

<br/>

<p align="center">
  <a href="https://pay.cloudtips.ru/p/063b57c">
    <img src="assets/readme/btn_cloudtips.svg" alt="Поддержать на CloudTips (карты РФ, СБП)" width="370"/>
  </a>
  &nbsp;&nbsp;
  <a href="https://boosty.to/hanoric1/donate">
    <img src="assets/readme/btn_boosty.svg" alt="Поддержать на Boosty (разовый донат или подписка)" width="370"/>
  </a>
</p>

<p align="center">
  <a href="https://t.me/hanoric1">
    <img src="assets/readme/btn_telegram.svg" alt="Написать в Telegram @hanoric1" width="370"/>
  </a>
  &nbsp;&nbsp;
  <a href="mailto:hanoric11@gmail.com">
    <img src="assets/readme/btn_email.svg" alt="Написать на Email hanoric11@gmail.com" width="370"/>
  </a>
</p>

<p align="center">
  <a href="mailto:hanoric11@gmail.com?subject=Noah%20%E2%80%94%20%D0%BA%D0%BE%D0%BC%D0%BC%D0%B5%D1%80%D1%87%D0%B5%D1%81%D0%BA%D0%B0%D1%8F%20%D0%BB%D0%B8%D1%86%D0%B5%D0%BD%D0%B7%D0%B8%D1%8F">
    <img src="assets/readme/btn_license.svg" alt="Запросить коммерческую лицензию по Email" width="340"/>
  </a>
</p>

</div>

<details>
<summary><b>✨ На что идут донаты и как это помогает развитию Ноя</b></summary>

- **Новые локальные модели и оптимизация скорости:** проверка квантований под массовые видеокарты (4–8 ГБ VRAM) и ускорение работы на CPU.
- **Улучшение голоса, мультиязычности и 3D-аватара:** новые пресеты эмоций, дикции и плавной анимации.
- **Развитие Android-клиента и сборок:** автоматизация тестов, улучшение мобильного пульта и установщика Windows.
- Спасибо каждому, кто поддерживает проект рублём, звездой репозитория или обратной связью!

</details>

<details>
<summary><b>💼 Коммерческая лицензия, внедрение и партнёрство</b></summary>

Для личных, домашних и исследовательских задач **Ной полностью бесплатен** ([`LICENSE`](LICENSE)).
Если вы хотите использовать код или сборки в коммерческих продуктах, SaaS-сервисах, продажах или корпоративном внедрении — напишите для согласования условий:

- 💬 **Быстрый ответ в Telegram:** [открыть чат с `@hanoric1`](https://t.me/hanoric1)
- 📧 **Официальный запрос на почту:** [отправить письмо по лицензии](mailto:hanoric11@gmail.com?subject=Noah%20%E2%80%94%20%D0%BA%D0%BE%D0%BC%D0%BC%D0%B5%D1%80%D1%87%D0%B5%D1%81%D0%BA%D0%B0%D1%8F%20%D0%BB%D0%B8%D1%86%D0%B5%D0%BD%D0%B7%D0%B8%D1%8F)
- 🤝 **Предложения, идеи и баг-репорты:** [написать автору на `hanoric11@gmail.com`](mailto:hanoric11@gmail.com?subject=Noah%20%E2%80%94%20%D0%B8%D0%B4%D0%B5%D1%8F%20%D0%B8%D0%BB%D0%B8%20%D0%BE%D1%82%D0%B7%D1%8B%D0%B2)

</details>

---

## 📄 Лицензия и сторонние компоненты

Проект **Ной (Noah)** распространяется по лицензии **Noah Personal Non-Commercial License** — см. [`LICENSE`](LICENSE):
бесплатно для личного некоммерческого использования, включая право физических лиц изучать и модифицировать исходный код при обязательном сохранении уведомлений и упоминания проекта **Noah** (`@hanoric1`); коммерческое использование, продажа и распространение в коммерческих целях допускаются только с письменного согласия автора.

В состав проекта и опционально загружаемых компонентов входят открытые библиотеки (`Three.js`, `@pixiv/three-vrm`, `PySide6`/Qt, встроенный дистрибутив Python и др.) — полный перечень уведомлений приведён в [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) и [`noah/ui/web3d/vendor/LICENSES.txt`](noah/ui/web3d/vendor/LICENSES.txt).

> **⚠️ Предупреждение:** Ной имеет доступ к файлам, действиям и инструментам ПК. Критические операции требуют вашего подтверждения, а сетевые обращения контролируются белым списком Надзирателя и DLP-фильтром. При запуске тяжёлых локальных моделей только на CPU (без GPU) генерация может занимать продолжительное время.
