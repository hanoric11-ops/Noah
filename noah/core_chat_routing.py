"""Task classification, tool selection, and agent-pool chat routing."""
from __future__ import annotations

import re
from typing import Any


BASE_TOOLS = frozenset({
    "whats_on_screen", "take_screenshot", "get_weather", "web_search",
    "files", "reminders", "start_program", "open_url", "system",
    "set_volume", "clipboard", "agent_plan",
})

_CREATE_VERBS = (
    "созда", "сдела", "собер", "разработ", "постро", "напиш", "сгенер",
    "наброс", "create", "make", "build", "develop", "generate", "write",
    "draw", "compose", "design", "illustrate",
)
_APP_BUILD_TERMS = (
    "приложен", "веб-прилож", "веб приложен", "сайт", "лендинг", "веб-сервис",
    "web app", "webapp", "website", "landing page", "fullstack", "appgen",
    "application", "mobile app", "desktop app", " app",
)
_APPGEN_ACTION_TERMS = (
    "измен", "прав", "откат", "rollback", "roll back", "restore", "восстанов",
    "запусти", "запуск", "launch", "run", "open", "открой", "стил",
    "style", "обнов", "update", "исправ", "fix", "inspect", "проверь",
    "status", "статус", "deploy", "опубликуй",
)
_STUDIO_DOMAIN_TERMS = ("studio", "comfyui", "comfy", "студия", "студию", "студии", "студий")
_STUDIO_ACTION_TERMS = (
    "status", "статус", "gallery", "галере", "history", "истори", "style",
    "стил", "engine", "движок", "generate", "генер", "create", "созда",
    "make", "сдела", "save", "сохрани", "delete", "удали", "list", "список",
    "покажи", "show", "open", "открой", "render", "рендер",
)
_GENERIC_CODE_QUESTIONS = frozenset({
    "what is code", "what is python", "what is programming", "what is a function",
    "what is a script", "что такое код", "что такое python", "что такое питон",
    "что такое программирование", "что такое функция", "что такое скрипт",
})
_CODE_TASK_MARKERS = (
    "код", "python", "скрипт", "функци", "баг", "ошибк", "рефактор",
    "review", "code", "script", "function", "bug", "error", "refactor",
)
_CREATIVE_OUTPUT_TERMS = (
    "картинк", "изображен", "иллюстрац", "логотип", "обложк", "видео",
    "ролик", "музык", "песн", "трек", "рассказ", "комикс", "нарисуй",
    "image", "picture", "illustration", "illustrate", "logo", "cover", "video", "music",
    "song", "track", "story", "comic",
)


def _is_creation_request(text: str, targets: tuple[str, ...]) -> bool:
    return any(verb in text for verb in _CREATE_VERBS) and any(
        target in text for target in targets
    )


def _is_studio_operation(text: str) -> bool:
    """Match an operation on Studio without treating product mentions as commands."""
    return any(term in text for term in _STUDIO_DOMAIN_TERMS) and any(
        term in text for term in _STUDIO_ACTION_TERMS
    )


def _is_generic_code_question(text: str) -> bool:
    """Keep short concept questions out of programming-tool routing."""
    normalized = str(text or "").lower().replace("ё", "е").strip().rstrip("?!. ")
    return normalized in _GENERIC_CODE_QUESTIONS


_SOFTWARE_SEARCH = re.compile(
    r"\b(?:найди|подбери|посоветуй|сравни|find|recommend|compare)\b.{0,60}"
    r"\b(?:аналог\w*|замену|программ\w*|архиватор\w*|фоторедактор\w*|видеоплеер\w*|медиаплеер\w*|alternative\w*|replacement|software)\b"
)
_SOFTWARE_INSTALL = re.compile(
    r"(?:^|[.!?,;]\s*|\bи\s+)(?:ной[, ]+|пожалуйста[, ]+|please\s+)*"
    r"(?:установи|поставь|install)\s+\S"
)
_SOFTWARE_NEGATION = re.compile(
    r"\b(?:не\s+(?:устанавливай|установи|ставь|поставь)|без установки|"
    r"do not install|don't install|without installing)\b"
)

