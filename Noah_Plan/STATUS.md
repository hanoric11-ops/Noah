# Текущий статус проекта «Ной»

> Обновлено: 05.12.2026 (v0.37.2 — Этапы 5–6 и финал коммерческой упаковки:
> frozen `.exe` ресурсы/конфиг/навыки, `build_exe.py` (`VSVersionInfo`, Inno Setup, `--dry-run`),
> `prepare_release.py --pack`, Platega-витрины/вебхуки, Model-Optimizer GGUF, опциональный LAN `exo`,
> фильтр действий и быстрые плитки в панели;
> до этого 03.12.2026 — v0.37.1 и v0.37.0).
> Полная сверка реального состояния репозитория, кода и плана.
> План — в `NOAH_PLAN.md`. Этот файл — статус на момент сверки.

## 📦 v0.37.2 — Этапы 5–6, frozen EXE и коммерческий релиз (05.12.2026)

1. **Frozen `.exe` и переносимая сборка (`noah/__init__.py`, `noah/config.py`, `noah/skills.py`)**:
   - Разделены `BASE_DIR` (каталог `Noah.exe` в frozen-режиме), `RESOURCE_DIR` (`_MEIPASS`) и безопасный fallback `LOG_DIR` в `DATA_DIR/logs` при read-only установке;
   - `config.py` читает встроенный очищенный `config.default.json` и безопасно сохраняет в `app_data_dir()` при невозможности записи рядом с `.exe`;
   - `SkillRegistry` подключает встроенные `docs/skills/` из `RESOURCE_DIR`, чтобы `Noah.exe` видел все 219 системных навыков.
2. **Сборка `Noah.exe` и инсталлятор (`scripts/build_exe.py`, `scripts/prepare_release.py`, `ci/build_exe.yml`)**:
   - Исправлены `--add-data` пути ресурсов (`docs/skills`, `docs/assets`, `noah/templates`, `assets` сохраняют структуру), корректный Windows `VSVersionInfo(...)`, `--windowed`, `--icon Noah.ico`, очищенный `config.default.json`, `--dry-run` и генерация Inno Setup скрипта `build/Noah_Setup.iss`;
   - `prepare_release.py --pack` собирает чистый коммерческий portable-ZIP без секретов/профилей + `SHA256SUMS.txt`.
3. **Этапы 5–6 функционал (`noah/payments.py`, `noah/model_optimizer.py`, `noah/exo_cluster.py`)**:
   - `noah/payments.py` + `appgen_payment_snippet` + шаблон `store`: заказы и XSS-безопасный блок оплаты `Platega` (`platega.com` в `ALLOWED_HOSTS`), константная проверка HMAC-SHA256 вебхука;
   - `noah/model_optimizer.py` + `models_quant_plan` / `models_quantize`: расчёт квантов GGUF (`Q2_K`..`Q8_0`) под бюджет 5–6 ГБ VRAM и защищённый запуск `llama-quantize`;
   - `noah/exo_cluster.py` + `exo_status` / `exo_dispatch`: опциональный LAN-кластер вывода (`127.0.0.1:52415`/private LAN/whitelist) с DLP-проверкой;
   - `noah/ui/panel.py`: фильтр списка действий (`actions_filter`), быстрые плитки «Вакансии» и «Здоровье ПК».

## 🚀 v0.37.1 — шаги 1–3 дорожной карты выполнены (03.12.2026)

1. **Шаг 1 (№30 SillyTavern) — завершён (`noah/core.py`, `noah/ui/panel.py`)**:
   - Врезка `persona_block` напрямую в системный промпт `NoahCore` (без дублирования, если `mind` уже подмешал блок) для доверенных каналов (`tier != "unverified"`);
   - Отключение `_quick_reply` и изоляция `cache_key` при активной личности;
   - Шинные команды `persona.list` / `persona.set` / `persona.off` / `persona.import` / `persona.delete` (изменения доступны только владельцу, очищают `_answer_cache`);
   - Выбор личности в настройках панели (`cmb_persona`, `btn_persona_import`, `btn_persona_off`) с синхронизацией по шине.
