# Код-аудит: продолжение (03.12.2026, v0.36.6 → v0.37.0)

> Дополнение к таблице 02.12 в `Noah_Plan/STATUS.md` (раздел
> «Код-аудит запуска»). Метод тот же: ЧТЕНИЕ КОДА main-ветки,
> без README/TODO/плана. В этом файле — только новые строки,
> большие документы точечно не переписывались.

**Дочитаны целиком (02–03.12):** `noah/access_tiers.py`, `noah/memory.py`,
`noah/supervisor.py`, `noah/actions/appgen.py`, `noah/stt_gigaam.py`,
`noah/skills.py`, `noah/speech_synthesis.py`, `noah/hub.py`, `noah/bus.py`,
`noah/bgops.py`, `noah/mind/__init__.py`, `noah/config.py`, `noah/paths.py`,
`noah/ui/avatar.py`, `noah/ui/avatar_lib.py` (ранее: `run_noah.py`,
`runtime_check.py`, `journal.py`, `noah/actions/__init__.py`).

## Таблица «заявление → подтверждение кодом → отклонение» (продолжение)

| Модуль | Заявление (README/TODO/план) | Подтверждение кодом | Отклонение / нюанс |
|---|---|---|---|
| `access_tiers.py` | owner/verified/unverified, TOFU, default-deny | `resolve_tier` (owner → verified → unverified), `TIER_CAPABILITIES`, `register_owner` — ТОЛЬКО явный вызов, авто-промоушена нет | ✅; нюанс: `can_receive_secrets=False` даже у owner — секреты не отдаются никому (по проекту) |
| `access_tiers.py` | tier-DLP: секреты не уходят не-owner | `tier_can_receive` → не-owner блок ВСЕГДА с причиной (персональный контекст только хозяину); `inspect_outgoing_for_tier` в `supervisor.py` | ✅ default-deny буквально |
| `memory.py` | SQLite, профили, миграция | колонка `profile` + `ALTER TABLE` миграция старых баз; пин сессии (v0.20.0) — вопрос и ответы одного шага пишутся в ОДИН диалог | ✅ |
| `memory.py` | чужие диалоги не открываются | `get_history` проверяет принадлежность сессии активному профилю | ✅ |
| `supervisor.py` | whitelist в коде, config доступа не имеет | `ALLOWED_HOSTS` — кодовая константа (37 host), правила DLP/запрещённых целей тоже в коде | 🔶 нюанс: v0.33 добавил ЛЕГАЛЬНОЕ расширение whitelist из `config.json` → `security.allowed_hosts_extra` (каждое изменение логируется, базовый список не сужается). «config не меняет правила» верно для ядра списка, но доп. host-ы из конфига подмешиваются |
| `supervisor.py` | socket-guard физически блокирует | `install_socket_guard` патчит `socket.socket.connect/connect_ex` → OSError до отправки данных; резолв DNS кешируется (300 с) | ✅ (v0.33.1) |
| `supervisor.py` | DLP: карты/паспорт/секреты/код | regex `_CARD_RE/_PASSPORT_RE/_SECRET_RE/_CODE_*`; запрещённые цели («скопируй себя», «обойди защиту»…) — стемами | ✅; докстринг честно предупреждает: DLP не защищает от целенаправленного злоумышленника |
| `supervisor.py` | самокопие, SQLite-события | `scan_self_copies` (TEMP + автозагрузка, паттерн `noah*`), `supervisor.db` таблица events | ✅ |
| `actions/appgen.py` | web/fullstack/python, confirm, XSS-защита, шаблоны, bolt.diy, onlook | 9 действий (`status/generate/list/files/iterate/rollback/inspect/style/open`), `_sanitize_text`, `.history/vN` снапшоты, AST-проверка `.py`, `HTMLParser` DOM-инспектор, темы CSS-токенов | ✅ (обновлено в v0.37.1) |
| `actions/appgen.py` | запуск fullstack в окне процесса | `subprocess.Popen([sys.executable, -m http.server 8000, --directory …])` | ✅ |
| `stt_gigaam.py` | GigaAM-v3 int8, без torch | ONNX Runtime CPU, mel-признаки на numpy (htk, 64 бина), CTC greedy по `v3_vocab.txt`, blank=33 | ✅; метрики (nsp/alp) совместимы с `wake.confident`, компенсация коротких фраз (alp > −0.5 → nsp ≤ 0.5) |
| `skills.py` | 210 навыков, top-K, RU-ключи, эмбеддинги | `SkillRegistry`, `_RU_KEYWORDS`, `context_block` с порогом и top-K, `_embedding_scores` через Ollama nomic-embed-text (опционально) | ✅ |
| `speech_synthesis.py` | «живой текст, без SSML-маркеров» | v0.30.8: `enhance_speech` = типографика → паузы пунктуацией; `add_emphasis`/`add_pitch_tone` — совместимые заглушки (честно в докстрингах) | ✅ |
| `hub.py` | шина 8765 + токен | token из `data/noah.token` (600), `hmac.compare_digest` по БАЙТАМ (v0.36.1), per-client очереди (400), рассылка всем авторизованным | ✅ |
| `mind/__init__.py` | контекст: память + граф знаний | `context_block` объединяет `knowledge.context_block` + `graph_context` | ✅; сюда же в v0.37.0 добавлен блок личности (`personas.persona_block`) |
| `ui/avatar.py` | «портретный режим уже пульсирует», живость Airi | пульс кольца состояния, «дыхание», вращение LED-сектора/орбит + моргание, микросаккады взгляда, наклон головы, 5-полосная речевая волна (`set_speaking`) и микроэмоции (`set_emotion`) | ✅ (обновлено в v0.37.1) |
| `ui/avatar_lib.py` | библиотека аватаров Grab3D + свои модели | `GRAB3D_MODELS` (39 моделей), манифест выбора, `register_custom/scan_folder/render_custom` | ✅ |
| `personas.py` | карточки персонажа (v0.37 шаг 1) | — | ❌ в коде НЕ было → **v0.37.0 (коммиты 9705b2e/d314c89/8ba941c1 + этот)**: модуль + хранилище + действия + интеграция в context_block |