# Match catalog names, not generic commands such as «открой файл».
_SOFTWARE_TARGET = (r"(?P<package>7zip\.7zip|7[- ]?zip|videolan\.vlc|vlc|gimp(?:\.gimp\.3)?|"
                    r"kde\.krita|krita)(?![\w-]|\.[\w])")
_SOFTWARE_EXACT_INSTALL = re.compile(
    r"(?:^|[.!?,;]\s*|\bи\s+|\band\s+)(?:ной[, ]+|пожалуйста[, ]+|please\s+)*"
    r"(?:установи|поставь|install)\s+(?:программу\s+)?" + _SOFTWARE_TARGET
)
_CATALOG_PACKAGE_IDS = {
    "7-zip": "7zip.7zip", "7 zip": "7zip.7zip", "7zip": "7zip.7zip", "7zip.7zip": "7zip.7zip",
    "vlc": "VideoLAN.VLC", "videolan.vlc": "VideoLAN.VLC", "gimp": "GIMP.GIMP.3", "gimp.gimp.3": "GIMP.GIMP.3",
    "krita": "KDE.Krita", "kde.krita": "KDE.Krita",
}
_SOFTWARE_OPEN = re.compile(
    r"(?:^|[.!?,;]\s*|\bи\s+|\band\s+)(?:ной[, ]+|пожалуйста[, ]+|please\s+)*"
    r"(?:открой|запусти|open|launch)\s+(?:программу\s+)?" + _SOFTWARE_TARGET
)
_SOFTWARE_CHECK = re.compile(
    r"\b(?:проверь(?:,?\s+(?:установлен[ао]?\s+ли|наличие))?|(?:установлен[ао]?|стоит)\s+ли|check(?:\s+if)?|is)\s+"
    + _SOFTWARE_TARGET
)
_SOFTWARE_OPEN_NEGATION = re.compile(
    r"\b(?:не\s+(?:открывай|запускай|открой|запусти)|без запуска|do not (?:open|launch)|don't (?:open|launch))\b"
)


def explicit_software_target(query: str, action: str) -> str | None:
    """Bind a chat install/open to a catalog ID named by the current user."""
    text = str(query or "").strip().lower().replace("ё", "е")
    if action == "install_software":
        pattern, negation = _SOFTWARE_EXACT_INSTALL, _SOFTWARE_NEGATION
    elif action == "open_software":
        pattern, negation = _SOFTWARE_OPEN, _SOFTWARE_OPEN_NEGATION
    else:
        return None
    if negation.search(text):
        return None
    hits = list(pattern.finditer(text))
    if len(hits) != 1:
        return None
    # «Установи GIMP или Krita» is a choice, not a selected program.
    if re.match(r"\s*(?:,\s*)?(?:и|или|and|or)\s+" + _SOFTWARE_TARGET, text[hits[0].end():]):
        return None
    return _CATALOG_PACKAGE_IDS[hits[0].group("package")]