2. **Шаг 2 (№29 Airi) — живость аватара (`noah/ui/avatar.py`, `noah/ui/panel.py`)**:
   - Состояние `"listening"` и палитра, естественное моргание (включая двойное), микросаккады взгляда, плавный наклон головы;
   - Синхронизация с речью (`set_speaking()`, `voice_mouth_busy`, 5-полосный речевой эквалайзер и свечение в `Avatar`), временные микроэмоции (`neutral`, `happy`, `curious`, `focused`, `alert`) и `animation_snapshot()`.
3. **Шаг 3 (№42 bolt.diy + №43 onlook) — генератор приложений (`noah/actions/appgen.py`)**:
   - Шаблоны web-прототипов (`default`, `landing`, `dashboard`, `portfolio`, `tool`) на CSS-переменных;
   - Итеративный цикл `bolt.diy`: автоматические снапшоты `.history/v1..vN`, `appgen_files`, `appgen_iterate` (`find/replace` или `content` с AST-проверкой `.py` до записи и защитой пути), `appgen_rollback`;
   - Визуальный инспектор и дизайнер `onlook`: `appgen_inspect` (DOM-разбор `index.html` + CSS-токены) и `appgen_style` (темы `dark`/`light`/`ocean`/`emerald`/`sunset`, `--btn-fg` контраст кнопок, CSS-переменные, XSS-безопасная правка текста элемента), свободный подбор порта `appgen_open`.
4. **Шаг 5 (№41 Qwen3-TTS) — мост `qwentts.cpp` и решётка синтезаторов (`noah/voice_director.py`, `noah/actions/voice_studio.py`)**:
   - Офлайн-поддержка нативного бинарника `qwentts-cli` + `.gguf` весов рядом с пакетом `qwen_tts` с контролем VRAM ≤ 5.5 ГБ и честным фолбэком на Blue TTS v3; добавлено под-действие `voice_studio(action="synthesizers")`.
5. **Шаг 6 (OpenJarvis / Hermes) — hot-plug навыков и плагинов (`noah/skills.py`, `noah/actions/skill_forge.py`, `noah/core.py`)**:
   - Автоматическое отслеживание mtime без перезапуска, манифесты `plugin.json` (пакеты навыков и доп. ключевые слова), сохранение состояния вкл/выкл (`skills_plugins_state.json`), установка с проверкой надзирателя (`install_plugin`) и шинные команды `skills.plugins`/`skills.reload`/`skills.toggle`/`skills.install`/`skills.uninstall`.
6. **Шаг 7 (№29 Airi игровой мост) — `noah/game_bridge.py`, `noah/actions/game_bridge.py`, `noah/core.py`**:
   - Действия `game_status`/`game_connect`/`game_command`/`game_disconnect` + шина `game.*` (ограничение хоста до `127.0.0.1`/whitelist, фиксированный словарь команд, DLP-проверка реплик).
7. **Безопасность Этапа 5 (`noah/actions/security_audit.py`) и Веб-компаньон (`noah/remote/__init__.py`)**:
   - `check_url` (IDN/омоглифы, `@`-спуфинг, двойные расширения, опц. доменный запрос в `urlscan.io` без утечки query-секретов) и `reverse_audit` (статический PE/ELF/энтропия/строки/скрипты без запуска файла);
   - В веб-пульте `remote` добавлены вкладка «Студия (Appgen Live Preview)» с cookie-доступом `/app/<slug>/...`, переключение личностей SillyTavern и визуальное выравнивание + Pillow-PNG фолбэк в `archmap.py`.

## 🎭 v0.37.0 — шаг 1 дорожной карты: карточки персонажей (03.12.2026)

Решение хозяина 01.12 («продолжить с учётом отправленных проектов»)
начато исполнением. Референс №30 SillyTavern — реализовано начало шага 1:

