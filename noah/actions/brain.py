"""Действия Ной: адаптивный выбор модели.

Выбор модели по типу задачи: простые задачи, сложные рассуждения, код и т.д.
Реализация — в Router.routes (brains.routes / brains.task_models в config.json).
Действие `brain_route` — просмотр/применение адаптивной ротации.
"""
from noah.actions.registry import Action, register


def _router():
    from noah.brains import Router
    from noah.config import load
    cfg = load() or {}
    return Router(cfg.get("brains"), cfg.get("privacy"), helix_cfg=cfg.get("helix"))


def brain_route(task: str, apply: bool = False) -> str:
    """Адаптивный выбор модели по типу задачи (safe).

    Показывает, какая модель подошла бы для задачи (task), и
    (при apply=True) переключает локальную модель. routes из
    brains.routes: {simple: ..., complex: ..., code: ...}.
    """
    router = _router()
    sel = router.model_for_task(str(task or ""))
    lines = [f"Мозг-адаптер: задача — {sel['task']}, модель — "
             f"{sel['model'] or 'не определена'} (источник: {sel['source']})."]
    if router.routes:
        lines.append("routes: " + ", ".join(
            f"{k}→{v}" for k, v in sorted(router.routes.items())))
    if apply and sel["source"] == "routes":
        lines.append(router.route_task(str(task or "")))
    return "\n".join(lines)


def brain_info() -> str:
    """Информация о мозгах: модель, роли, routes (safe)."""
    router = _router()
    info = router.info()
    lines = [f"Мозг: локальная модель — {info['local_model'] or 'не задана'}, "
             f"чат — {info['chat_model'] or '—'}, route_mode — {info['route_mode']}."]
    if info["routes"]:
        lines.append("routes: " + ", ".join(
            f"{k}→{v}" for k, v in sorted(info["routes"].items())))
    if info["roles"]:
        lines.append("роли: " + ", ".join(
            f"{k}→{v}" for k, v in sorted(info["roles"].items())))
    try:
        from noah.ipw import get_tracker
        lines.append(get_tracker().format_report(budget_gb=info.get("vram_budget_gb", 5.5)))
    except Exception:
        pass
    return "\n".join(lines)


def brain_ipw() -> str:
    """Сводка IPW (скорость, энергия и запас VRAM 5–6 ГБ)."""
    try:
        from noah.config import load as load_cfg
        from noah.ipw import get_tracker
        cfg = load_cfg()
        budget = float(((cfg.get("brains") or {}).get("vram_budget_gb")) or 5.5)
        return get_tracker().format_report(budget_gb=budget)
    except Exception as exc:
        return f"IPW недоступен: {exc}"


def brain_adaptive_status(profile: str = "chat", query: str = "") -> str:
    """Адаптивный подбор модели для профиля задачи (chat/code/appgen/studio/rag/planner)."""
    from noah.ipw import recommend_model_for_task
    from noah.loadguard import is_unlimited_heavy_mode
    r = recommend_model_for_task(profile or "chat", query=query)
    unlim = is_unlimited_heavy_mode()
    return (
        f"Адаптивный мозг [{r['profile']}]: бэкенд={r['backend']} ({r['provider']}), "
        f"модель={r['model'] or 'auto'}, режим={r['mode']}, "
        f"безлимитный режим={'ВКЛ' if unlim else 'выкл'}.\n"
        f"Причина: {r['reason']}"
    )


def brain_release_vram() -> str:
    """Выгрузить локальную LLM (llama-server / Ollama), освободив VRAM под Студию."""
    from noah.loadguard import release_vram_for_studio
    res = release_vram_for_studio()
    return str(res.get("message") or "VRAM освобождена.")


def brain_finetune_plan(vram_gb: float = 5.5, unlimited: bool = False) -> str:
    """Подобрать профиль квантования и QLoRA под бюджет VRAM."""
    from noah.mind.finetune import recommend_qlora_plan
    p = recommend_qlora_plan(vram_gb, unlimited=bool(unlimited))
    return (
        f"План квантования и QLoRA (бюджет {p['vram_budget_gb']} ГБ VRAM):\n"
        f"• Базовая модель: {p['base_model']} ({p['quantization']})\n"
        f"• LoRA rank={p['lora_r']}, alpha={p['lora_alpha']}, seq_len={p['max_seq_len']}, "
        f"batch={p['batch_size']}x{p['grad_accum']}\n"
        f"• Оценка пика VRAM: ~{p['est_peak_vram_gb']} ГБ, экспорт: GGUF {p['export_gguf']}\n"
        f"• Примечание: {p['notes']}"
    )


def brain_finetune_prepare(
    vram_gb: float = 5.5,
    fmt: str = "sharegpt",
    include_skills: bool = True,
    include_journal: bool = True,
    unlimited: bool = False,
) -> str:
    """Собрать DLP-очищенный датасет и скрипт train_unsloth.py в data/mind/finetune/."""
    from noah.mind.finetune import export_sft_dataset
    res = export_sft_dataset(
        vram_gb=vram_gb,
        fmt=fmt,
        include_skills=bool(include_skills),
        include_journal=bool(include_journal),
        unlimited=bool(unlimited),
    )
    return (
        f"Пакет дообучения подготовлен ({res['format']}):\n"
        f"• Принято примеров: {res['accepted']} из {res['candidates']} "
        f"(отсечено DLP: {res['dropped_dlp']}, коротких: {res['dropped_short']})\n"
        f"• Датасет: {res['dataset_path']}\n"
        f"• Скрипт: {res['script_path']}\n"
        f"• Целевой GGUF: {res['plan']['export_gguf']} (~{res['plan']['est_peak_vram_gb']} ГБ VRAM)"
    )