def select_tools_for_query(
    tools: list[dict] | None,
    query: str,
    has_attachments: bool = False,
    *,
    base_tools: frozenset[str] = BASE_TOOLS,
) -> list[dict] | None:
    """Оставить компактный релевантный набор инструментов вместо всех 109 сразу.

    4096-контекст локальной модели не переполняется, а модель не путает
    обычный диалог с вызовом office / shell / Minecraft.
    """
    if not tools:
        return tools
    raw_q = str(query or "")
    if len(raw_q) > 1600:
        raw_q = raw_q[:1200] + "\n" + raw_q[-400:]
    low = raw_q.lower().replace("ё", "е")
    # Share the same task classifier used by prompt guidance so tool availability
    # cannot drift from the behavior instructions shown to the model.
    task_profile = detect_task_profile(low)
    app_build_request = (
        task_profile == "appgen" or _is_creation_request(low, _APP_BUILD_TERMS)
    )
    creative_output_request = (
        task_profile == "studio" or _is_creation_request(low, _CREATIVE_OUTPUT_TERMS)
    )
    is_game = any(k in low for k in ("игр", "майнкрафт", "minecraft", "game", "игровой мост"))
    game_tools = {"game_connect", "game_command", "game_status", "game_disconnect"}
    filtered = tools if is_game else [
        t for t in tools if (t.get("function") or {}).get("name") not in game_tools
    ]
    install_requested = bool(_SOFTWARE_INSTALL.search(low.strip())) and not _SOFTWARE_NEGATION.search(low)
    compares_catalog = bool(re.search(r"\b(?:сравни|compare)\s+" + _SOFTWARE_TARGET, low))
    search_requested = install_requested or compares_catalog or bool(_SOFTWARE_SEARCH.search(low))
    software_tools = set()
    if search_requested:
        software_tools.add("find_software")
    if install_requested:
        software_tools.add("install_software")
    if _SOFTWARE_CHECK.search(low):
        software_tools.add("check_software")
    if _SOFTWARE_OPEN.search(low.strip()) and not _SOFTWARE_OPEN_NEGATION.search(low):
        software_tools.add("open_software")
    filtered = [t for t in filtered if (t.get("function") or {}).get("name")
                not in {"find_software", "install_software", "check_software", "open_software"} - software_tools]
    if len(filtered) <= 22:
        return filtered
    keep = set(base_tools) | software_tools
    if any(term in low for term in ("прочитай страницу", "прочитай сайт", "прочитай по ссылке", "read page",
                                    "read the page", "summarize the page", "https://")):
        keep.add("read_public_page")
    if any(term in low for term in ("фишинг", "проверь сайт", "проверь ссылку", "скрытые команды", "check website")):
        keep.update({"check_url", "inspect_web_page"})
    if any(term in low for term in ("скачай", "загрузи файл по ссылке", "download")):
        keep.add("download_checked")
    if "prompt_id" in low or "задание comfyui" in low:
        keep.add("studio_collect_result")
    if any(term in low for term in ("ролевой стол", "днд", "d&d", "sillytavern")):
        keep.update({"sillytavern", "sillytavern_probe_model", "sillytavern_table"})
    if has_attachments:
        keep.update({"office", "analyze_code", "files"})
    # Офисные документы и shell подключаем только по явному намерению, чтобы
    # 7B-модель не дёргала office confirm на разговорных репликах.
    if any(k in low for k in (
        "word", "docx", "excel", "xlsx", "pptx", "pdf", "таблиц",
        "документ", "презентац", "ворд", "эксель", "отчет", "отчёт",
        "office", "офис",
    )):
        keep.add("office")
    if any(k in low for k in (
        "терминал", "консол", "powershell", "cmd", "bash", "shell",
        "скрипт", "выполни команд", "запусти команд", "пинг", "ping",
        "ipconfig", "netstat", "реестр",
    )):
        keep.update({"run_shell", "run_powershell"})
    # Игры включаются ТОЛЬКО по явному запросу
    if is_game:
        keep.update(game_tools)
        keep.add("game_coach")
    if any(k in low for k in ("игр", "сейв", "сохранен", "game_saves", "коуч")):
        keep.update({"game_saves", "game_coach"})
    if any(k in low for k in ("экран", "монитор", "скрин", "вид", "окн", "процесс", "сет", "соединен", "закрой", "блокир", "сон", "кофе", "не спи", "корзин", "клик", "нажми", "тема", "обои", "акцент", "панел", "реестр", "персонал", "автозапуск", "автостарт", "инвентаризац", "установленн", "installed app", "настроен ос", "операционн", "firewall", "брандмауэр", "антивирус", "defender", "ufw", "firewalld", "защит", "служб", "service", "драйвер", "устройств", "политик ос", "перевод", "переведи", "translate", "палитр", "быстрая команд", "яркость", "подсветк", "обуч", "гид", "покажи как", "teach", "таймер", "остров", "компьютер", "пк", "выключ", "перезагруз", "спящ", "screen", "lock", "sleep")):
        keep.update({"screen_events", "list_connections", "close_process", "lock_screen", "sleep_pc", "empty_recycle_bin", "gui_agent", "setup_autostart", "os_personalize", "os_control", "os_backup", "system_informer", "translate_screen", "quick_command", "game_coach", "set_brightness", "teach_me_guide", "keep_awake", "island_timer"})
    if any(k in low for k in ("громк", "звук", "микшер", "тише", "громче", "mute", "заглуш", "volume", "sound", "audio")):
        keep.update({"set_volume", "app_volume_mixer", "music_control"})
    if any(k in low for k in ("почт", "письм", "mail", "gmail", "email", "яндекс", "ящик", "отправ")):
        keep.update({"mail", "gmail"})
    if any(k in low for k in ("телеграм", "telegram", "дискорд", "discord", "мессендж", "шлюз", "сообщени", "a2a")):
        keep.update({"telegram", "discord", "gateway_status", "gateway_dispatch", "a2a_send"})
    if any(k in low for k in ("синхрон", "перенос", "бандл", "bundle", "exo", "кластер", "узел", "распредел", "другой пк")):
        keep.update({"sync_status", "sync_prepare_bundle", "exo_status", "exo_dispatch"})
    _prog_create = any(
        v in low for v in (
            "созда", "напиш", "сдела", "разработ", "собер", "постро",
            "генерир", "сгенер", "наброс", "create", "write", "build", "make", "develop", "generate",
        )
    ) and any(
        t in low for t in (
            "програм", "утилит", "калькулятор", "трекер", "бот", "парсер",
            "генератор", "конвертер", "инструмент", "модуль", "program",
            "utility", "calculator", "software", "app",
        )
    )
    if not _is_generic_code_question(low) and (
        task_profile == "code"
        or (_prog_create and not app_build_request)
        or any(k in low for k in (
            "код", "скрипт", "python", "питон", "провер", "вирус", "ссылк",
            "url", "безопас", "песочниц", "навык", "skill", "mcp", "cli",
            "наук", "научн", "пакет", "библиотек", "аудит", "надзирател",
            "страж", "guard", "whitelist", "белый спис", "белые спис",
            "белых спис", "белом спис", "белым спис", "ревью", "gate",
            "архитект", "карта", "баг", "охот", "подбер", "установ",
            "code", "script", "function", "bug", "error", "refactor",
        ))
    ):
        keep.update({"analyze_code", "bug_hunters", "code_review_gate", "code_action", "code_agent", "sandbox_run", "sandbox_python", "sandbox_list", "sandbox_files", "sandbox_status", "sandbox_verify_patch", "check_url", "inspect_web_page", "reverse_audit", "codebase_security_audit", "supervisor_guard_status", "supervisor_adapt_whitelist", "list_skills", "skill_forge", "mcp_bridge", "cli_hands", "sci_packages", "archmap_status", "archmap_generate", "helix_status", "helix_pii_scan", "helix_guardrail_check", "helix_harden_audit", "vault_secrets"})
    if any(k in low for k in ("helix", "хеликс", "немо", "nemo", "compass", "компас", "eval", "оцен", "метрик", "harden", "редтим", "redteam", "war-game", "джейлбрейк", "jailbreak", "инъекц", "промпт", "prompt", "pii", "утечк", "секрет", "сейф", "env", ".env", "парол", "токен", "ключ", "vault", "аноним", "обезлич", "трейс", "trace", "синтез", "датасет", "switchyard", "гардрейл", "guardrail", "bleu", "f1")):
        keep.update({"helix_status", "helix_pii_scan", "helix_guardrail_check", "helix_compass_analyze", "helix_eval_run", "helix_harden_audit", "helix_prompt_master", "helix_synth_dataset", "vault_secrets"})
    if app_build_request or (
        _prog_create and task_profile != "studio"
    ) or (
        task_profile not in {"studio", "code"}
        and any(k in low for k in (
            "приложен", "сайт", "веб", "витрин", "дизайн", "интерфейс",
            "ui_ux", "ui/ux", "верст", "макет", "платеж",
            "оплат", "фикс", "исправ", "логи", "журнал", "штамп",
            "slop", "unslop", "красив",
        ))
    ):
        keep.update({"ui_ux_design", "design_unslop", "appgen_generate", "appgen_list", "appgen_status", "appgen_autofix", "appgen_branch", "appgen_files", "appgen_inspect", "appgen_iterate", "appgen_logs", "appgen_open", "appgen_payment_snippet", "appgen_revision_diff", "appgen_rollback", "appgen_stop", "appgen_style"})
    if creative_output_request or _is_studio_operation(low) or any(k in low for k in ("картинк", "рису", "изображ", "фото", "видео", "ролик", "музык", "книг", "рассказ", "галере", "истори", "стил", "голос", "озвуч", "moneyprinter", "tts", "клон", "трек", "плеер", "песн", "диктов", "draw", "image", "picture", "video", "music", "song")):
        keep.update({"studio_generate_image", "studio_text", "studio_video", "studio_movie", "studio_status", "studio_book", "studio_engine", "studio_gallery", "studio_history", "studio_collect_result", "studio_style_list", "studio_style_delete", "studio_style_save", "voice_studio", "music_now_playing", "music_control", "music_search_play", "voice_dictation", "app_volume_mixer"})
    if any(k in low for k in ("аватар", "3d", "vrm", "glb", "gltf", "stl", "obj", "cad", "чертёж", "чертеж", "фланец", "шестерн", "болт", "корпус", "кружк", "печат", "спрайт", "рендер", "персонаж", "личност", "роль", "персон", "импорт")):
        keep.update({"avatar_list", "avatar_select", "avatar_add_file", "avatar_add_folder", "avatar_remove", "avatar_render", "cad_model_3d", "persona_list", "persona_set", "persona_off", "persona_import", "persona_delete"})
    if any(k in low for k in ("компан", "system_informer", "system informer", "informer", "sillytavern", "таверн", "ouroboros", "ороборос", "ураборос", "winhance", "винханс", "твик", "утилита windows", "настроен", "парк", "отлож")):
        keep.update({"system_informer", "sillytavern", "sillytavern_probe_model", "sillytavern_table", "ouroboros", "winhance", "companion_life_status", "companion_mood", "park_resume"})
    if any(k in low for k in ("чист", "диск", "место", "дубликат", "мусор", "хвост", "удален", "краш", "сбо", "дамп", "crash", "ваканс", "работ", "резюме", "hh", "n8n", "браузер", "browser", "playwright", "хромиум", "chromium", "воркфлоу", "сценари", "цепочк", "триггер", "автомат", "канбан", "kanban", "доск", "clean", "disk")):
        keep.update({"cleanup_status", "cleanup_report", "cleanup_disk_top", "cleanup_duplicates", "cleanup_temp", "cleanup_leftovers_scan", "cleanup_leftovers_clean", "cleanup_crash", "job_search", "n8n", "n8n_run_configured", "workflow_builder", "workflow_kanban", "browser_search", "browser_status", "browser_install"})
    if any(k in low for k in ("модел", "оллам", "ollama", "gguf", "llamacpp", "llama.cpp", "мозг", "brain", "vram", "видеопамят", "квантов", "quant", "дообуч", "обучен", "finetune", "маршрут", "роут", "движок", "нейросет", "выгруз", "освобод", "мастер")):
        keep.update({"models_status", "models_recommend", "models_install", "models_select", "models_quant_plan", "models_quantize", "models_remove", "models_set_route", "models_setup_engine", "models_wizard", "brain_info", "brain_ipw", "brain_route", "brain_adaptive_status", "brain_finetune_check", "brain_finetune_plan", "brain_finetune_prepare", "brain_finetune_run", "brain_release_vram", "cores_status", "cores_health", "cores_control"})
    if any(k in low for k in ("rag", "раг", "папк", "документ", "индекс", "цитат", "разум", "память", "запомн", "иде", "саморазвит", "самоанализ", "граф", "связ", "сущност", "дайджест", "итог", "обо мне", "помни", "факт", "привыч")):
        keep.update({"mind", "knowledge_graph", "folder_rag", "daily_digest"})
    if any(k in low for k in ("не беспоко", "тихие час", "пауза", "отдохн", "перерыв", "передыш", "companion", "забот", "жизн")):
        keep.update({"companion_life_status", "companion_mood", "park_resume"})
    if any(k in low for k in ("бэкап", "откат", "резерв", "backup", "rollback", "roll back", "восстанов", "restore")):
        keep.update({"noah_backup", "os_backup", "game_saves", "appgen_rollback"})

    selected = [t for t in filtered if (t.get("function") or {}).get("name") in keep]
    return selected or filtered[:22]