- **`noah/personas.py`** — карточки персонажей: импорт JSON (V1 плоский,
  V2/V3 с обёрткой `data`) и PNG-карточек (чанк tEXt «chara»/«ccv3»,
  base64, чистый stdlib без Pillow); хранилище `data/personas/<slug>.json`
  + `_active.json`; честные лимиты полей (описание ≤ 4000 знаков); НИ ОДИН
  текст карточки не выполняется — только контекст мозгу (как тело навыка);
- **Действия** (tools мозга): `persona_list` / `persona_set` / `persona_off`
  (safe), `persona_import` / `persona_delete` (confirm) — выбор личности
  голосом/чатом;
- **Контекст диалога** (`noah/mind/__init__.py::context_block`): блок
  активной личности подмешивается к памяти и графу знаний; карточки нет —
  блок контекста не меняется ни на символ. Правило честности: русский
  язык, правила безопасности и действия — по основному промпту, карточка
  их НЕ отменяет (написано в самом блоке);
- **Тесты:** `tests/test_personas.py` — 13 (импорт всех форматов, отказы,
  лимиты, slug-кириллица, блок fast/full, реестр действий); PNG-чанк
  собирается в тесте без Pillow;
- **Аудит-продолжение:** `Noah_Plan/AUDIT.md` — таблица «заявление →
  подтверждение кодом → отклонение» по дочитанным модулям (access_tiers,
  memory, supervisor, appgen, stt_gigaam, skills, speech_synthesis, hub,
  mind, ui/avatar*). Итог: критических ложных заявлений нет; 1 нюанс —
  whitelist надзирателя можно расширять из config
  (`security.allowed_hosts_extra`, v0.33, с логированием; сузить из
  конфига нельзя).

**Следующий подшаг:** выбор личности в панели (точечный патч panel.py)
и врезка блока личности в системный промпт ядра; далее — шаг 2 v0.37
(живость аватара, №29 Airi).

**Коммиты v0.37.0:** `9705b2e` (personas + версии), `d314c89` (реестр
действий), `8ba941c1` (Разум-контекст), `82006ec` (тесты + AUDIT.md).

## 📌 Текущее состояние (29.11.2026, v0.34.5)

**Версия:** v0.34.7 · **Тесты:** 148/148 · **Действий в REGISTRY:** 54

**Капа 29.11.2026 (7 пунктов) — ВСЕ ВЫПОЛНЕНЫ.** Плюс завершено требование №4 (финал валидации навыков, v0.34.6).

1. ✅ **Объединение действий** (v0.34.0): 80 → 54 действия. Фасады
   `files`/`system`/`clipboard`/`office`/`reminders`/`n8n`/`telegram`/
   `discord`/`gmail` — без потери функционала.
2. ✅ **Улучшения** (v0.34.0–v0.34.5): в рамках всех пунктов.
3. ✅ **Ускорение всех разделов** (v0.34.1): ленивые импорты `requests`
   через proxy; старт `noah.core` 195 → ~86 мс (−55%).
4. ✅ **Минимизация нагрузки** (v0.34.1): ленивый старт + фоновый индекс
   с паузами (мягкая нагрузка на CPU/IO).
5. ✅ **Новые 2026-ые иконки + интерактивный UI** (v0.34.2): 41 встроенная
   SVG-иконка (линейный стиль, Lucide/Feather, MIT); навигация, быстрые
   действия, стат-карты, списки; hover-эффекты.
6. ✅ **Сверка защиты** (v0.34.3–v0.34.4): токен remote → header
   `X-Noah-Token`; guard системных путей `_is_forbidden_write`;
   `-ExecutionPolicy Bypass` удалён; ya.ru → about:blank;
   `hmac.compare_digest` для токенов (remote + шина).
7. ✅ **Деперсонализация → коммерческий продукт** (v0.34.5): user-facing
   «хозяин» → «пользователь»; runtime-следы исключены из git; примеры
   и комментарии с личными именами очищены.

**Точка остановки:** капа выполнена полностью. Рабочее дерево чистое,
всё пушится в `arena/07b37283-noah`.

