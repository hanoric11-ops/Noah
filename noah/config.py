"""Конфигурация Ной: config.json с мерджем значений по умолчанию."""
# v0.9.0 «Личный Ной»: файловый индекс (проводник), масштаб интерфейса,
# анкета-знакомство, контакты/навыки/проекты — личные разделы.
import copy
import json
import os
import threading
from pathlib import Path

from noah import BASE_DIR, RESOURCE_DIR
from noah.paths import app_data_dir

CONFIG_PATH = BASE_DIR / "config.json"
_DEFAULT_CONFIG_PATH = CONFIG_PATH


def _resolve_read_path() -> Path:
    """Выбрать config.json для чтения с поддержкой frozen .exe и read-only установки."""
    if CONFIG_PATH != _DEFAULT_CONFIG_PATH:
        return CONFIG_PATH
    env_p = str(os.environ.get("NOAH_CONFIG_PATH") or "").strip()
    if env_p:
        return Path(env_p)
    user_p = Path(app_data_dir()) / "config.json"
    if CONFIG_PATH.exists():
        # При frozen-сборке в read-only каталоге предпочтём пользовательскую копию в app_data_dir
        if RESOURCE_DIR != BASE_DIR and user_p.exists():
            return user_p
        return CONFIG_PATH
    if user_p.exists():
        return user_p
    for cand in (RESOURCE_DIR / "config.default.json", RESOURCE_DIR / "config.json"):
        if cand.exists():
            return cand
    return CONFIG_PATH


def _resolve_write_path() -> Path:
    """Выбрать записываемый путь config.json (уважая подмену CONFIG_PATH в тестах)."""
    if CONFIG_PATH != _DEFAULT_CONFIG_PATH:
        return CONFIG_PATH
    env_p = str(os.environ.get("NOAH_CONFIG_PATH") or "").strip()
    if env_p:
        return Path(env_p)
    if RESOURCE_DIR != BASE_DIR:
        user_p = Path(app_data_dir()) / "config.json"
        if user_p.exists() or not CONFIG_PATH.exists():
            return user_p
        if (BASE_DIR / "unins000.exe").exists():
            return user_p
    return CONFIG_PATH


def _apply_installer_prefs(cfg: dict) -> None:
    """Применить стартовые предпочтения от установщика Noah-Setup (если они ещё не применены)."""
    if (CONFIG_PATH != _DEFAULT_CONFIG_PATH or os.environ.get("PYTEST_CURRENT_TEST")
            or str(os.environ.get("NOAH_CONFIG_PATH") or "").strip()):
        return
    try:
        from noah.paths import data_root
        cands = [BASE_DIR / "installer_prefs.json", Path(app_data_dir()) / "installer_prefs.json", data_root() / "installer_prefs.json"]
    except Exception:
        cands = [BASE_DIR / "installer_prefs.json"]
    for p in cands:
        if not p.is_file():
            continue
        try:
            raw_bytes = p.read_bytes()
            text = None
            for enc in ("utf-8-sig", "mbcs", "cp1251", "latin-1"):
                try:
                    text = raw_bytes.decode(enc)
                    break
                except (UnicodeDecodeError, LookupError):
                    continue
            prefs = json.loads(text or "")
        except Exception:
            continue
        if not isinstance(prefs, dict):
            continue
        if isinstance(prefs.get("models_dir"), str) and prefs["models_dir"].strip():
            cfg.setdefault("brains", {})["models_dir"] = str(prefs["models_dir"]).strip()
        sp = str(prefs.get("setup_profile") or "").strip().lower()
        if sp in ("recommended", "lite", "performance", "manual"):
            cfg.setdefault("brains", {})["setup_profile"] = sp
            if sp == "manual":
                cfg.setdefault("brains", {})["route_mode"] = "cloud_first"
        if "show_avatar" in prefs:
            cfg.setdefault("ui", {})["show_avatar"] = bool(prefs["show_avatar"])
        if "remote_enabled" in prefs:
            cfg.setdefault("remote", {})["enabled"] = bool(prefs["remote_enabled"])
        if "auto_adapt_whitelist" in prefs:
            cfg.setdefault("security", {})["auto_adapt_whitelist"] = bool(prefs["auto_adapt_whitelist"])
        if prefs.get("disclaimer_accepted"):
            cfg.setdefault("legal", {})["disclaimer_accepted"] = True
            cfg.setdefault("legal", {})["disclaimer_version"] = str(prefs.get("disclaimer_version") or "1.0")
            cfg.setdefault("ui", {})["welcome_wizard_done"] = True
        break