def detect_task_profile(text: str) -> str:
    """Определить профиль задачи для адаптивной маршрутизации Stage 3.1."""
    raw_t = str(text or "")
    if len(raw_t) > 1800:
        raw_t = raw_t[:1400] + "\n" + raw_t[-400:]
    low = raw_t.lower().replace("ё", "е")
    app_domain_mentioned = any(term in low for term in _APP_BUILD_TERMS)
    app_creation = _is_creation_request(low, _APP_BUILD_TERMS)
    app_operation = app_domain_mentioned and any(
        term in low for term in _APPGEN_ACTION_TERMS
    )
    if app_creation or app_operation:
        return "appgen"
    if _is_creation_request(low, _CREATIVE_OUTPUT_TERMS) or _is_studio_operation(low) or any(
        k in low for k in ("картинк", "нарисуй", "сгенерируй видео", "книг", "комикс")
    ):
        return "studio"
    if any(k in low for k in ("документ", "pdf", "docx", "поиск по файлам", "rag", "таблиц")):
        return "rag"
    if any(k in low for k in ("план", "декомпоз", "архитектур", "агент", "схема")):
        return "planner"
    if not _is_generic_code_question(low) and (
        any(k in low for k in _CODE_TASK_MARKERS)
        or (
            any(v in low for v in (
                "созда", "напиш", "сдела", "разработ", "собер", "генерир",
                "create", "write", "build",
            ))
            and any(t in low for t in (
                "програм", "утилит", "калькулятор", "трекер", "бот", "парсер",
                "program", "utility", "calculator", "app",
            ))
        )
    ):
        return "code"
    return "chat"