## Итог этапа 2 (аудит)

- Все строки таблицы 02.12 закрыты чтением кода; критических ложных
  заявлений не найдено.
- Найден 1 нюанс, который стоит знать хозяину: whitelist надзирателя
  расширяется из config (`security.allowed_hosts_extra`) с логированием —
  это фича v0.33, не уязвимость (сузить список из конфига нельзя).
- **Подтверждены и реализованы в v0.37.1 → текущей ветке:** `personas.py` + панель/ядро (№30 SillyTavern), живость аватара (№29 Airi этап 1), `bolt.diy` + `onlook` в `appgen.py` (№42–43), `qwentts.cpp` + решётка синтезаторов в `voice_director.py` (№41), hot-plug плагинов в `skills.py` + кнопка `↻ Перечитать плагины` в `panel.py`, игровой мост `game_bridge.py` (№29 этап 2), `check_url` (`urlscan.io`) + статический `reverse_audit` (+ быстрая проверка в `panel.py`), мультипользовательский шлюз + HMAC A2A (`gateway.py`, `actions/gateway.py`), подготовка DLP-очищенного SFT/QLoRA датасета и `train_unsloth.py` (`mind/finetune.py`, `actions/brain.py`), OpenAI-совместимый локальный API (`/v1/models`, `/v1/chat/completions`) + LAN PairDrop (`/api/share/*`) в `remote/`, поиск дубликатов/крупных файлов в `cleanup.py` и бандлы синхронизации без секретов в `actions/sync_companion.py`.
- **Остаётся на проверку ПК с реальным железом:** список синхронизирован в файле Google Диска `Ной_проверка_на_железе.txt` (живой запуск Qt GUI `PySide6`, CUDA/Vulkan VRAM и локального `llama-server`/`ollama`, живого микрофона/динамиков GigaAM + Blue TTS, реальных `qwentts-cli` / `train_unsloth.py`, живого браузера для веб-пульта, `appgen` iframe и PairDrop ПК ↔ телефон, подключения `Open-WebUI` к `/v1/chat/completions`, `Syncthing` на `127.0.0.1:8384`, сканирования реальных дисков, межузлового A2A/Telegram-поллинга, локального Minecraft-бота).

## Что сделано по v0.37 в этих коммитах

- **Шаг 1 (№30 SillyTavern) — начало:** `noah/personas.py` — импорт
  карточек (JSON V1/V2/V3 + PNG-чанк chara/ccv3, чистый stdlib),
  хранилище `data/personas/`, действия `persona_list/persona_set/
  persona_off/persona_import/persona_delete`, блок `persona_block()`;
- **Интеграция:** `noah/mind/__init__.py::context_block` — блок активной
  личности подмешивается к памяти и графу знаний (карточки нет — блок
  контекста не меняется);
- **Реестр:** `noah/actions/__init__.py` + импорт personas;
- **Тесты:** `tests/test_personas.py` (13, только stdlib — PNG-чанк
  собирается в тесте без Pillow);
- Коммиты: `9705b2e` (personas + версии 0.37.0), `d314c89` (реестр),
  `8ba941c1` (Разум-контекст), этот (тесты + аудит-таблица).
- **Следующий подшаг:** выбор личности в панели (точечный патч
  panel.py) и врезка блока личности в системный промпт ядра.

## Для хозяина на ПК

`git pull` на main (локальная копия v0.38.0 с несохранёнными правками —
сначала `git stash`). Репозиторий сейчас: v0.37.0.