**Что требует доработки (оставшееся):**

| Задача | Приоритет | Причина / что нужно |
|---|---|---|
| Runtime-проверка на ПК | 🔴 низкий (требует живое железо) | compression/auto-continue/overflow, Blue TTS v3, voice commands, быстрые ответы, выбор аватару, single instance, бэкапы — проверить на реальном ПК |
| Требование №4 — 165+ навыков | ✅ ЗАВЕРШЕНО (v0.34.6) | 210 SKILL.md валидны; MANIFEST.md консистентен; list_skills работает |
| Требование №13 — C++/exe | ✅ `Noah.exe` + Inno Setup + Portable ZIP (`v0.37.2`) | `scripts/build_exe.py`, `prepare_release.py`, `ci/build_exe.yml` (нативный C++-перенос — финальный резерв) |
| Финал коммерческого продукта | ✅ Упаковка без личных следов и токенов (`v0.37.2`) | `prepare_release.py --pack` (`sanitize_commercial_config`), ждёт живой проверки чистой среды на ПК |

---

## 📦 Репозиторий

| Параметр | Значение |
|---|---|
| Репозиторий | github.com/hanoric11-ops/Noah |
| Ветка (работа) | `arena/3cf795d2-noah` / `main` |
| Ветка (основная) | `main` |
| Текущая версия | **v0.37.2** |
| Python-файлов (`noah/`) | 118 |
| Строк кода (`noah/`) | ~53 450 |
| Действий / Навыков / Иконок / Хостов | 109 действий · 219 `SKILL.md` · 41 SVG · 53 хоста `ALLOWED_HOSTS` |
| Автотесты | 373 passed (песочница) · 379 passed + Pass 1–5 (30/30) на ПК `noah-pc` |
| Зависимости | requests, websockets, sounddevice, numpy, onnxruntime, ruaccent, PySide6, psutil, mss, send2trash, Pillow, python-docx, openpyxl, python-pptx, pypdf |

## 🔄 Последние коммиты (22)

**v0.37.0 — шаг 1: карточки персонажей (03.12.2026):**

| Коммит | Версия | Что |
|---|---|---|
| `9705b2e` | v0.37.0 | noah/personas.py — карточки персонажей SillyTavern (№30): импорт JSON/PNG, хранилище, действия; версии 0.37.0 |
| `d314c89` | v0.37.0 | реестр действий: + persona_list/set/off/import/delete |
| `8ba941c1` | v0.37.0 | Разум: context_block = память + граф знаний + активная карточка личности |
| `82006ec` | v0.37.0 | тесты карточек (13) + Noah_Plan/AUDIT.md (аудит-продолжение) |

**Код-аудит запуска (02.12.2026, v0.36.6):**

| Коммит | Версия | Что |
|---|---|---|
| `c19db9a` | v0.36.6 | фикс: устаревший lock-файл больше не блокирует запуск (проверка живости владельца, автоснятие) |
| `dee962cb` | v0.36.6 | версия пакета синхронизирована (`noah/__init__.py`) |
| `9a531d06` | v0.36.6 | VERSION.txt синхронизирован |
| `45e5606`/`93ab8515` | docs | TODO.md — код-аудит запуска + чек-ап «факт vs планы» |
| `33836b57` | docs | NOAH_PLAN.md — решение 11, требование №10, статусная таблица |
| `0c0ed0ee` | docs | README.md — история v0.36.6, требование №10 |

**Капа 29.11.2026 (7 пунктов) — все завершённые коммиты:**

| Коммит | Версия | Что |
|---|---|---|
| `f391358` | v0.34.5 | пункт 7 — деперсонализация → коммерческий продукт |
| `5859ba2` | v0.34.4 | пункт 6 — compare_digest для токенов (timing-attack) |
| `6b20028` | v0.34.3 | пункт 6 — header-токен, guard системных путей, ExecutionPolicy |
| `60aae93` | v0.34.2 | пункт 5 — новые 2026-ые SVG-иконки UI |
| `b0d8ac4` | v0.34.1 | пункты 3/4 — ленивые импорты requests (старт −55%) |
| `3ce8149` | v0.34.0 | пункт 1 — объединение действий (80→54) |
| `ec6a38f` | v0.33.29 | экспорт/импорт графа знаний |
| `672ffa5` | v0.33.28 | песочница завершена (требование №6) |