DEFAULTS: dict = {
    "hub_port": 8765,
    "user_name": "",
    "user_city": "",                 # город для погоды — Ной запоминает сам
    "brains": {
        # local_first | cloud_first | local_only
        "route_mode": "local_first",
        # Явное снятие потолков токенов, контекста, шагов роя
        # и VRAM-запретов при тяжёлых задачах (Studio / AppGen / RAG / Код / Обучение).
        "unlimited_heavy_mode": False,
        "agent_pool_auto": True,
        "local": {
            "enabled": True,
            "provider": "llamacpp",  # или "ollama"
            "base_url": "http://127.0.0.1:8080/v1",
            # "auto" — локальный GGUF под железо через llama.cpp
            # (либо пользовательская модель Ollama при provider="ollama").
            "model": "auto",
            "num_ctx": 4096,
            # Лимит генерации в рамках окна контекста (при 4096 — 3072 токенов).
            "num_predict": 3072,
            "temperature": 0.7,
            "keep_alive": "15m",
            "num_gpu": -1,
            "fast": True,
            "flavor": "auto",        # auto | prismml | stock (адаптивный формат llama-server)
            "selfdev_port": 8081,    # отдельный порт для локальной модели selfdev
            "selfdev_swap_if_tight": True,  # при нехватке VRAM — подмена на время анализа
        },
        # v0.27.0 «Модели по ролям»: какую ЛОКАЛЬНУЮ модель брать для какой
        # работы. Пусто — как основная модель выше. Ной модели НЕ скачивает:
        # список в Настройках показывает только то, что уже есть (ollama list).
        "roles": {
            "main": "",                  # разговор, действия, навыки — «главный мозг»
            "selfdev": "",               # отчёты о развитии, самоанализ (напр. bonsai-2.5-27b-q2)
            "planner": "",               # декомпозиция сложных задач и пул под-агентов
            "guard": "",                 # автоанализ отчётов Надзирателя и рисков
            "chat": "",                  # профиль задачи: обычный диалог
            "code": "",                  # профиль задачи: код и двухфазное код-ревью
            "appgen": "",                # профиль задачи: генератор приложений
            "studio": "",                # профиль задачи: студия, книги и сценарии
            "rag": "",                   # профиль задачи: глубокий RAG и анализ документов
        },
        # Адаптивный выбор по профилю задачи (auto | local | cloud)
        "task_models": {
            "chat": {"mode": "auto", "local_model": "", "cloud_provider": "", "cloud_model": ""},
            "code": {"mode": "auto", "local_model": "", "cloud_provider": "", "cloud_model": ""},
            "appgen": {"mode": "auto", "local_model": "", "cloud_provider": "", "cloud_model": ""},
            "studio": {"mode": "auto", "local_model": "", "cloud_provider": "", "cloud_model": ""},
            "rag": {"mode": "auto", "local_model": "", "cloud_provider": "", "cloud_model": ""},
            "planner": {"mode": "auto", "local_model": "", "cloud_provider": "", "cloud_model": ""},
        },
        "vram_budget_gb": 5.5,           # целевой бюджет видеопамяти (5–6 ГБ) для IPW-маршрутизации
        "vram_cap_gb": 8.0,              # массовый потолок VRAM (<= 8 ГБ; остаток слоёв в ОЗУ)
        "models_dir": "",                # авто-выбор лучшего диска (пусто → анализ дисков)
        "setup_profile": "recommended",  # recommended | lite | performance | manual
        "exo": {                         # опциональный LAN-кластер вывода
            "enabled": False,
            "nodes": ["http://127.0.0.1:52415"],
            "api_key": "",               # Bearer-токен для HTTPS-узлов; не передавать по HTTP
        },
        "cloud": {
            "enabled": True,
            "provider": "groq",          # groq | openrouter | glm | glm_bigmodel
            "api_key": "",
            "model": "llama-3.3-70b-versatile",
            "base_url": "",              # свой OpenAI-совместимый адрес (необязательно)
        },
        # Фаза 4.6 «Три мозга»: мозги-специалисты по ролям.
        # Каждый — любой OpenAI-совместимый API (GLM 4.5 Flash — бесплатна).
        # Если специалист не настроен — роль выполняет основной путь.
        "specialists": {
            "search": {                  # поиск в интернете: пересказ результатов
                "enabled": False,
                "provider": "glm",       # glm | glm_bigmodel | groq | openrouter
                "api_key": "",
                "model": "glm-4.5-flash",
                "base_url": "",
            },
            "selfdev": {                 # самоанализ: отчёты о состоянии и развитии
                "enabled": False,
                "provider": "glm",       # glm | glm_bigmodel | groq | openrouter
                "api_key": "",
                "model": "glm-4.5-flash",
                "base_url": "",
            },
            "guard": {                   # роль Надзирателя: проверка рисков/событий
                "enabled": False,
                "provider": "glm",       # glm | glm_bigmodel | groq | openrouter
                "api_key": "",
                "model": "glm-4.5-flash",
                "base_url": "",
            },
        },
    },
    # Профили: за одним ПК могут работать несколько человек.
    # У каждого профиля СВОИ диалоги, память, напоминания, имя и город.
    # Переключение: в диалоге «я Аня» / «меня зовут Аня» / «профиль Аня»,
    # кнопкой «Профиль» в меню слева или вопросом при запуске.
    "profiles": {
        "active": "default",
        "known": ["default"],
        "ask_on_start": False,           # спрашивать «кто за компьютером?» при запуске
        "wizard_on_start": True,         # v0.9.0: анкета-знакомство при первом запуске профиля
        "data": {
            "default": {
                "user_name": "",
                "user_city": "",
                "avatar_style": "android",
                "tts_voice": "maya",
                "language": "ru",
            },
        },
    },
    # v0.9.0 «Проводник»: индекс файлов строится в фоне и ПОЛНОСТЬЮ локально.
    # Поиск «найди файл отчёт» отвечает ядро мгновенно — локальный мозг не
    # тратит ни секунды и не грузит систему перебором диска.
    "files": {
        "index_enabled": True,
        "index_roots": [],               # доп. папки для индекса (например, D:\Игры)
        "index_max_files": 0,            # 0 = без искусственного потолка (полный индекс ПК)
        "index_depth": 16,               # глубина обхода папок (16 — видит вложенные проекты)
        "index_exclude": ["node_modules", "__pycache__", ".git", "$RECYCLE.BIN",
                          "Windows", "AppData", "system volume information",
                          ".cache", "lost+found"],
    },
    "privacy": {
        # не отправлять в облако сообщения, похожие на номера банковских карт
        "block_cloud_on_card_numbers": True,
    },
    # Мастер первого запуска — подбор локальной модели под железо и установка.
    "firstrun": {
        "done": False,
        "chosen_model": "",
        "hardware": {},
    },
    "actions": {
        "confirm_all": False,            # подтверждать даже «безопасные» действия
        "overrides": {},                 # личные правила риска по имени действия: auto|safe|confirm|deny
    },
    # Управление ОС — fail-closed: автоисполнение отключено, пока хозяин
    # явно не добавит ID низкорисковой обратимой операции в auto_allowlist.
    "os_control": {
        "autonomy_mode": "bounded",     # bounded | confirm_only
        "auto_allowlist": [],            # ID операций, не имена действий
    },
    "ui": {
        "language": "ru",            # язык интерфейса (ru | en | ...)
        "avatar_style": "android",   # активный стиль аватара (синхр. с профилем)
        "avatar_renderer": "auto",   # auto (WebEngine 3D + QPainter откат) | web3d | qpainter
        "avatar_camera": "portrait", # ракурс 3D-камеры: portrait | bust | full
        "avatar_roaming": True,      # живое перемещение аватара по экрану (можно отключить)
        "avatar_perch": True,        # присаживаться на верхние кромки открытых окон (Window Perching)
        "scale": 100,                # v0.9.0: масштаб интерфейса, % (90–130) — крупные кнопки/текст
        "show_avatar": True,
        "island_enabled": True,      # плавающий Островок Ноя сверху экрана
        "island_minimal": False,     # минималистичная ширина капсулы в покое
        "island_screen_mode": "primary",  # primary | cursor (мульти-мониторы)
        "island_auto_hide_fs": True, # автоскрытие в полноэкранных играх и видео
        "island_pinned": False,      # закреплять ли Островок раскрытым
        "island_pet": True,          # живой мини-компаньон «Микро-Ной» внутри Островка
        "home_weather_auto": False,  # авто-запрос погоды на Главной (по умолчанию по кнопке ↻)
        "avatar_size": 150,
        "avatar_fps": 20,            # кадров/с анимации аватара (меньше — экономнее)
        "close_to_tray": True,       # закрытие панели прячет её в трей, а не выключает
        "avatar_pin_pos": True,      # эмблема запоминает своё место на экране
        "avatar_click_through": True,# мышь проходит насквозь мимо силуэта эмблемы
        "welcome_wizard_done": False,# мастер первичных настроек и согласия выполнен
        "clip_history": True,        # локальная история буфера обмена («помнит буфер»)
        "aurora_artwork": 100,       # illustration opacity, independent of ambient motion
        "aurora_motion": True,      # slow ambient light throughout Aurora
        "aurora_chat_history": True, # show the history panel when opening a conversation
        "cursor_glow": True,         # v0.9.1: мягкое свечение рядом с курсором (наш «огонёк»)
        "notify_bubble": True,       # v0.9.2: облачко уведомления у аватара, висит до закрытия
        "voice_reminders": True,     # v0.9.4: озвучивать сработавшие напоминания голосом
        "voice_input": False,        # v0.9.4: кнопка «Говорить» (Whisper локально)
        "voice_name": "",            # v0.12.0: голос Ной — имя профиля речи (пусто = авто)
        "audio_output_device": None, # v0.9.8: индекс устройства вывода (None = дефолт Windows)
        "audio_input_device": None,  # v0.9.8: индекс микрофона (None = дефолт Windows)
        # v0.24.0: ИМЯ выбранного устройства — индексы PortAudio переезжают
        # при смене набора устройств (HDMI/телевизор/Voicemeeter), и Ной
        # начинал говорить не туда. Имя — главный ключ, индекс — запасной.
        "audio_output_device_name": "",
        "audio_input_device_name": "",
    },
    # Voicebox (Chatterbox) ИСКЛЮЧЁН из проекта 27.11.2026 (решение хозяина:
    # «крайне тяжёлый» — в своё время он один держал ~10,5 ГБ видеопамяти).
    # v0.36.4 «Студийное качество»: рот ОДИН — Blue TTS v3 (99M ONNX,
    # 44,1 кГц, MOS 4.43/5, процессор). Kokoro удалён из проекта полностью
    # по требованию хозяина; старое значение tts_engine="kokoro" ничего
    # не включает — движок всё равно Blue TTS.
    # Уши — GigaAM-v3 (Сбер, ONNX int8, 0,07–0,16 с) — ОСНОВНЫЕ для русского;
    # файлы (speech/gigaam/, ~225 МБ) качаются сами при сборке движка.
    # faster-whisper на ПРОЦЕССОРЕ (int8, 1–3 с) — честный запасной.
    # Всё на процессоре: видеопамять остаётся мозгу.
    "voice": {
        "engine": "auto",          # auto (движок, если есть библиотеки)
        "wake_enabled": True,      # будилка «Ной» — уши включены при старте
        "wake_word": "ной",        # имя-будильник (можно поменять на любое)
        "silence_finish_s": 2.0,   # v0.25.0: пауза «конец вопроса», как у Алисы (было 5)
        "max_record_s": 15.0,      # v0.25.0: потолок записи команды (было 30 — собирала шум)
        "followup_s": 8.0,         # v0.25.0: после ответа можно спросить БЕЗ имени
        "min_command_chars": 2,    # v0.25.0: «а»/«ну» — не команда (не гнать в мозг)
        "app_volume": 1.0,         # v0.25.0: громкость приложения в микшере Windows
        # v0.24.0: живой замер микрофона 09.11 дал речь 120–235 ед. int16 —
        # старый порог 350 не преодолевался, будилка молчала совсем.
        "min_voice_rms": 120.0,    # порог «это речь, а не шум» (ниже — слушать тише)
        "vad_noise_factor": 2.4,   # речь = громче шума комнаты во столько раз
        "volume": 1.0,             # громкость голоса Ноя (0.0–1.0)
        "stt_model": "auto",      # запасные уши whisper: auto = small ≥8 ГБ ОЗУ / base
        "stt_device": "auto",     # auto (CUDA если доступна, иначе CPU) | cpu | cuda | dml
        "tts_device": "auto",     # auto (CUDA/DirectML GPU если доступны, иначе CPU int8) | cpu | cuda | dml
        # v0.36.4: быстрые уши GigaAM-v3 (Сбер) — включены по умолчанию,
        # как и должно было быть с самого начала: файлы качает сам Ной.
        "stt_gigaam": True,
        # v0.36.4: голос Blue TTS v3 (15 голосов: maya, noa, ariel, adam …).
        "tts_voice": "maya",
        # v0.30.8 «Один язык»: Ной говорит и слушает ТОЛЬКО на выбранном
        # языке (ru | en) — никаких автопереключений языка посреди
        # разговора. Латиница в ответах озвучивается русскими буквами.
        "language": "ru",
        # v0.36.4: движок речи ЕДИНСТВЕННЫЙ — Blue TTS v3 (студийное
        # качество). Значение оставлено для совместимости старых конфигов;
        # любое другое значение движок игнорирует с честной строкой в журнале.
        "tts_engine": "bluetts",
        "silero_model": "v5",      # v5 — самый живой | v4 — легче и быстрее
        "silero_voice": "aidar",   # aidar | eugene | baya | kseniya | xenia
        "silero_rate": "medium",   # slow | medium | fast | x-fast — темп речи
        "silero_pause": 0.25,      # «дыхание» между кусками фразы, сек
        # v0.28.1 «Ударения»: свои правки для живого голоса. Ключ — слово
        # как в речи (нижний регистр), значение — с «+» перед ударной
        # гласной. Пример: {"договор": "догов+ор", "звонит": "звон+ит"}.
        # Работает поверх встроенных правок (noah/accents.py).
        # v0.30.8: знак «+» РЕАЛЬНО применяется встроенным G2P.
        "accents": {},
        "voice_length_scale": 1.0,   # естественная длительность слогов (без затягивания)
        "voice_sentence_silence": 0.12,  # чистая естественная пауза между предложениями, сек
        "voice_speed": 1.0,                 # живой естественный темп речи (0.7–1.4)
        "seg_silence_s": 0.95,              # пауза конца речевого фрагмента в будилке, сек
        "qwen3_enabled": False,             # опциональный студийный бэкенд Qwen3-TTS / qwentts.cpp
        "qwen3_profile": "",                # активный клон-профиль Qwen3-TTS (data/voice_clones.json)
        # v0.36.4: настройки прежнего голосового движка (живая отделка
        # voice_dsp и экспериментальные гибриды «англ. тембр + ru») вместе
        # с ним удалены из проекта — ключи больше ни на что не влияют.
        "voice_dsp": False,
        "experimental_voices": False,
        "tts_idle_unload_min": 0,  # 0 = рот всегда тёплый (мгновенный ответ)
        # Опциональный внешний OpenAI-совместимый сервер Speaches (мультиязычный TTS/STT)
        "speaches": {
            "enabled": False,
            "base_url": "http://127.0.0.1:8000",
            "api_key": "",
            "tts_model": "speaches-ai/Kokoro-82M-v1.0-ONNX",
            "tts_voice": "af_heart",
            "stt_model": "Systran/faster-whisper-small",
            "use_for_stt": False,
        },
    },
    # v0.9.5 «Надзиратель»: правила в noah/supervisor.py (НЕПРИКОСНОВЕННЫЙ
    # БЛОК — правятся только кодом, config на них не влияет). Здесь только
    # лёгкие настройки эксплуатации.
    "supervisor": {
        "sample_interval": 20,       # период проверки соединений Ной, сек
        "isolated_worker": True,     # запускать изолированный процесс supervisor_worker
    },
    "backup": {
        "keep": 5,                   # сколько бэкапов хранить (ротация)
    },
    "legal": {
        "disclaimer_accepted": False,
        "disclaimer_version": "",
    },
    "remote": {
        "enabled": True,             # автостарт локального web/mobile пульта (порт 8800)
        "port": 8800,
        "host": "0.0.0.0",
        # Минимальный VPS-релей для доступа к ПК вне LAN без белого IP
        "relay": {
            "enabled": False,
            "url": "",               # адрес релея (wss://<host>/ws/pc)
            "secret": "",            # общий HMAC-секрет с relay/noah_relay.py
            "client_key": "",        # опциональный заголовок X-Relay-Key
            "node_id": "default",
            "require_trusted_device": False,  # True: пустой список закрывает доступ к пульту
            "trusted_devices": [],   # необязательный список ID доверенных устройств
        },
    },
    "gateway": {
        "poll_enabled": True,        # фоновый опрос мессенджеров и почты (Telegram/Discord/IMAP/Gmail)
        "poll_interval_s": 25,
        "auto_reply_telegram": True,
        "auto_reply_discord": False,
    },
    # v0.30.0 «Пути данных — один источник правды» (аудит п.1.4):
    # папка данных определяется ВСЕГДА в noah/paths.py::app_data_dir.
    # Здесь — единственная точка переопределения (помимо переменной
    # окружения NOAH_DATA_DIR, которая приоритетнее). Пустое значение —
    # авто: data/ рядом с программой (реально записываемая), иначе
    # общая C:/ProgramData/Noah. Если задано — используется как есть.
    "paths": {
        "data_dir": "",
    },
    "memory": {
        "context_messages": 14,
        # v0.30.0: относительный путь — считается против ЕДИНОЙ папки
        # данных (noah/paths.py::app_data_dir). Раньше data/memory.db
        # трактовался относительно РАБОЧЕЙ ПАПКИ — база могла оказаться
        # в другой папке при запуске из другой директории.
        "db_path": "memory.db",
    },
    # Модуль «Разум»: долговременная память, саморазвитие и подключаемые модули.
    # Хранилище Разума — data/mind/ (memory.db, ideas.db, reviews/,
    # proposals/, modules/). Саморазвитие по умолчанию ВЫКЛЮЧЕНО — включается
    # фразой «включи саморазвитие». Код саморазвитием НЕ переписывается:
    # только файлы-предложения для пользователя.
    "mind": {
        "enabled": True,
        "evolve": False,             # саморазвитие: включается командой пользователя
        "evolve_interval_min": 60,   # период лёгких циклов самоанализа, мин
        "selfdev_mode": "background_first",  # background_first | background_only | night_only
        "background_interval_min": 45,       # приоритетный фоновый цикл (пока ПК включён)
        "idle_wait_sec": 180,                # ждать покоя диалога перед тяжёлым анализом
        "night_secondary_enabled": True,     # ночной глубокий цикл — вторичный (если ПК не выключен)
        "night_start_hour": 23,
        "night_end_hour": 7,
        "memory_top_k": 6,           # сколько фактов подкладывать в диалог
        "reviews_keep": 20,          # сколько отчётов самоанализа хранить
        "modules_dir": "",           # своя папка модулей (пусто = data/mind/modules)
        "usage_patterns": {
            # Явное согласие на локальный сбор; анализ агрегатов — только локальной моделью.
            "enabled": False,
            "paused": False,           # временная пауза без отзыва согласия и удаления истории
            "monitor_os_apps": True,   # foreground-приложения и активное время
            "excluded_apps": [],       # нормализованные ID процессов, исключённых из учёта
            "idle_after_seconds": 120, # после простоя активное время не начисляется
            "retention_days": 90,      # агрегаты и usage-отчёты удаляются после этого срока
        },
    },
    # Стандартная почта по IMAP/SMTP (пресет для Яндекс.Почты, Mail.ru, Gmail и др., все ключи остаются).
    "email": {
        "enabled": True,
        "preset": "yandex",          # yandex | mailru | gmail | custom
        "address": "",
        "password": "",              # пароль приложения Яндекс ID / Mail.ru / Google App Password
        "imap_host": "imap.yandex.ru",
        "imap_port": 993,
        "smtp_host": "smtp.yandex.ru",
        "smtp_port": 465,
        "use_ssl": True,
        "active_account": "",        # email/id активного ящика из accounts (если задано несколько)
        "accounts": [],              # список аккаунтов [{label, preset, address, password, imap_host, ...}]
    },
    # Интеграции обмена сообщениями и проверка хэшей VirusTotal (все ключи сохраняются).
    "telegram": {
        "bot_token": "",
        "chat_id": "",
    },
    "discord": {
        "bot_token": "",
        "channel_id": "",
    },
    "gmail": {
        "access_token": "",
        "refresh_token": "",
        "client_id": "",
        "client_secret": "",
        "user_email": "me",
    },
    "security": {
        "lock_whitelist": False,     # запретить чтение allowed_hosts_extra / auto из config.json
        "auto_adapt_whitelist": True,  # автоматическая адаптация белых списков (умный допуск)
        "allow_all_safe_sites": False,  # пропускать любые безопасные сайты (кроме фишинга и опасных зон)
        "allowed_hosts_auto": [],    # домены, автоматически проверенные и добавленные Ноем
        "virustotal": {
            "api_key": "",
        },
    },
    # Фаза 4 «Зрение»: Ной видит экран и понимает, что на нём — всё локально
    "screensense": {
        "enabled": True,
        "watch_interval_sec": 20,    # период лёгкого «взгляда» (карликовый снимок)
        "change_threshold": 8.0,     # 0..100 — насколько должна смениться картинка
        "max_events": 60,
        "vision_enabled": True,      # анализ экрана локальной моделью зрения
        "vision_model": "auto",      # auto (под железо: qwen25-vl-3b-vision / smolvlm-500m-vision)
    },
    # Фаза 4.6 «Интернет»: поиск в сети (DuckDuckGo + Википедия, без ключей).
    # В поисковик уходит ТОЛЬКО текст запроса — никаких личных данных.
    "web_search": {
        "enabled": True,
        "max_results": 6,
    },
    # Поддержка ПО: авто-отчёты о сбоях/ошибках и прямые письма разработчику
    "support": {
        "auto_send_errors": False,
        "include_logs": False,
        "include_hardware": False,
        "sender_contact": "",
    },
    # Интеграция NVIDIA NeMo Helix: Guardrails, Switchyard, Compass, Evals, Hardener
    "helix": {
        "enabled": True,
        "guardrails_mode": "standard",     # off | standard | strict
        "block_jailbreaks": True,
        "sanitize_pii_in_logs": True,
        "trace_enabled": True,
        "compass_min_cases": 3,
        "closed_book_eval": True,
        "switchyard": {
            "enabled": False,
            "strategy": "capability_router",  # capability_router | stage_router | random_routing
            "strong_probability": 0.8,
            "confidence_threshold": 0.65,
            "capable_model": "",
            "efficient_model": "",
        },
    },
    # Студия Ноя: ComfyUI (фото/видео), MoneyPrinterTurbo (фильмы на 8085 — без конфликта с llama-server:8080)
    "studio": {
        "comfy_url": "http://127.0.0.1:8188",
        "moneyprinter_url": "http://127.0.0.1:8085",
        "model": "",
        "video_model": "",
        "timeout": 60,
        "auto_unload_llm": True,
    },
    # Блок 3: Companion Life — бережная фоновая забота с тихими часами и анти-спам бюджетом
    "companion_life": {
        "enabled": True,
        "quiet_start_hour": 23,
        "quiet_end_hour": 8,
        "min_cooldown_min": 45,
        "break_interval_min": 90,
        "daily_limit": 6,
        "allow_sound": False,
        "proactive_chat_followups": True,
        "proactive_avatar_initiative": True,
        "proactive_screen_care": True,
        "proactive_task_care": True,
    },
}