def task_profile_guidance(profile: str, language: str = "ru") -> str:
    """Give focused chat behavior for existing app/code/studio tools and confirmations."""
    profile = str(profile or "").strip().lower()
    if profile not in {"appgen", "studio", "code"}:
        return ""
    is_ru = str(language or "ru").lower().startswith("ru")
    guidance = {
        "appgen": (
            "Создание приложений: обозначь шаблон и объём, спроси только о критически "
            "недостающих деталях. Работай через Appgen в чате; создание, правка, откат "
            "и запуск — лишь после системного подтверждения. Не заявляй результат до "
            "ответа инструмента."
            if is_ru else
            "For app creation, state template and scope briefly; ask only for critical "
            "missing details. Use Appgen in chat; create, edit, roll back, or launch only "
            "after system approval. Claim success only after the tool result."
        ),
        "studio": (
            "Для творческой задачи используй подходящий инструмент Studio прямо из чата. "
            "Перед ресурсоёмкой генерацией кратко укажи промпт и ключевые параметры; "
            "дождись системного подтверждения и результата, не обещай готовый артефакт заранее."
            if is_ru else
            "For creative work, use the relevant Studio tool from chat. Before resource-heavy "
            "generation, briefly state the prompt and key settings; wait for system confirmation "
            "and the tool result before claiming an artifact is ready."
        ),
        "code": (
            "Для программирования уточни рабочую папку, если она не ясна; при необходимости "
            "сначала предложи план через code_agent. Не выдавай план или проверку за изменение "
            "файлов. Код и команды выполняй только доступным инструментом и после обязательного "
            "подтверждения."
            if is_ru else
            "For programming, clarify the workspace if unclear; use code_agent for a plan when "
            "useful. Never present a plan or check as a file change. Execute code or commands "
            "only through available tools and required approval."
        ),
    }
    return guidance[profile]