**Предыдущие (до капы):**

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

## ✅ Сделано по 13 требованиям пользователя

| # | Требование | Статус | Коммит/код |
|---|---|---|---|
| 1 | Внутренняя студия | ✅ Полностью (фото+видео LTX+фильмы MPT+текст+история+стили) | `noah/actions/studio.py` |
| 2 | Генератор приложений | ✅ Полностью (`web`/`fullstack`/`python`/`store` + `bolt.diy`/`onlook` + `Platega`) | `noah/actions/appgen.py`, `noah/payments.py` |
| 3 | Карта архитектуры | ✅ (SVG/PNG) | `noah/actions/archmap.py` |
| 4 | 165+ навыков | ✅ 219 `SKILL.md` + hot-plug плагины (`plugin.json`) | `docs/skills/`, `noah/skills.py` |
| 5 | Максимальная приватность | ✅ (53 хоста whitelist, `socket_guard`, DLP, `access_tiers`) | `noah/supervisor.py`, `noah/access_tiers.py` |
| 6 | Песочница | ✅ Полностью (запуск + `CodeActionExecutor` + файлы + лимит памяти) | `noah/actions/sandbox.py`, `noah/code_action.py` |
| 7 | Работа со всеми файлами | ✅ (фасад `files` + `office` + `cleanup`) | `noah/actions/files.py`, `office.py`, `cleanup.py` |
| 8 | Надзиратель ДО саморазвития | ✅ | `noah/supervisor.py` + `noah/mind/` |
| 9 | Бэкапы | ✅ (`MAX_AUTO_KEEP=5` в коде; `backup.keep=10` в `config.json`) | `noah/backup.py` |
| 10 | Single instance | ✅ + автоснятие устаревшего lock (`OpenProcess` / `os.kill`) | `run_noah.py` |
| 11 | 3D-аватары + Самурай | ✅ + 39 моделей Grab3D + свои модели + живость `Airi` | `noah/ui/avatar_lib.py`, `avatar.py` |
| 12 | Скорость как у Алисы | ✅ (быстрый путь + кеш + ленивый старт + IPW/маршрутизатор) | `noah/core.py`, `noah/brains/` |
| 13 | Финальный C++/exe | ✅ `Noah.exe` + Inno Setup + Portable ZIP готовы (нативный C++ — финальный резерв) | `scripts/build_exe.py`, `prepare_release.py` |

## 📦 Каталог внешних проектов (43)

- ✅ Интегрировать — **15** (12 + 3: open-code-review, n8n, browser-use)
- 🔶 Опции — **15** (вкл. №41 Qwen3-TTS, №42 bolt.diy, №43 onlook — решения 01.12.2026)
- 🔍 Наблюдать — 5
- 🔧 Внешние инструменты — 2
- ❌ Не переносить — 5
- ⚠️ Под вопросом — 1 (llama.cpp, для C++-перехода)

## 🛠️ Реализованные модули (код)

- **Голос** (v0.36.4): Blue TTS v3 TTS (рот, студийное качество), GigaAM-v3 STT (основные уши), whisper запасной, Kokoro удалён,
  Silero, валидатор анти-галлюцинаций, живая пунктуация, числа по-полным,
  ударения, DSP-отделка (voice_dsp.py), живые голоса (voice_human.py)
- **Архитектура**: WebSocket-шина (8765), многопроцессный запуск,
  ядро как служба (`serve_forever`), single instance (lock-файл,
  v0.36.6: устаревший lock снимается автоматически)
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
  запись в историю (`kind=фильм`); ключ `studio.moneyprinter_url`
  читается конфигом (дефолт `http://127.0.0.1:8080` в `_cfg()` —
  сверено кодом 02.12; в repo config.json ключ опущен — не регрессия);
  `studio_status` показывает ComfyUI + MoneyPrinterTurbo.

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
- [x] Требование №10 single instance ✅ (v0.32.0) + v0.36.6: устаревший
  lock снимается автоматически — проверить на ПК
