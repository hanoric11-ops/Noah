"""Действия Ноя: управление локальными моделями.

Доступные действия:
  • `models_recommend` — сверка с железом + рекомендации моделей;
  • `models_install`   — скачать модель в корень программы (confirm,
                          прогресс по закону dlman в панели);
  • `models_select`    — выбрать модель как основную локальную (confirm);
  • `models_set_route` — route-mode: local_only / cloud_first / local_first
                          (отказ от облачных или наоборот);
  • `models_status`    — состояние: что установлено, что выбрано,
                          работает ли llama.cpp сервер;
  • `models_wizard`    — запустить визард первого запуска.

Примечание: скачивание модели — тяжёлая сетевая операция; по
зону ДПИ это не отправка данных, а приём — но по правилам actions
ипотека confirm (изменяет систему и потребляет ресурсы).
"""
from noah.actions.registry import Action, register


def models_status() -> str:
    """Состояние моделей: установлено, выбрано, сервер (safe)."""
    from noah.modelstore import (installed_models, model,
                                 selected_model_id, status_line)
    from noah.llama_server import health
    lines = [status_line()]
    for m in installed_models():
        spec = model(m.model_id)
        label = spec.name if spec is not None else (m.name or m.model_id)
        lines.append(f"  · {label}: {m.size_gb:.1f} ГБ "
                     f"{'(выбрана)' if m.selected else '(не выбрана)'}")
    if selected_model_id():
        h = health()
        flv = h.get("flavor") or "stock"
        bld = f" b{h['build']}" if h.get("build") else ""
        lines.append(f"llama.cpp сервер: binary={h['binary'] or 'не найден'} ({flv}{bld}) · "
                     f"работает={'да' if h['running'] else 'нет'} · порт {h['port']}")
    else:
        lines.append("llama.cpp сервер: локальная модель не выбрана")
    return "\n".join(lines)


def models_setup_engine(force: bool = False) -> str:
    """Скачать и установить адаптивный форк PrismML-Eng/llama.cpp под ОС и GPU (confirm)."""
    from noah.llama_server import download_prismml_server
    exe = download_prismml_server(force=bool(force))
    return f"Форк PrismML llama.cpp установлен: {exe} (готов для Qwen3 и Ternary-Bonsai 2.5 27B Q2_0)."


def models_recommend() -> str:
    """Рекомендации моделей по железу (safe)."""
    from noah.modelstore import hardware_line, recommend
    plan = {
        "hardware_line": hardware_line(),
        "recommendations": [
            (spec.name, reason, spec.size_gb) for spec, reason in recommend()
        ],
    }
    lines = [f"Железо: {plan['hardware_line']}"]
    for i, (name, reason, size) in enumerate(plan["recommendations"], 1):
        lines.append(f"{i}. {name} ({size:.1f} ГБ) — {reason}")
    if not plan["recommendations"]:
        lines.append("Модели не подходят по железу — используйте облачные мозги.")
    return "\n".join(lines)


def models_install(model_id: str) -> str:
    """Скачать модель в корень программы (confirm)."""
    from noah.modelstore import install, is_custom_source, model
    spec = model(model_id)
    if spec is None and not is_custom_source(model_id):
        return f"Нет такой модели в каталоге: {model_id}"
    try:
        path = install(model_id)
    except Exception as exc:
        return f"Не удалось скачать модель {model_id}: {exc}"
    label = spec.name if spec is not None else path.name
    result = (f"Модель {label} скачана в папку моделей: "
              f"{path} ({path.stat().st_size / (1 << 30):.1f} ГБ)")
    from noah.llama_server import download_prismml_server, find_server_binary
    if find_server_binary() is None:
        try:
            download_prismml_server()
        except Exception as exc:
            return (f"{result}\nНе удалось установить llama.cpp: {exc}. "
                    "Файл модели сохранён. Повторите установку движка через models_setup_engine.")
        result += "\nДвижок llama.cpp установлен."
    return result


def models_select(model_id: str, route_mode: str = "local_first") -> str:
    """Выбрать модель как основную локальную (confirm)."""
    from noah.modelstore import is_installed, model, select
    spec = model(model_id)
    if spec is None:
        if not is_installed(model_id):
            return f"Нет такой модели в каталоге: {model_id}"
    elif not is_installed(model_id):
        return f"Модель {spec.name} ещё не установлена — сначала скачайте"
    return select(model_id, route_mode=route_mode)


def models_remove(model_id: str) -> str:
    """Удалить модель с диска (confirm)."""
    from noah.modelstore import is_installed, model, remove
    spec = model(model_id)
    if spec is None and not is_installed(model_id):
        return f"Нет такой модели в каталоге: {model_id}"
    return remove(model_id)


def models_set_route(mode: str) -> str:
    """Переключить маршрут мозгов (confirm): local_only / cloud_first / local_first."""
    from noah.config import load as _load_cfg, save as _save_cfg
    valid = ("local_only", "cloud_first", "local_first")
    if mode not in valid:
        return f"Неверный режим: {mode} — нужен один из {valid}"
    cfg = _load_cfg()
    brains = cfg.setdefault("brains", {})
    brains["route_mode"] = mode
    _save_cfg(cfg)
    label = {
        "local_only": "только локальные модели (облачные выключены)",
        "cloud_first": "сначала облако, локальное в резерве",
        "local_first": "сначала локально, облако в резерве",
    }[mode]
    return f"Маршрут мозгов: {mode} — {label}"


