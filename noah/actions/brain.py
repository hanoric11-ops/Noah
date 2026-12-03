"""Действия Ной: адаптивный мозг (оптимизация §6).

Выбор модели по типу задачи (план §6 «Оптимизация модели»):
простые задачи → glm, сложные → qwen, код → llama3. Реализация —
в Router.routes (brains.routes в config.json). Действие
`brain_route` — просмотр/применение адаптивной ротации.
"""
from noah.actions import Action, register


def _router():
    from noah.brains import Router
    return Router()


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


def brain_finetune_plan(vram_gb: float = 5.5) -> str:
    """Подобрать профиль квантования (Model-Optimizer) и QLoRA (Unsloth) под VRAM."""
    from noah.mind.finetune import recommend_qlora_plan
    p = recommend_qlora_plan(vram_gb)
    return (
        f"План QLoRA/Model-Optimizer (бюджет {p['vram_budget_gb']} ГБ VRAM):\n"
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
) -> str:
    """Собрать DLP-очищенный датасет и скрипт train_unsloth.py в data/mind/finetune/."""
    from noah.mind.finetune import export_sft_dataset
    res = export_sft_dataset(
        vram_gb=vram_gb,
        fmt=fmt,
        include_skills=bool(include_skills),
    )
    return (
        f"Пакет дообучения подготовлен ({res['format']}):\n"
        f"• Принято примеров: {res['accepted']} из {res['candidates']} "
        f"(отсечено DLP: {res['dropped_dlp']}, коротких: {res['dropped_short']})\n"
        f"• Датасет: {res['dataset_path']}\n"
        f"• Скрипт: {res['script_path']}\n"
        f"• Целевой GGUF: {res['plan']['export_gguf']} (~{res['plan']['est_peak_vram_gb']} ГБ VRAM)"
    )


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
    name="brain_finetune_plan",
    description="Подобрать профиль QLoRA и квантования (Unsloth/Model-Optimizer) под бюджет VRAM.",
    parameters={
        "type": "object",
        "properties": {
            "vram_gb": {"type": "number", "description": "Бюджет видеопамяти в ГБ (по умолчанию 5.5)", "default": 5.5},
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
        },
        "required": [],
    },
    risk="confirm",
    func=brain_finetune_prepare,
))