- [ ] Runtime-файлы из git ✅ (`ed7d363`) — подтверждение на ПК

**Ждут хозяина / отложены:**
- [ ] Самурай: скачать модель в Grab3D, установить спрайты, выбрать стиль
- [ ] Ключи API: пользователь вводит в настройках (UI готов);
  VirusTotal API-ключ для анализа кода (опционально)
- [ ] Fинальный C++/exe (после стабилизации); llama.cpp под вопросом

**Структура плана:**
- `NOAH_PLAN.md` — план (принципы, стек, архитектура, фазы, требования,
  каталог 43 проектов, дорожная карта, интеграции + аппендикс)
- `STATUS.md` — текущий статус (этот файл)
- `AUDIT.md` — код-аудит, продолжение 03.12 (v0.37.0)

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

## 📚 Финальная валидация навыков (29.11.2026, v0.34.6) — требование №4

- 210 SKILL.md: frontmatter, имена, description ≤ 1024, без CJK — 0 проблем;
- MANIFEST.md консистентен с каталогом (210 = 210);
- list_skills action отдаёт 210 навыков;
- +1 тест консистенции MANIFEST. Тесты 146/146.

## 📦 exe-инфраструктура + упаковка (29.11.2026, v0.34.7–v0.35.0)

- `runtime_check.py` — frozen-поддержка (is_frozen) для Noah.exe;
- `scripts/prepare_release.py` — подготовка релиза коммерческого продукта:
  проверка личных следов в git, сводка действий/навыков/иконок,
  runtime-манифест; честный отчёт.
- Тесты 148/148.

## 🔧 Код-аудит запуска (02.12.2026, v0.36.6)

Симптом хозяина (скриншот): окно «Ной уже запущен (PID 11696)» при
неработающем Ное + предупреждение «runtime: файлы runtime не совпадают
с манифестом — missing=[python.exe, python312.dll, …]» + баннер v0.38.0
при VERSION.txt 0.36.5. Сверка сделана ЧТЕНИЕМ КОДА main-ветки
(без README/TODO), планы — по файлам сведений этапов.

**Диагноз и починка:**

| # | Проблема | Код до | Починка (v0.36.6) |
|---|---|---|---|
| 1 | Устаревший lock-файл блокировал запуск навсегда | `_acquire_single_instance` слепо верила `data/noah.lock` (PID от аварийно завершённого прошлого запуска или фонового тестового запуска из python) | `c19db9a`: `_process_alive(pid)` — Windows: OpenProcess + GetExitCodeProcess (os.kill(pid,0) на Windows УБИВАЕТ процесс — не используется), POSIX: os.kill(pid,0); мёртвый владелец → lock снимается автоматически (до 3 попыток); окно отказа объясняет, что делать |
| 2 | «Возможны изменения/атака» при пустом runtime/ | runtime_check ругался одинаково на missing и changed | в `run_noah.py` сообщение разделено: missing → подсказка `Noah_FixPython.bat` (антивирус/чистка), changed → прежнее предупреждение |
| 3 | Разнобой версий 0.36.5 vs v0.38.0 | `noah/__init__.py` vs `VERSION.txt` (у хозяина — локальные правки) | `dee962cb`, `9a531d06`: обе версии = 0.36.6 |
| 4 | Смешанные латинско-кириллические строки «манифEST» в журнале | run_noah.py | заменены на «манифест» |

**Чек-ап «заявление → подтверждение кодом → расхождение» (02.12, main):**