def models_wizard() -> str:
    """Запустить визард первого запуска (confirm)."""
    from noah.firstrun import run_wizard
    plan = run_wizard()
    return plan["message"]


register(Action(
    name="models_status",
    description="Состояние локальных моделей и llama.cpp сервера.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=models_status,
))

register(Action(
    name="models_recommend",
    description="Рекомендации локальных моделей по железу пользователя.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=models_recommend,
))

register(Action(
    name="models_install",
    description="Скачать локальную модель в корень программы.",
    parameters={
        "type": "object",
        "properties": {"model_id": {"type": "string",
                                    "description": "ID модели из каталога."}},
        "required": ["model_id"],
    },
    risk="confirm",
    func=models_install,
))

register(Action(
    name="models_select",
    description="Выбрать локальную модель как основную (без Ollama).",
    parameters={
        "type": "object",
        "properties": {
            "model_id": {"type": "string", "description": "ID модели."},
            "route_mode": {"type": "string",
                           "description": "local_first / cloud_first / local_only.",
                           "default": "local_first"},
        },
        "required": ["model_id"],
    },
    risk="confirm",
    func=models_select,
))

register(Action(
    name="models_remove",
    description="Удалить локальную модель с диска.",
    parameters={
        "type": "object",
        "properties": {"model_id": {"type": "string", "description": "ID модели."}},
        "required": ["model_id"],
    },
    risk="confirm",
    func=models_remove,
))

register(Action(
    name="models_set_route",
    description="Маршрут мозгов: только локальные / только облачные.",
    parameters={
        "type": "object",
        "properties": {"mode": {"type": "string",
                                "description": "local_only / cloud_first / local_first."}},
        "required": ["mode"],
    },
    risk="confirm",
    func=models_set_route,
))

register(Action(
    name="models_wizard",
    description="Визард первого запуска: железо → модель → установка.",
    parameters={"type": "object", "properties": {}},
    risk="confirm",
    func=models_wizard,
))

register(Action(
    name="models_setup_engine",
    description="Скачать и установить адаптивный бинарник PrismML-Eng/llama.cpp "
                "(CUDA 12.4 / Vulkan / CPU под Windows и Linux) для обычных GGUF и "
                "Ternary-Bonsai-2.5-27B Q2_0.",
    parameters={
        "type": "object",
        "properties": {"force": {"type": "boolean", "description": "Переустановить поверх."}},
    },
    risk="confirm",
    func=models_setup_engine,
))


def models_quant_plan(params_b: float = 4.0, vram_gb: float = 5.5, ctx: int = 4096) -> str:
    """Подобрать оптимальное квантование GGUF под бюджет видеопамяти (safe)."""
    from noah.model_optimizer import recommend_quant_for_vram

    res = recommend_quant_for_vram(params_b=params_b, vram_gb=vram_gb, ctx=ctx)
    rec = res["recommended"]
    mode = (
        "целиком в VRAM"
        if res["fits_full_gpu"]
        else f"гибридно (~{res['est_gpu_offload_pct']}% слоёв в VRAM, остаток в ОЗУ)"
    )
    return (
        f"План квантования GGUF для модели {rec['params_b']}B при бюджете {res['budget_gb']} ГБ VRAM:\n"
        f"• Рекомендуемый квант: {rec['quant']} — {rec['total_vram_gb']} ГБ "
        f"(веса {rec['weights_gb']} ГБ + KV {rec['kv_cache_gb']} ГБ + 0.45 ГБ), {mode}\n"
        f"• Примечание: {rec['note']}"
    )


def models_quantize(input_path: str, quant: str = "Q4_K_M", output_path: str = "") -> str:
    """Квантовать локальную GGUF-модель через llama-quantize (confirm)."""
    from noah.model_optimizer import quantize_gguf

    _ok, msg = quantize_gguf(input_path=input_path, quant=quant, output_path=output_path)
    return msg


register(Action(
    name="models_quant_plan",
    description="Подобрать оптимальный формат квантования GGUF (Q2_K..Q8_0) под бюджет VRAM 5–6 ГБ.",
    parameters={
        "type": "object",
        "properties": {
            "params_b": {"type": "number", "description": "Размер модели в млрд параметров (напр. 4.0, 8.0, 27.0).", "default": 4.0},
            "vram_gb": {"type": "number", "description": "Бюджет видеопамяти в ГБ (по умолчанию 5.5).", "default": 5.5},
            "ctx": {"type": "integer", "description": "Размер контекста (по умолчанию 4096).", "default": 4096},
        },
        "required": [],
    },
    risk="safe",
    func=models_quant_plan,
))

register(Action(
    name="models_quantize",
    description="Квантовать GGUF-модель внутри каталога моделей через llama-quantize (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "input_path": {"type": "string", "description": "Путь к исходному .gguf внутри каталога моделей."},
            "quant": {"type": "string", "description": "Целевой квант: Q2_K, IQ3_M, Q3_K_M, Q4_K_M, Q5_K_M, Q6_K, Q8_0.", "default": "Q4_K_M"},
            "output_path": {"type": "string", "description": "Выходной путь .gguf (опционально).", "default": ""},
        },
        "required": ["input_path"],
    },
    risk="confirm",
    func=models_quantize,
))