def brain_finetune_check() -> str:
    """Проверить GPU, VRAM, WSL2 (на Windows) и библиотеки Unsloth/TRL."""
    from noah.mind.finetune import check_finetune_environment
    env = check_finetune_environment()
    lines = [
        f"Готовность дообучения (Unsloth/QLoRA): {env['ready_mode']} — {env['summary']}",
        f"• ОС: {env['os']} · GPU: {env.get('gpu_name') or 'не обнаружена'} · VRAM: {env.get('vram_total_gb', 0)} ГБ",
        f"• CUDA: {'да' if env.get('cuda_available') else 'нет'} · WSL2: {env.get('wsl2_status', 'n/a')}",
        "• Пакеты: " + ", ".join(f"{k}={'OK' if v else 'нет'}" for k, v in (env.get("packages") or {}).items()),
    ]
    if env.get("install_hint"):
        lines.append(f"• Установка: {env['install_hint']}")
    return "\n".join(lines)


def brain_finetune_run(script_path: str = "", use_wsl: bool = False, dry_run: bool = False) -> str:
    """Запустить сгенерированный скрипт дообучения Unsloth/QLoRA."""
    from noah.mind.finetune import launch_finetune
    res = launch_finetune(script_path=script_path, use_wsl=bool(use_wsl), dry_run=bool(dry_run))
    return str(res.get("message") or res)


register(Action(
    name="brain_route",
    description="Адаптивный выбор модели мозга по типу задачи (план §6).",
    parameters={
        "type": "object",
        "properties": {
            "task": {"type": "string", "description": "Текст задачи/запроса."},
            "apply": {"type": "boolean", "description": "Переключить модель (по routes).", "default": False},
        },
        "required": ["task"],
    },
    risk="safe",
    func=brain_route,
))

register(Action(
    name="brain_info",
    description="Информация о мозге: модель, роли, адаптивные routes, IPW и VRAM.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=brain_info,
))

register(Action(
    name="brain_ipw",
    description="Метрики IPW (tok/s, энергия, задержка) и проверка бюджета VRAM 5–6 ГБ.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=brain_ipw,
))

register(Action(
    name="brain_adaptive_status",
    description="Показать адаптивный выбор модели для профиля задачи (chat/code/appgen/studio/rag/planner).",
    parameters={
        "type": "object",
        "properties": {
            "profile": {"type": "string", "description": "Профиль: chat, code, appgen, studio, rag, planner.", "default": "chat"},
            "query": {"type": "string", "description": "Пример запроса для оценки сложности.", "default": ""},
        },
        "required": [],
    },
    risk="safe",
    func=brain_adaptive_status,
))

register(Action(
    name="brain_release_vram",
    description="Освободить видеопамять (выгрузить локальную LLM / llama-server под Студию).",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="confirm",
    func=brain_release_vram,
))

register(Action(
    name="brain_finetune_plan",
    description="Подобрать профиль QLoRA и квантования под бюджет VRAM.",
    parameters={
        "type": "object",
        "properties": {
            "vram_gb": {"type": "number", "description": "Бюджет видеопамяти в ГБ (по умолчанию 5.5)", "default": 5.5},
            "unlimited": {"type": "boolean", "description": "Снять потолки rank/seq_len.", "default": False},
        },
        "required": [],
    },
    risk="safe",
    func=brain_finetune_plan,
))

register(Action(
    name="brain_finetune_prepare",
    description="Подготовить DLP-очищенный SFT-датасет (JSONL) и скрипт train_unsloth.py (без запуска обучения).",
    parameters={
        "type": "object",
        "properties": {
            "vram_gb": {"type": "number", "description": "Бюджет VRAM в ГБ", "default": 5.5},
            "fmt": {"type": "string", "description": "Формат датасета: sharegpt или chatml", "default": "sharegpt"},
            "include_skills": {"type": "boolean", "description": "Добавить примеры системных навыков SKILL.md", "default": True},
            "include_journal": {"type": "boolean", "description": "Добавить факты и уроки из памяти/журнала", "default": True},
            "unlimited": {"type": "boolean", "description": "Снять потолок примеров и эпох обучения", "default": False},
        },
        "required": [],
    },
    risk="confirm",
    func=brain_finetune_prepare,
))

register(Action(
    name="brain_finetune_check",
    description="Проверить совместимость GPU, CUDA, WSL2 и пакетов Unsloth/QLoRA.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=brain_finetune_check,
))

register(Action(
    name="brain_finetune_run",
    description="Запустить подготовленный скрипт дообучения Unsloth/QLoRA (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "script_path": {"type": "string", "description": "Путь к train_unsloth.py (пусто — по умолчанию)."},
            "use_wsl": {"type": "boolean", "description": "Запустить внутри WSL2 на Windows.", "default": False},
            "dry_run": {"type": "boolean", "description": "Только проверить команду без запуска.", "default": False},
        },
        "required": [],
    },
    risk="confirm",
    func=brain_finetune_run,
))