| Заявление (README/TODO/план) | Подтверждение кодом | Расхождение |
|---|---|---|
| Single instance (№10) | `run_noah.py::_acquire_single_instance` + `test_single_instance.py` | ✅ механизм был, НО устаревший lock блокировал навсегда — починено v0.36.6 |
| Шина 8765 + токен | `hub.py` (127.0.0.1:8765, token `data/noah.token`, hmac по байтам v0.36.1), `bus.py` (auth первым сообщением) | ✅ |
| Гибридный мозг | `brains/`: ollama_local (40 КБ), openai_cloud, llamacpp; роли в config | ✅ |
| Надзиратель | `supervisor.py`: whitelist в коде (не из config), DLP (карты/паспорт/секреты/код), socket-guard, scan_self_copies, SQLite событий | 🔶 базовый whitelist — кодовая константа; расширение — из config `security.allowed_hosts_extra` (v0.33, с логированием; сузить из конфига нельзя — детально в AUDIT.md 03.12) |
| Уровни доступа owner/verified/unverified | `access_tiers.py` + tier-DLP (`inspect_outgoing_for_tier`) | ✅ |
| Память профилей | `memory.py`: SQLite, profile-колонка, миграция, пин сессии | ✅ |
| Разум Ouroboros | `mind/` (memory/evolution/modules/selftest), `noah_report.txt` 34/34 | ✅ |
| 210 навыков | `skills.py` (SkillRegistry, top-K, RU-ключи, эмбеддинги) + пересчёт `docs/skills/` 02.12: ровно 210 папок | ✅ (ранняя оценка «209» была ошибкой счёта — снята) |
| Студия (треб. №1) | `studio.py`: все 9 действий studio_status/history/style_save/list/delete/movie/generate_image/text/video | ✅ |
| Генератор приложений (треб. №2) | `appgen.py`: web/fullstack/python, 4 действия, confirm-gating | ✅ (bolt.diy-цикла НЕТ — v0.37 шаг 3, честно в плане) |
| Пульт с телефона | `remote/`: порт 8800, `X-Noah-Token` (hmac.compare_digest), мобильная страница | ✅ |
| Бэкапы (треб. №9) | `backup.py`: MAX_AUTO_KEEP=5, sanitized-конфиг, zip-slip защита | 🔶 кодовый лимит 5, но `config.json` `backup.keep=10` — конфиг переопределяет (уточнено в доке) |
| 67 действий в REGISTRY | `actions/__init__.py` — 21 модуль-фасад зарегистрирован | 🔶 точное число статически не пересчитано (видно `len(REGISTRY)` в рантайме) |
| Blue TTS v3, 15 голосов | `speech_synthesis.py` (v0.36.4 «рот один»), config.py (BLUE_VOICES, 15 голосов), whitelist надзирателя | ✅ (число голосов по реестру config.py) |
| GigaAM-v3 — основные уши | `stt_gigaam.py`: ONNX int8 225 МБ, CTC без torch | ✅ |
| Карточки персонажа (personas.py) | `noah/personas.py` (v0.37.0, `9705b2e`) | ✅ ранее «❌ в коде НЕТ» — начато: модуль + действия + контекст Разума (v0.37.0) |
| bolt.diy-цикл / onlook / Qwen3-TTS / hot-plug навыков / игровой мост | — | ❌ в коде НЕТ — дорожная карта v0.37 (честно; подтверждено AUDIT.md 03.12) |
| Стек GUI «PySide6 + Qt3D» | `Noah_GUI.bat` пробует `import tkinter`; лаунчер ловит ImportError панели | ❌ фактический GUI — tkinter; строка стека в плане исправлена 02.12 |

**Коммиты 02.12:** `c19db9a` (фикс запуска), `dee962cb`/`9a531d06`
(версии 0.36.6), `45e5606`/`93ab8515` (TODO.md), `33836b57`
(NOAH_PLAN.md), `0c0ed0ee` (README.md).

