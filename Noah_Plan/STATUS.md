# Текущий статус проекта «Ной»

> Обновлено: 29.11.2026. Полная сверка реального состояния репозитория,
> кода и плана. План — в `NOAH_PLAN.md`. Этот файл — статус на момент сверки.

---

## 📦 Репозиторий

| Параметр | Значение |
|---|---|
| Репозиторий | github.com/hanoric11-ops/Noah |
| Ветка (работа) | `arena/07b37283-noah` |
| Ветка (основная) | `main` |
| Текущая версия | **v0.34.5** |
| Python-файлов | 56 |
| Строок кода (noah/) | ~24 500 |
| Внешние зависимости | requests, websockets, PySide6, sounddevice, numpy, onnxruntime, ruaccent (+ необязательные: faster-whisper, blue-onnx, trimesh, Pillow) |

## 🔄 Последние коммиты (12)

| Коммит | Что |
|---|---|
| `0b006a8` | docs: README приведён в соответствие с новой структурой плана |
| `0220bc2` | docs: план обновлён по сделанному + структура объединена в 2 файла |
| `eb4f45c` | требование №12 — скорость как у Алисы (быстрый путь + кеш ответов) |
| `3491676` | требование №11 — библиотека аватаров + Самурай (Grab3D, CC0) |
| `a3e48a5` | лимит compact-блока в _summarize_history (30 строк) |
| `40bba43` | требование №10 — single instance на всех платформах (lock-файл) |
| `ed7d363` | требование №9 (бэкапы лимит 5), требование №10 (runtime-файлы из git) |
| `19711af` | уведомление о переполнении контекста с рекомендациями |
| `ea380af` | автопродолжение ответа + сжатие контекста для длинных задач |
| `4fa545c` | обрыв ответов — num_predict 512→16384, убраны stop-токены |
| `0d6406a` | аудит: дубликаты, неиспользуемые импорты |
| `230dcdd` | v0.30.8: Blue TTS v3 engine (BlueMouth) + G2P bypass |

## ✅ Сделано по 13 требованиям хозяина

| # | Требование | Статус | Коммит/код |
|---|---|---|---|
| 1 | Внутренняя студия | ✅ Полностью (фото+видео LTX+фильмы MPT+текст+история+стили) | `noah/actions/studio.py` (v0.33.5–0.33.21) |
| 2 | Генератор приложений | ✅ Полностью (web/fullstack/python + запуск в окне процесса) | `noah/actions/appgen.py` (v0.33.6/0.33.14/0.33.23) |
| 3 | Карта архитектуры | ✅ (SVG-карта) | `noah/actions/archmap.py` (v0.33.7) |
| 4 | 165+ навыков | ⏳ Прототип SKILL.md готов | — |
| 5 | Максимальная приватность | ✅ | supervisor.py (IP-whitelist, DLP) |
| 6 | Песочница | ✅ Полностью (запуск + код + файлы + лимит памяти) | `noah/actions/sandbox.py` (v0.33.8/0.33.28) |
| 7 | Работа со всеми файлами | ✅ | actions/files.py |
| 8 | Надзиратель ДО саморазвития | ✅ | supervisor.py + mind подчиняется |
| 9 | Бэкапы (лимит 5) | ✅ | `ed7d363` (MAX_AUTO_KEEP=5) |
| 10 | Single instance | ✅ | `40bba43` (lock-файл) |
| 11 | 3D-аватары + Самурай | ✅ | `3491676` (avatar_lib) |
| 12 | Скорость как у Алисы | ✅ (частично) | `eb4f45c` (быстрый путь + кеш) |
| 13 | Fинальный C++/exe | ⏳ Финальная фаза | llama.cpp под вопросом |

## 📦 Каталог внешних проектов (40)

- ✅ Интегрировать — **15** (12 + 3: open-code-review, n8n, browser-use)
- 🔶 Опции — 12
- 🔍 Наблюдать — 5
- 🔧 Внешние инструменты — 2
- ❌ Не переносить — 5
- ⚠️ Под вопросом — 1 (llama.cpp, для C++-перехода)

## 🛠️ Реализованные модули (код)

- **Голос**: Kokoro-82M TTS (рот), GigaAM-v3 STT (уши), Blue TTS v3,
  Silero, валидатор анти-галлюцинаций, живая пунктуация, числа по-полным,
  ударения, DSP-отделка (voice_dsp.py), живые голоса (voice_human.py)
- **Архитектура**: WebSocket-шина (8765), многопроцессный запуск,
  ядро как служба (`serve_forever`), single instance (lock-файл)