_LOCK = threading.Lock()


def deep_merge(base: dict, extra: dict) -> dict:
    """Рекурсивно объединяет extra поверх base (без мутации base)."""
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _migrate_profiles(cfg: dict) -> None:
    """Фаза 5: приводим блок профилей в порядок.

    Старые конфиги без профилей: user_name/user_city переезжают в профиль
    «default»; ссылающиеся на несуществующие данные профили (active/known)
    получают пустые записи — ничего не теряется и не ломается.
    """
    p = cfg.get("profiles") if isinstance(cfg.get("profiles"), dict) else {}
    p = dict(p or {})
    data = dict(p.get("data") or {})
    legacy_name = str(cfg.get("user_name", "") or "")
    legacy_city = str(cfg.get("user_city", "") or "")
    if not data:
        data = {"default": {"user_name": legacy_name, "user_city": legacy_city}}
    if "default" not in data:
        data["default"] = {"user_name": legacy_name, "user_city": legacy_city}
    active = str(p.get("active") or "default")
    known = [str(k) for k in (p.get("known") or ["default"]) if str(k)]
    if active not in known:
        known.append(active)
    if "default" not in known:
        known.insert(0, "default")
    for name in known:
        if name not in data:
            data[name] = {"user_name": "", "user_city": ""}
    p["active"], p["known"], p["data"] = active, known, data
    cfg["profiles"] = p