def task_guidances_for_query(text: str, language: str = "ru") -> list[str]:
    """Return relevant guidance blocks for compound app, creative, and code tasks."""
    low = str(text or "").lower().replace("ё", "е")
    primary = detect_task_profile(low)
    profiles = [primary] if primary in {"appgen", "studio", "code"} else []
    if primary == "appgen" and _is_creation_request(low, _CREATIVE_OUTPUT_TERMS):
        profiles.append("studio")
    if primary in {"appgen", "studio"} and any(
        marker in low for marker in _CODE_TASK_MARKERS
    ):
        profiles.append("code")
    return [task_profile_guidance(profile, language) for profile in profiles]


def should_use_agent_pool(text: str, message: dict | None = None) -> tuple[bool, str]:
    """Определить, требует ли запрос декомпозиции через Planner + AgentPool."""
    raw = str(text or "").strip()
    if not raw:
        return False, ""
    msg = message or {}
    if bool(msg.get("agent_mode")):
        return True, raw
    low = raw.lower().replace("ё", "е")
    for prefix in ("/agent ", "/план ", "агент:", "план-задача:", "agent:"):
        if low.startswith(prefix):
            return True, raw[len(prefix):].strip()
    # Авто-триггер только на явных многошаговых цепочках из 2+ разных глаголов действий
    multi_triggers = (
        "спланируй и выполни",
        "декомпозируй",
        "проанализируй и посчитай",
        "исследуй и проверь",
    )
    if any(tr in low for tr in multi_triggers):
        return True, raw
    return False, ""