- **Разум (Ouroboros)**: память SQLite, саморазвитие (evolution.py),
  модули по запросу (modules.py), быстрые фразы, самопроверка (34/34)
- **Действия**: system (процессы, PowerShell, громкость), files, web (поиск/погода),
  vision (зрение экрана), reminders, clip, **code_review**, **skills** (гибридный анализ
  кода: AST + VirusTotal + open-code-review-вердикт), **n8n** (рабочие
  потоки: список/запуск/выполнения), **browser_use** (интернет/поиск в
  отдельном headless-браузере, без личного браузера и без беспокойства)
- **Память и личность**: PersonalStore (профили, предпочтения, контакты,
  проекты), ReminderStore, ClipStore, FileIndex (индекс диска)
- **Бэкапы**: zip-снапшоты с ротацией (лимит 5), ручная загрузка
- **Диагностика**: check_voice.py, Ной_Диагностика.bat, Ной_Разум.bat
- **Оптимизация**: кеш ответов, быстрый путь, адаптивные роли моделей
- **Надзиратель**: supervisor.py — IP-whitelist, DLP-фильтры, самокопие,
  мониторинг процессов
- **Голосовая мастерская**: DSP-профили, EN-гибриды, experimental_voices

## 🔍 Аудит (24.11.2026)

**5 критических ошибок — все исправлены:**
1. ✅ Провайдер мозга не совпадает с портом → исправлено на `ollama`
2. ✅ `python -m noah.main` падал → переписан в переходник
3. ✅ Ядро не подключено к шине → `serve_forever` (v0.30.0)
4. ✅ Два источника правды путей → единый `app_data_dir()`
5. ✅ TTS через llama.cpp удалён (нерабочий)

**Автоаудит v0.29.1:** 0 синтаксических ошибок, 11 битых импортов
(необязательные библиотеки), 5 отсутствующих ресурсов (модели/базы —
создаются при запуске), 0 мусора/дубликатов/секретов.

## 🔍 Риск-аудит по 15 замечаниям дипсику (29.11.2026, v0.33.0)

Замечания дипсику сверены со реальным кодом и реализованны:

**🔴 Критические:**
1. ✅ **Предложения саморазвития** — правило применения (только вручную,
   diff-ревью, лог кто/когда/файл/хэш) — в `NOAH_PLAN.md` §1.
2. ✅ **Изоляция надзирателя** — `noah/supervisor_worker.py` (отдельный
   процесс, ограниченная среда); C++-план в NOAH_PLAN.md §2.