def load(*, strict_policy: bool = False) -> dict:
    with _LOCK:
        raw = {}
        rpath = _resolve_read_path()
        if rpath.exists():
            try:
                raw = json.loads(rpath.read_text(encoding="utf-8"))
            except Exception:
                if strict_policy:
                    raise
                raw = {}
        if strict_policy:
            if not isinstance(raw, dict):
                raise ValueError("Invalid configuration object")
            actions = raw.get("actions", {})
            if not isinstance(actions, dict) or not isinstance(actions.get("overrides", {}), dict):
                raise ValueError("Invalid action permissions")
            supervisor = raw.get("supervisor", {})
            if not isinstance(supervisor, dict) or type(supervisor.get("isolated_worker", True)) is not bool:
                raise ValueError("Invalid supervisor configuration")
        # Migrate legacy Discord fields before defaults fill the nested keys.
        # Explicitly empty current credentials must not revive a legacy token.
        if isinstance(raw, dict) and isinstance(raw.get("discord", {}), dict):
            discord = raw.get("discord", {})
            for field, legacy in (("bot_token", "discord_bot_token"), ("channel_id", "discord_channel_id")):
                if field not in discord and legacy in raw:
                    discord[field] = raw[legacy]
            if discord:
                raw["discord"] = discord
        # The bundled template is not a user configuration. Installer choices
        # override it, but existing explicit user values always win on upgrades.
        bundled = rpath == RESOURCE_DIR / "config.default.json"
        cfg = deep_merge(DEFAULTS, raw if bundled else {})
        _apply_installer_prefs(cfg)
        if not bundled:
            cfg = deep_merge(cfg, raw)
    try:
        _migrate_profiles(cfg)
    except Exception:
        cfg["profiles"] = deep_merge(DEFAULTS["profiles"], {})
    # Полная индексация без старого потолка 40000/80000 и мелкой глубины <= 6
    try:
        if int(cfg["files"].get("index_max_files") or 0) in (40000, 80000):
            cfg["files"]["index_max_files"] = 0
        if 0 < int(cfg["files"].get("index_depth") or 0) <= 6:
            cfg["files"]["index_depth"] = 16
    except Exception:
        pass
    # v0.13.1 миграция: старые keep_alive (10m/30m) остывали — после паузы
    # модель грузилась заново (минуты молчания). Поднимаем до 1 ч; явно
    # выставленные хозяином другие значения (keep/5m/2h…) не трогаем.
    try:
        if str(cfg["brains"]["local"].get("keep_alive") or "").strip() \
                in ("10m", "30m"):
            cfg["brains"]["local"]["keep_alive"] = "1h"
    except Exception:
        pass
    # v0.27.0: роли моделей — старый конфиг без раздела получает пустые
    # значения (роль = основная модель), файл не перезаписывается молча.
    try:
        roles = cfg.setdefault("brains", {}).setdefault("roles", {})
        for _role in ("main", "selfdev", "planner"):
            roles.setdefault(_role, "")
        cfg["brains"].setdefault("vram_budget_gb", 5.5)
    except Exception:
        pass
    # v0.29.0: секция Разума — старый конфиг без неё получает значения
    # по умолчанию (файл config.json не перезаписывается молча).
    try:
        cfg.setdefault("mind", deep_merge(DEFAULTS["mind"], {}))
    except Exception:
        pass
    try:
        cfg["helix"] = deep_merge(DEFAULTS["helix"], cfg.get("helix") if isinstance(cfg.get("helix"), dict) else {})
    except Exception:
        pass
    # v0.36.4 «Кокоро полностью убери»: при старом конфиге здесь оставались
    # tts_engine="kokoro" и голос Kokoro (sveta/masha/dima/alina/…). Движка
    # больше нет — молча переводим на Blue TTS v3 и его голос по умолчанию,
    # чтобы настройки не показывали несуществующий движок.
    try:
        _v = cfg.setdefault("voice", {})
        _eng = str(_v.get("tts_engine", "bluetts") or "bluetts").strip().lower()
        if _eng not in ("bluetts", "blue", "bluev3"):
            _v["tts_engine"] = "bluetts"
        # голоса Blue TTS берём из единственного реестра (voice_engine),
        # чтобы список не разъезжался с движком
        from noah.voice_presets import BLUE_VOICES
        _voice = str(_v.get("tts_voice", "maya") or "maya").strip().lower()
        if _voice not in BLUE_VOICES:
            _v["tts_voice"] = "maya"
        # Миграция прежних затянутых дефолтов с длинными паузами (0.36/0.94 и 0.95/0.12..0.25)
        # на чистую естественную речь (1.0 / 0.12 / 1.0).
        if (
            (
                _v.get("voice_length_scale") == 0.95
                and _v.get("voice_sentence_silence") in (0.12, 0.2, 0.25)
                and _v.get("voice_speed") == 1.0
            )
            or (
                float(_v.get("voice_sentence_silence") or 0.0) >= 0.30
                and float(_v.get("voice_speed") or 1.0) <= 0.96
            )
        ):
            _v["voice_length_scale"] = 1.0
            _v["voice_sentence_silence"] = 0.12
            _v["voice_speed"] = 1.0
    except Exception:
        pass
    return cfg


def save(cfg: dict) -> None:
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    from noah.atomic_io import atomic_write_text

    with _LOCK:
        wpath = _resolve_write_path()
        try:
            atomic_write_text(wpath, payload, encoding="utf-8")
        except OSError:
            if CONFIG_PATH != _DEFAULT_CONFIG_PATH:
                raise
            fallback = Path(app_data_dir()) / "config.json"
            atomic_write_text(fallback, payload, encoding="utf-8")