def run_agent_pool_in_chat(
    core: Any,
    goal: str,
    *,
    profile: str = "default",
    tier: str = "owner",
) -> str | None:
    """Выполнить многошаговую задачу через Planner + AgentPool прямо из чата."""
    pool = getattr(core, "_agent_pool", None)
    if pool is None or not goal:
        return None
    try:
        from noah.agents import AgentBudget
        task = pool.run_task(
            goal,
            profile=profile,
            tier=tier,
            budget=AgentBudget(max_steps=8, allow_confirm_actions=False),
            use_llm=True,
        )
        bus = getattr(core, "_bus", None)
        if bus is not None:
            try:
                bus.send({"type": "agents.status", "ok": True,
                          "pool": pool.status_snapshot(limit=12)})
            except Exception:
                pass
        lines = [f"**План выполнен ({task.task_id}, статус: {task.status})**"]
        done_steps = []
        for st in task.steps:
            mark = "✓" if st.status == "done" else ("⏳" if st.status == "waiting_confirm" else "•")
            lines.append(f"{mark} `[{st.role}]` {st.goal} — {st.status}")
            if st.status == "done" and st.output:
                done_steps.append(f"{st.goal}: {st.output[:120]}")
        if task.final_answer:
            lines.append("\n" + task.final_answer)
        # Авто-предложение нового навыка при >=2 успешных шагах
        if len(done_steps) >= 2:
            try:
                from noah.skill_forge import SkillForge
                ok_s, draft, _err = SkillForge().suggest_from_session([goal] + done_steps)
                if ok_s and draft is not None:
                    lines.append(
                        f"\n💡 *Можно сохранить как переиспользуемый навык `{draft.slug}` "
                        f"во вкладке Поиск и агенты → SkillForge.*"
                    )
            except Exception:
                pass
        return "\n".join(lines)
    except Exception:
        return None