3. ✅ **Подпись runtime/** — `noah/runtime_check.py` (SHA-256 манифест,
   проверка при старте); подключён в `run_noah.py`.
4. ✅ **Границы DLP** — честное предупреждение в docstring `supervisor.py`
   и README (защита от случайной утечки, не от целенаправленной).
5. ✅ **Лицензия** — `LICENSE` (MIT, SPDX), в README.

**🟡 Средние:**
6. ✅ **Ретриевл навыков** — гибрид BM25 + эмбеддинги (Ollama), top-K,
   порог, логирование matched-skills в `skills.py`.
7. ✅ **UI whitelist-host** — панель ALLOWED_HOSTS с логированием
   (кто/когда/host) в `panel.py` + `supervisor.py` + `core.py`.
8. ✅ **Предупреждение selfdev-CPU** — в README (qwen2.5-coder:14b на CPU
   = часы; маленькие модели + лимит контекста).
9. ✅ **pytest-набор** — `tests/` (bus auth/timeout, supervisor block/DLP/
   self-copy, code_review clean/suspicious/malicious, single instance,
   backups limit-5/ротация/восстановление/секреты). 14 тестов ✅.
10. ✅ **Переписано предупреждение** — вместо «неограниченные возможности»:
    широкие возможности при строгом надзоре, пользователь может остановить
    Ной в любой момент.

**🟢 Низкие:**
11. ✅ **Модель угроз** — раздел в NOAH_PLAN.md (активы, actors, векторы,
    границы доверия, что НЕ защищает).
12. ✅ **Критерии приёмки фаз 5–6** — в NOAH_PLAN.md (Страж блокирует
    неразрешённый host; предложения не применяются без diff-ревью).
13. ✅ **Токен-аутентификация шины** — `hub.py` (token из `data/noah.token`
    600) + `bus.py` (auth-сообщение при подключении).
14. ✅ **Office/PDF-лимиты** — `noah/office_safety.py` (макросы не
    выполняются, zip-bomb, path traversal) + docs.
15. ✅ **Секреты в бэкапах** — `backup.py` (`_sanitize_config`: ключевые
    значения → «»); проверено в pytest.

## 🛡️ Штурм безопасности (29.11.2026, v0.33.1)

После чек-апа найдены и исправлены векторы утечки/взлома:

**Найдено и исправлено:**
1. **Реальное принуждение сети (socket-guard)** — раньше страж только
   *логировал* нарушения через psutil; теперь `install_socket_guard()`
   патчит `socket.socket.connect` и **физически блокирует** соединения к
   IP вне whitelist (OSError до отправки данных). Локальные host и whitelist
   пропускаются. Guard ставится при старте стража (TaskManager → supervisor).
2. **DLP-принуждение в пути отправки** — `inspect_outgoing_text` был определён,
   но НИКОГДА не вызывался. Теперь guard-обёртка в `web.py`/`browser_use.py`
   проверяет текст перед каждым внешним запросом: карты/секреты в
   web_search/get_weather/browser_search НЕ уходят наружу.
3. **Критический баг запуска** — `voice_engine.py` импортировал
   `faster_whisper`/`numpy` без try/except, а `panel.py` импортирует его
   eagerly → при отсутствии опциональных зависимостей **панель не запускалась**.
   Обернуто в graceful degradation (ENGINE=None).
4. **Баг §7** — панель отправляла host на верхнем уровне, а ядро читало из
   `content` → host терялся. Исправлено (поддержка обоих форматов).

**Проверено безопасно:**
- Токен-аутентификация шины (§13): без токена отклоняется, с токеном —
  соединение сохраняется.
- SQL: 134 параметризованных запроса, инъекций не обнаружено.
- Жёстко закодированных секретов нет; токен в `data/` (gitignored).
- browser_use/n8n используют локальные адреса по умолчанию (SSRF-риск миним).
- Файловые действия опасного типа покрыты confirm-гейтами.

**Тесты:** 18/18 (добавлен `tests/test_security_guards.py`: socket-guard
блок/пропуск, DLP-принуждение, whitelist-разрешение).

## 🔌 Ядро подключается к шине (29.11.2026, v0.33.3)

**Аудит п.1.3.** Раньше `NoahCore.start()` только сообщал порт, а шину
обрабатывал только `serve_forever` — при запуске через `start()`
`handle_message()` не вызывался. Внедрён самоподключение:

- **Критическое исправление `noah/hub.py`** — добавлен недостающий
  `import json`. auth-проверка падала `NameError`, который молча поглощался
  `except`: хаб **никогда** не авторизовал клиентов и не разсылал сообщения.
  Это объясняет «мертвую» шину. Исправлено и проверено.
- **`noah/core.py`**: `start()` создаёт `BusClient` (origin `core`),
  стартует его, запускает фоновый `_serve_loop` (сообщения шины →
  `_process_bus_message` → ответы) + 30-секундный анонс `core.info`.
- `stop()` корректно останавливает связь с шиной (`_bus.stop()`).

**Проверка:** ядро подключается к шине, получает `chat.user`, отвечает
(`chat.status` + `chat.assistant`) — полный цикл ядро↔шина работает.

**Тесты:** 23/23.

## 💬 Интеграции Telegram/Discord/Gmail (29.11.2026, v0.33.4)

Фаза 8 плана: интеграции обмена сообщениями. Три новомодульные
интеграции в `noah/actions/` по единому паттерну (реестр действий,
уровни риска safe/confirm, DLP-страж):

- **Telegram** (`noah/actions/telegram.py`): `telegram_status` (getMe),
  `telegram_get_updates` (polling), `telegram_send_message` (confirm).
- **Discord** (`noah/actions/discord.py`): `discord_status` (`/users/@me`),
  `discord_get_messages` (чтение), `discord_send_message` (confirm).
- **Gmail** (`noah/actions/gmail.py`): `gmail_status`, `gmail_list_messages`
  (чтение входящих), `gmail_send_message` (confirm). Gmail требует OAuth —
  токен через `gmail.access_token`/`refresh_token`.
- **Whitelist** (`noah/supervisor.py`): хосты `api.telegram.org`,
  `discord.com`/`api.discord.com`/`api.discordapp.com`,
  `gmail.googleapis.com`, `oauth2.googleapis.com` — socket-guard пропускает.
- Все «отправить» — `confirm` + DLP (секреты не уходят наружу); токены
  маскируют; отсутствие токена — честный пропуск.
- `config.json`: секции `telegram`/`discord`/`gmail`.

**Тесты:** 30/30 (добавлен `tests/test_integrations.py`, 7 тестов).

## 🎬 Внутренняя студия (29.11.2026, v0.33.5)

**Требование №1** — генерация фото/видео/текстов. Студия — фасад над
локальными сервисами генерации. Реализована фото-ветка через ComfyUI:

- **`noah/actions/studio.py`**:
  - `studio_status` (safe) — проверка ComfyUI (`/system_stats`);
  - `studio_generate_image` (confirm) — POST /prompt → polling /history →
    файл; честный пропуск если ComfyUI не запущен;
  - `studio_text` (safe) — через мозг (`handle_message`), честный пропуск
    без мозга;
  - `studio_video` (confirm) — MoneyPrinterTurbo/LTX, планируется.
- `config.json`: секция `studio` (`comfy_url`, `model`, `timeout`).
- ComfyUI — localhost, supervisor пропускает.

**Тесты:** 36/36 (добавлен `tests/test_studio.py`, 6 тестов).

## 🚀 Генератор приложений (29.11.2026, v0.33.6)

**Требование №2** — генерация full-stack приложений из описания на
естественном языке, локально, окно процесса:

- **`noah/actions/appgen.py`**:
  - `appgen_status` (safe) — доступность + папка `<DATA_DIR>/apps`;
  - `appgen_generate` (confirm) — создание приложения по описанию
    (`web` — HTML/CSS/JS прототип, `python` — консольное); slug-sanitize
    (кириллица/латиница), XSS-экранирование, повтор — честный пропуск;
  - `appgen_list` (safe) — список приложений;
  - `appgen_open` (confirm) — запуск приложения (окно процесса: браузер/subprocess).
- Папка `<DATA_DIR>/apps/<slug>/` — пути внутри data, path-traversal защищён.

**Тесты:** 43/43 (добавлен `tests/test_appgen.py`, 7 тестов).

## 🗺️ Карта архитектуры (29.11.2026, v0.33.7)

**Требование №3** — интерактивная карта архитектуры из репозитория,
экспорт SVG/PNG:

- **`noah/actions/archmap.py`**:
  - `archmap_status` (safe) — доступность + число модулей пакета;
  - `archmap_generate` (confirm) — анализ import-графа модулей `noah/` →
    слоистая схема (ядро/действия/разум/интерфейс/навыки) в SVG;
    PNG через опциональный cairosvg.
- Путь вывода `<DATA_DIR>/archmap/` (внутри data, path-traversal защищён).

**Тесты:** 47/47 (добавлен `tests/test_archmap.py`, 4 теста).

## 🧫 Внутренняя песочница (29.11.2026, v0.33.8)

**Требование №6** — песочница («клетка») для отработки файлов и тестирования
ИИ-вывода ДО применения на основном ПК:

- **`noah/actions/sandbox.py`**:
  - `sandbox_status` (safe) — доступность;
  - `sandbox_run` (confirm) — выполнение команды в изолированной временной
    директории: без shell (argv), тайм-аут 20 с, захват stdout/stderr
    (лимит), журнал запусков;
  - `sandbox_list` (safe) — список последних запусков.
- Рабочий каталог — временная директория в `<DATA_DIR>/sandbox/`.

**Тесты:** 52/52 (добавлен `tests/test_sandbox.py`, 5 тестов).

## 🐛 Фикс критического сбоя запуска (29.11.2026, v0.33.9)

Сбой при запуске Ной.exe: `NameError: name 'supervisor_mod' is not defined`
(панель → настройки → whitelist host).

- **`noah/ui/panel.py`**: добавлен импорт `from noah import supervisor as
  supervisor_mod` (раньше использовался без импорта — панель падала).
- **`noah/brains/ollama_local.py`**: фикс бага-кластера автопродолжения в
  потоковом пути — `_no_continue` не был параметром `_post_stream`
  (NameError при обрыве по лимиту токенов) + вызван с несуществующим
  аргументом; теперь `_post_stream` принимает `_no_continue=False`.
- **`noah/hub.py`**: `from pathlib import Path` (аннотация корректна).
- Регрессионный тест `tests/test_no_undefined_names.py` (pyflakes).

**Тесты:** 53/53.

## 🧹 Аналитика и чистка ПК (29.11.2026, v0.33.10)

Фаза 7 плана: слежение за ПК, очистка временных, фоновые задачи.

- **`noah/actions/cleanup.py`**:
  - `cleanup_status` (safe) — здоровье (диск, временные, crash);
  - `cleanup_report` (safe) — что можно очистить (без удаления);
  - `cleanup_temp` (confirm) — удаление устаревших временных файлов
    (только файлы, старше N суток, в known temp, с лимитом);
  - `cleanup_crash` (confirm) — ротация crash-отчётов (лимит).
- Защита: удаление только файлов в известных temp-каталогах, порог возраста,
  лимит, блок не-temp-путей; очистка — confirm.

**Тесты:** 57/57 (добавлен `tests/test_cleanup.py`, 5 тестов).

## 📚 Чистка и валидация навыков (29.11.2026, v0.33.11)

Требование №4 (165+ навыков). Фикс опечаток и валидация 210 навыков
в `docs/skills/`:

- Опечатки с чужими алфавитами исправлены (7 навыков): chemistry-help
  («реакций»), pptx-presentations («Сохранение»), art-style, backup-strategy,
  driving-plan, fitness-plan, layout-design.
- Регрессионный тест `tests/test_skills_valid.py`: frontmatter
  (name=folder, нижний регистр/цифры/дефисы, ≤64; description ≤1024) +
  скан на чужие алфавиты. 210 навыков — 0 проблем.

**Тесты:** 59/59 (2 теста навыков).

## 🎬 Видео-ветка студии (29.11.2026, v0.33.12)

Завершение **требования №1**: видео-генерация через ComfyUI (LTX-Video).

- **`noah/actions/studio.py`**: общая логика `_run_workflow`
  (POST /prompt → polling /history → файл) для фото и видео.
- `studio_video` (confirm) — LTX-Video workflow (`EmptyLTXVLatentVideo` +
  KSampler + `SaveAnimatedWEBP`), параметры frames/width/height; честный
  пропуск без ComfyUI+LTX. MoneyPrinterTurbo — отдельный путь (планируется).

**Тесты:** 61/61.

## 🧠 Панель «Разум» (29.11.2026, v0.33.13)

Разум теперь виден в интерфейсе — вкладка **«Разум»** (🧠) с тремя
разделами:

- **Состояние разума** — факты, размышления, модули, переключатель
  саморазвития и «проверить себя»;
- **Память** — список фактов, добавление, удаление с подтверждением;
- **Идеи** — список, добавление, одобрение / выполнение / отклонение;
- **Модули** — список, запуск с подтверждением, результат.

**Протокол:** `noah/core.py` — `mind.status` / `mind.list` / `mind.action`,
ответы `mind.status` / `mind.list` / `mind.result`. Разум работает как
раньше (голос, фразы в чате), панель — визуально.

**Тесты:** 73/73 (`test_mind_protocol` 7, `test_mind_panel` 5).

## 📦 Full-stack-генератор и код в песочнице (29.11.2026, v0.33.14)

Доработка требований **№2** и **№6**.

- **Генератор приложений** (`noah/actions/appgen.py`): новый тип
  **`fullstack`** — веб-приложение (form + table, HTML/CSS/JS) +
  Python-сервер (`server.py`, без зависимостей): JSON-API
  `/api/items` (GET/POST/DELETE), хранение в data.json.
- **Песочница** (`noah/actions/sandbox.py`): действие **`sandbox_python`**
  (confirm) — запуск Python-кода в клетке (временная директория,
  тайм-аут, захват вывода, журнал).

**Тесты:** 80/80 (fullstack-генерация + живой сервер, песочница-python).

## 📦 Инфраструктура сборки exe (29.11.2026, v0.33.15)

Подготовка финальной фазы **требования №13** (один установочный exe).

- **`scripts/build_exe.py`**: сборка через PyInstaller —
  `--onefile --name Noah run_noah.py`, проверка окружения, hidden-imports,
  ресурсы (навыки/документы/шаблоны), `--clean`, обновление runtime-манифеста
  (`runtime_check.build_manifest`), честный отчёт о сборке.
- **`.gitignore`**: временные артефакты сборки исключены.

**Тесты:** 84/84 (4 теста build-скрипта).

## 📄 Office-действия (29.11.2026, v0.33.16)

Дополнительный модуль плана — работа с офисными файлами из действий:

- **`noah/actions/office.py`**:
  - `office_status` (safe) — доступность библиотек;
  - Word: `office_docx_read` (safe) / `office_docx_create` (confirm);
  - Excel: `office_xlsx_read` (safe) / `office_xlsx_create` (confirm);
  - PowerPoint: `office_pptx_create` (confirm);
  - PDF: `office_pdf_read` (safe, лимит 200 страниц).
- Опциональные библиотеки (python-docx, openpyxl, python-pptx, pypdf):
  при отсутствии — честный пропуск с инструкцией.

**Тесты:** 93/93 (9 тестов office).

## 📱 Пульт с телефона (29.11.2026, v0.33.17)

Интеграция **«пульт с телефона»** (t3code из каталога):

- **`noah/remote/`**: локальный HTTP-пульт (0.0.0.0, без зависимостей):
  - mobile-страница: диалог + список действий + статус;
  - API `/api/status`, `/api/actions`, `/api/chat`, `/api/action`;
  - чат через шины ядра (DLP + надзиратель);
  - confirm-gating действий; токен-аутентификация (data/noah.token);
  - запуск: `python -m noah.remote [--port N]`.
- `noah/core.py`: ответ `chat.assistant`回声 `rid` (пульт сопоставляет).

**Тесты:** 102/102 (9 тестов remote).

## 🧠 Мобильный ассистент (29.11.2026, v0.33.18)

Пульт → полноценный **мобильный ассистент** с общей памятью и
адаптацией под железо:

- **`noah/remote/adaptive.py`**: `device_profile` (телефон/планшет/
  десктоп по UA + ширине) и `UsageTracker` — привычки телефона
  (вопросы, действия) → размышления и факты в Разум.
- **`noah/remote/__init__.py`**: чат с channel=`mobile` (краткий режим),
  адаптация ответа под железо, `/api/hardware`, `/api/memory`
  (общая память), `/api/quick`, `/api/usage` (привычки → общая память);
  mobile-страница: чат-first + голос (Web Speech API) + быстрые команды.
- **`noah/core.py`**: channel в чат → краткий режим;回声 rid.
- **`noah/mind/__init__.py`**: `reflection_add`, `remember_mobile`.

**Суть:** понимание привычек пользователя и на ПК и на телефоне —
общая память, живой ИИ, адаптирующийся под железо.

**Тесты:** 108/108 (15 тестов remote).

## 🖼 История генерации студии (29.11.2026, v0.33.19)

Доработка **требования №1**:

- **`noah/actions/studio.py`**: успешные генерации (фото/видео)
  фиксируются в `data/studio/history.jsonl` (тип, промпт, prompt_id,
  файл, время); новое действие **`studio_history`** (safe) — список
  последних генерации (что и когда создано).

**Тесты:** 111/111 (+3 теста студии).

## 🎨 Пресеты стилей студии (29.11.2026, v0.33.20)

Доработка **требования №1**:

- **`noah/actions/studio.py`**: `data/studio/styles.json` — пресеты
  стиля (`studio_style_save/list/delete`, confirm/safe);
  `studio_generate_image` / `studio_video` принимают `style` —
  suffix к промпту + настройки стиля (общая `_apply_style`).

**Тесты:** 114/114 (+3 теста студии).

## 🎬 Фильмы через MoneyPrinterTurbo (29.11.2026, v0.33.21)

Закрытие **блока требования №1** (студия): фильмы.

- **`noah/actions/studio.py`**: `studio_movie` (confirm) —
  POST /api/v1/video/generate → polling задачи → готовый ролик;
  запись в историю (`kind=фильм`); секция `studio.moneyprinter_url`
  в config.json; `studio_status` показывает ComfyUI + MoneyPrinterTurbo.

**Тесты:** 117/117 (+3 теста студии).

## 🧠 Граф знаний в Разум (29.11.2026, v0.33.22)

Развитие блока «Живой ИИ»: граф знаний.

- **`noah/mind/memory.py`**: таблицы `graph_nodes`/`graph_edges`;
  `graph_add_node`, `graph_link`, `graph_node` (с выходными и входными
  связями), `graph_stats`.
- **`noah/mind/__init__.py`**: действия `graph_link`, `graph_query`,
  `graph_stats` через `mind.*`.

**Тесты:** 119/119 (+2 теста протокола Разума).

## 🚀 Запуск full-stack приложений (29.11.2026, v0.33.23)

Закрытие **блока требования №2**: `appgen_open` запускает
full-stack-приложения через локальный dev-сервер
(`python -m http.server 8000 --directory <app>`) в окне процесса
с адресом http://127.0.0.1:8000. Web/python без изменений.

**Тесты:** 120/120 (+1 тест appgen). **Требование №2 — закрыто
полностью.**

## 🧠 Граф знаний в контексте диалога (29.11.2026, v0.33.24)

Развитие блока «Живой ИИ»: граф знаний участвует в диалоге.

- **`noah/mind/memory.py`**: `graph_context(query)` — сущности из
  запроса + их связи (один блок lock, без вложенного захвата);
- **`noah/mind/__init__.py`**: `context_block` объединяет память и
  релевантный граф знаний для контекста мозга.

**Тесты:** 121/121 (+1 тест протокола Разума).

## 🧠 Адаптивный мозг (29.11.2026, v0.33.25)

Закрытие **блока §6 «Оптимизация модели»**: выбор модели по типу
задачи.

- **`noah/brains/__init__.py`**: `Router.routes` (brains.routes),
  `classify_task` (code/complex/simple), `model_for_task`,
  `route_task` (переключение модели); `info()` отдаёт routes.
- **`noah/actions/brain.py`**: `brain_route` (safe), `brain_info`
  (safe).

**Тесты:** 127/127 (+6 тестов адаптивного мозга). **Блок §6
«Оптимизация модели» — закрыт.**

## 🧠 Адаптивный мозг в чате (29.11.2026, v0.33.26)

Интеграция §6 в диалог: `_do_chat` вызывает `route_task(last_user)`
перед каждым вызовом мозга, если `brains.routes` задан — модель
переключается под задачу. Без routes — без изменений.

**Тесты:** 129/129 (+2 теста чата).

## 🧠 Граф знаний в панели Разум (29.11.2026, v0.33.27)

Подключение графа знаний к интерфейсу.

- **`noah/ui/panel.py`**: блок «Граф знаний» (статистика, поиск
  сущности, кнопки), методы `_mind_graph_stats`/`_mind_graph_find`,
  обработка `graph_stats`/`graph_query` в `mind.result`.

**Тесты:** 130/130 (+1 тест панели).

## 🧪 Песочница завершена (29.11.2026, v0.33.28)

Закрытие **блока требования №6** (песочница «клетка»).

- **`noah/actions/sandbox.py`**: `sandbox_files` (list/write/clean,
  защита от path traversal, динамические уровни риска); лимит
  памяти 512 МБ (RLIMIT_AS) для запусков.

**Тесты:** 132/132 (+2 теста песочницы). **Требование №6 —
закрыто полностью.**

## 🧠 Экспорт графа знаний (29.11.2026, v0.33.29)

Довершение графа знаний: переносимая общая память.

- **`noah/mind/memory.py`**: `graph_export()` (JSON),
  `graph_import(data)` (объединение без дубликатов);
- **`noah/mind/__init__.py`**: действия `graph_export`/`graph_import`
  через `mind.*`.

**Тесты:** 133/133 (+1 тест протокола Разума).

## 🌟 Внедрение 7 пунктов из Sutando (29.11.2026, v0.33.2)

Анализ `sonichi/sutando` (AI Stand: realtime by day, rewriting itself by night)
— аналог Ноя (голос/экран/саморазвитие/интеграции). Внедрено 7 пунктов:

1. **Формальная разбивка архитектуры** — `docs/architecture-layers.md`:
   core/adapters/apps/skills + депенденси-дирекшн. Основа для требования №13
   (C++-переход в один exe).
2. **Workspace queue-протокол** — `noah/workspace.py`: `tasks/` (входящий
   queue, bridge → ядро), `results/` (исходящий), `state/`, `relay/`,
   архивация. Основ для будущих bridges (Telegram/Discord/Gmail).
3. **3-уровневая access-gating** — `noah/access_tiers.py`: owner / verified /
   unverified, TOFU-идентификация, capabilities-мапа, default-deny.
   Подключён tier-DLP в `supervisor.py` (секреты не уходят не-owner).
4. **Multi-layer guard** — `scripts/check_workspace_not_tracked.sh` +
   pre-commit-hook: workspace/data/секреты не коммитятся (gitignore +
   pre-commit = multi-layer).
5. **build_log.md** — `noah/build_log.py`: append-only трекер
   done/in-flight/next; подключён в selfdev-цикл (`noah/tasks.py`).
6. **MANIFEST.md** — `docs/skills/MANIFEST.md`: каталог 210 навыков.
7. **Outbox-доставка** — `noah/workspace.py`: CONFIRMED / NOT_DELIVERED /
   OUTCOME_UNKNOWN + claim/crash-recovery/retry.

**Тесты:** 23/23 (добавлен `tests/test_workspace_access.py`: queue, outbox,
access-tiers, build_log).

## 📌 Живой TODO (сверка 28.11)

**Сейчас (приоритет №1):**
- [ ] **Runtime-проверка на ПК**: compression/auto-continue/overflow,
  Blue TTS v3, voice commands, быстрые ответы, выбор аватару,
  single instance, бэкапы
- [ ] `ollama list` — должна быть `qwen3.5:9b`
- [ ] Свежие `journal.log`, `crash/*.log`, `voice_report.txt`
  (после Ной_Диагностика.bat)

**Далее:**
- [ ] Требование №9 бэкапы ✅ — проверить на ПК
- [ ] Требование №10 single instance ✅ — проверить на ПК
- [ ] Runtime-файлы из git ✅ (`ed7d363`) — подтверждение на ПК

**Ждут хозяина / отложены:**
- [ ] Самурай: скачать модель в Grab3D, установить спрайты, выбрать стиль
- [ ] Ключи API: пользователь вводит в настройках (UI готов);
  VirusTotal API-ключ для анализа кода (опционально)
- [ ] Fинальный C++/exe (после стабилизации); llama.cpp под вопросом

**Структура плана:**
- `NOAH_PLAN.md` — план (принципы, стек, архитектура, фазы, требования,
  каталог 40 проектов, дорожная карта, интеграции + аппендикс)
- `STATUS.md` — текущий статус (этот файл)

## ⚙️ Объединение действий (29.11.2026, v0.34.0) — пункт 1 капы

**Оптимизация количества действий: 80 → 54 (−32%)** без потери функционала.

- `files` (12→1), `system` (6→1), `clipboard` (5→1), `office` (7→1),
  `reminders` (3→1), `n8n` (3→1), `telegram`/`discord`/`gmail` (3→1).
- Все под-действия сохранены; риск-level unchanged (safe/confirm);
  DLP-страж и whitelist надзирателя нетронуты.
- `file_index_search` восстановлен с отсроченной подгрузкой индекса.
- Тесты: 140/140 (+6 новых по унифицированным фасадам).

**Следующий шаг по капе:** пункт 2 (улучшение), 3 (ускорение), 4 (минимизация
нагрузки), 5 (UI/иконки 2026), 6 (сверка безопасности), 7 (деперсонализация).

## ⚡ Ускорение старта (29.11.2026, v0.34.1) — пункты 3/4 капы

**Ленивые импорты `requests`** через proxy-обёртку во всех сетевых
модулях: web, n8n, browser_use, studio, telegram, discord, gmail,
brains (llamacpp, ollama_local, openai_cloud), UI (panel.py).

- Старт `noah.core`: **195 → ~86 мс (−55%)**.
- Функциональность и безопасность не тронуты; тесты 141/141.

## 🎨 Новые иконки UI (29.11.2026, v0.34.2) — пункт 5 капы

**Интуитивный 2026-й интерфейс**: линейные SVG-иконки (открытые
MIT-источники Lucide/Feather, style 2026) вместо эмодзи. Встроены в
приложение — без внешних ресурсов.

- `noah/ui/icons.py`: 41 SVG-иконка + рендер в Qt (QSvgRenderer);
- `noah/ui/panel.py`: навигация, быстрые действия, стат-карты,
  списки; новые стили чипов с hover-эффектами;
- Тесты 143/143.

## 🔒 Сверка защиты (29.11.2026, v0.34.3) — пункт 6 капы

- Токен remote-ассистента → header X-Noah-Token (из URL, где читался
  из логов/истории браузера);
- `_is_forbidden_write` в files.py: блокировка writes/deletes в
  системные области (защита от prompt-инженга);
- `-ExecutionPolicy Bypass` удалён из run_powershell;
- ya.ru-fallback → about:blank (деперсонализация);
- whitelist supervisor (localhost + cloud-мозги + интеграции) — OK;
- шина (hub.py) — token-auth первых сообщений, токен в data/noah.token
  (права 600), OK.

Тесты: 144/144.

## 🔒 compare_digest (29.11.2026, v0.34.4) — пункт 6

Сравнение токенов (remote-сервер + шина) через `hmac.compare_digest` —
защита от timing-attack. Тесты 145/145.

## 🧑‍💻 Деперсонализация → коммерческий продукт (29.11.2026, v0.34.5) — пункт 7

- User-facing «хозяин» → «пользователь» (prompts/panel/README);
- downloads.json/hwprobe.json (runtime-следы ПК) исключены из git;
- примеры визитатора и комментарии с личными именами очищены;
- config.json обобщён (без ключей, без user_name/user_city).

Тесты: 145/145.