**Продолжение аудита (03.12):** `Noah_Plan/AUDIT.md` — дочитаны
`access_tiers.py`, `memory.py`, `supervisor.py`, `appgen.py`,
`stt_gigaam.py`, `skills.py`, `speech_synthesis.py`, `hub.py`, `bus.py`,
`mind/__init__.py`, `ui/avatar.py`, `ui/avatar_lib.py`. Итог: критических
ложных заявлений нет; нюанс — whitelist надзирателя можно расширять из
config (`security.allowed_hosts_extra`, v0.33, с логированием; сузить
из конфига нельзя).

**Что сделать хозяину на ПК:** `git pull` на main → запустить
`Noah_FixPython.bat` (восстановит runtime/, антивирус его повредил) →
`Noah_GUI.bat`. Если на ПК локальная копия v0.38.0 с несохранёнными
правками — сначала `git stash`, потом `git pull`. В `config.json`
рекомендуется обновить `num_predict` 16384 → 3072 (фикс обрывов
длинных ответов v0.36.3).

## 🚀 Продвижение по дорожной карте (03.12.2026, v0.37.1 → текущая ветка)

Завершены и проверены автотестами + визуальным осмотром следующие блоки `NOAH_PLAN.md` и `ИНТЕГРАЦИЯ_И_РАЗВИТИЕ.md`:

- **SillyTavern (`noah/personas.py`) + Airi-живость (`noah/ui/avatar.py`)**: выбор/импорт/сброс карточек в `panel.py` и `remote/`, изоляция `persona` в кэше ядра `NoahCore`, 5-полосная волна речи, моргание/микросаккады/микроэмоции аватара.
- **Appgen (`noah/actions/appgen.py`) + Веб-пульт (`noah/remote/__init__.py`) + Archmap (`noah/actions/archmap.py`)**: цикл `iterate/rollback`, DOM-инспектор `inspect` и смена тем `style` (`--btn-fg` для светлой темы), встроенное live-превью `/app/<slug>/` через SameSite-cookie, выбор свободного порта `_pick_free_port(8000)`, top-aligned колонки и кириллический TTF в PNG `archmap`.
- **Голосовая студия (`noah/voice_director.py`) + Hot-plug (`noah/skills.py`) + Безопасность (`noah/actions/security_audit.py`) + Игровой мост (`noah/game_bridge.py`)**: синтезаторы `blue_v3` / `qwen3_tts` (`qwentts-cli`), `plugin.json` hot-reload по mtime, `check_url` (`urlscan.io`), статический `reverse_audit`, безопасный локальный игровой мост `game.*`.
- **Шлюз каналов + A2A HMAC (`noah/gateway.py`, `noah/actions/gateway.py`)**: единый `GatewayRouter` со скользящим rate-limit по `access_tiers`, DLP/маскировкой ответов и подписанными HMAC-SHA256 A2A-конвертами (анти-replay, шина `gateway.*` и `a2a.message`).
- **Локальное дообучение QLoRA/Unsloth (`noah/mind/finetune.py`, `noah/actions/brain.py`)**: `recommend_qlora_plan` под бюджет VRAM (5–6 ГБ, `4bit-nf4` + экспорт GGUF `q4_k_m`), DLP-очистка обучающих пар и генерация `dataset.jsonl` + `train_unsloth.py` без автозапуска GPU.
- **UX панели (`noah/ui/panel.py`)**: кнопка hot-plug плагинов `↻ Перечитать плагины` и форма быстрой проверки URL / реверс-аудита на вкладке Надзирателя (со строгим CRLF).
- **Companion, LAN-обмен и анализ диска (`noah/remote/__init__.py`, `noah/actions/cleanup.py`, `noah/actions/sync_companion.py`)**: OpenAI-совместимый API (`/v1/models`, `/v1/chat/completions` с `Bearer`-авторизацией для Open-WebUI), LAN-обмен файлами в стиле PairDrop (`/api/share/*` + 4-я вкладка пульта без опасных расширений), поиск дубликатов `cleanup_duplicates` (SHA-256) и тяжёлых каталогов `cleanup_disk_top` (`MangoDisk`/`dua`), статус `Syncthing` и безопасные архивы переноса `sync_prepare_bundle` без секретов и токенов.

