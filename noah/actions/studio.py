"""Внутренняя студия Ноя (требование №1): генерация фото/видео/текстов.

Студия — это фасад над локальными сервисами генерации. Сейчас
реализована фото-ветка через **ComfyUI** (https://github.com/comfyanonymous/ComfyUI),
локальный сервер генерации (обычно http://127.0.0.1:8188). ComfyUI
слушает localhost — supervisor пропускает (127.0.0.1 в whitelist).

Теги (из плана):
  - фото   — ComfyUI (SDXL/SD/Flux и т.п.) — через REST API;
  - текст  — мозг Ноя (облачный/локальный) — генерация текста/книг;
  - видео  — MoneyPrinterTurbo / LTX-Video — планируется, пока
             честный пропуск (нужен установленный сервис).

Действия:
  studio_status         — safe   : проверить доступность студии (ComfyUI).
  studio_generate_image — confirm: запустить генерацию фото (ComfyUI).
                          Требует подтверждение (съёмка ресурсов/моделей).
  studio_text           — safe   : генерация текста через мозг (честный
                          пропуск, если мозг не настроен).
  studio_video          — confirm: запустить видео-генерацию
                          (MoneyPrinterTurbo) — пока планируется.

Настройки из config.json → секция "studio":
  comfy_url    — адрес ComfyUI (default http://127.0.0.1:8188);
  model        — базовая модель-промпт (для шаблона workflow);
  timeout      — тайм-аут.

Если ComfyUI не запущен — честный пропуск с инструкцией, не ошибка.
"""
import json

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

from noah.actions import Action, register

DEFAULT_COMFY = "http://127.0.0.1:8188"


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    sec = (_load_cfg() or {}).get("studio") or {}
    comfy = str(sec.get("comfy_url") or (_load_cfg() or {}).get("studio_comfy_url")
                or DEFAULT_COMFY).rstrip("/")
    model = str(sec.get("model") or (_load_cfg() or {}).get("studio_model") or "").strip()
    timeout = int(sec.get("timeout") or 60)
    return {"comfy": comfy, "model": model, "timeout": timeout}


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, dict]:
    if requests is None:
        return False, {"error": "requests не установлен — студия недоступна."}
    url = cfg["comfy"] + path
    try:
        r = requests.request(method, url, json=kw.get("json"),
                             params=kw.get("params"), timeout=cfg["timeout"])
    except Exception as exc:
        return False, {"error": f"Сетевой сбой: {type(exc).__name__}: {exc}"}
    try:
        data = r.json()
    except Exception:
        return False, {"error": f"Нечитаемый ответ (HTTP {r.status_code}).", "raw": r.text[:200]}
    if not r.ok:
        return False, {"error": f"HTTP {r.status_code}: {data}"}
    return True, data


def _is_up(cfg: dict) -> bool:
    """Проверить, живой ли ComfyUI (системная статистика)."""
    ok, _ = _api(cfg, "GET", "/system_stats")
    return ok


def studio_status() -> str:
    """Проверить доступность студии (ComfyUI)."""
    cfg = _cfg()
    ok, data = _api(cfg, "GET", "/system_stats")
    if not ok:
        return (f"Студия: ComfyUI не доступен на {cfg['comfy']}. "
                f"Запустите ComfyUI (pip install comfyui) и укажите studio.comfy_url. "
                f"Причина: {data.get('error', 'не отклики')}.")
    try:
        devices = (data.get("devices") or [{}])[0]
        vram = devices.get("vram_total", "?")
        name = devices.get("name", "?")
    except Exception:
        vram, name = "?", "?"
    return (f"Студия: ComfyUI жив ({cfg['comfy']}), устройство {name}, "
            f"VRAM {vram}. Модель по умолчанию: {cfg['model'] or 'не задана'}.")


def _build_workflow(prompt: str, model: str, steps: int, width: int, height: int) -> dict:
    """Построить простой ComfyUI-workflow (текст→изображение).

    Базовый граф: KSampler с заданным условием. Имя узла модели подставляем
    щадящее — если ComfyUI не знает «model» без загрузки, это настройка
    пользователя. Workflow возвращается в формате ComfyUI API.
    """
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": model or "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "CLIPTextEncode",
              "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode",
              "inputs": {"text": ", high quality, detailed", "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage",
              "inputs": {"width": width, "height": height, "batch_size": 1}},
        "5": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["2", 0],
                         "negative": ["3", 0], "latent_image": ["4", 0],
                         "seed": 0, "steps": steps, "cfg": 8.0,
                         "sampler_name": "euler", "scheduler": "normal"}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0],
               "filename_prefix": "noah_studio"}},
    }


def studio_generate_image(prompt: str, steps: int = 20, width: int = 1024,
                          height: int = 1024) -> str:
    """Запустить генерацию фото через ComfyUI (confirm).

    Отправляет workflow /prompt, ожидает выполнения (пока есть /queue),
    затем по history получает результат. Требует подтверждения.
    """
    cfg = _cfg()
    if not _is_up(cfg):
        return (f"Студия: ComfyUI не доступен на {cfg['comfy']}. "
                "Запустите ComfyUI перед генерацией фото.")
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия: пустой промпт — ничего не сгенерировано."
    steps = max(1, min(int(steps or 20), 100))
    width = max(64, min(int(width or 1024), 4096))
    height = max(64, min(int(height or 1024), 4096))
    workflow = _build_workflow(prompt, cfg["model"], steps, width, height)
    ok, data = _api(cfg, "POST", "/prompt", json={"prompt": workflow})
    if not ok:
        return f"Студия: ComfyUI отклонил workflow — {data.get('error') or data}."
    prompt_id = data.get("prompt_id") or "?"
    # Ждём completion: опрашиваем /history/{id}, пока не появится результат.
    import time as _time
    for _ in range(30):
        _time.sleep(2)
        ok2, hist = _api(cfg, "GET", f"/history/{prompt_id}")
        if ok2 and hist.get(prompt_id):
            outputs = (hist[prompt_id].get("outputs") or {})
            for node, o in outputs.items():
                for img in (o.get("images") or []):
                    fn = img.get("filename")
                    sub = img.get("subfolder", "")
                    return (f"Студия: фото готово (prompt_id={prompt_id}, "
                            f"промпт: «{prompt[:60]}»). Файл: {fn} "
                            f"(подпапка {sub or 'root'}). Загрузите через /view.")
            return f"Студия: выполнение {prompt_id} завершено, но изображение не найдено."
    return f"Студия: генерация {prompt_id} не завершилась за 60 с — проверьте /queue в ComfyUI."


def studio_text(prompt: str, max_words: int = 500) -> str:
    """Генерация текста через мозг Ноя (safe; честный пропуск без мозга).

    Полный текст/книги — задача мозга (оллама/облачный). Здесь мост:
    если мозг Ноя настроен, генерация идёт через handle_message (как
    обычной чат); иначе — честный пропуск с инструкцией.
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия: пустой запрос текста."
    try:
        from noah.core import NoahCore
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        brains = cfg.get("brains") or {}
        if not brains:
            return ("Студия-текст: мозг не настроен (brains в config.json). "
                    "Включите мозг для генерации текста/книг.")
        core = NoahCore()
        core.start()
        try:
            result = core.handle_message({"type": "chat", "content": prompt})
            if isinstance(result, dict):
                answer = result.get("content") or result.get("text") or ""
            elif result:
                answer = str(result)
            else:
                answer = ""
            if answer:
                return (f"Студия-текст: готово ({len(str(answer))} симв.):\n"
                        f"{str(answer)[:max_words]}")
            return "Студия-текст: мозг пустой ответ."
        finally:
            core.stop()
    except Exception as exc:
        return f"Студия-текст: мозг недоступен — {type(exc).__name__}: {exc}"


def studio_video(prompt: str, script: str = "") -> str:
    """Видео-генерация (MoneyPrinterTurbo/LTX-Video) — планируется (confirm).

    Пока честный пропуск: нужен установленный и запущенный сервис.
    """
    cfg = _cfg()
    # MoneyPrinterTurbo обычно слушает локально; проверим ComfyUI-видео
    # (LTX-Video) — если ComfyUI жив, это возможно.
    if _is_up(cfg):
        return (f"Студия-видео: ComfyUI доступен ({cfg['comfy']}). Video-ветка "
                "(LTX-Video) пока в разработке — используйте studio_generate_image "
                "для кадров, видео — по нажатию хозяина после доработки.")
    return ("Студия-видео: сервис генерации видео (MoneyPrinterTurbo/LTX) "
            "не запущен. Запустите MoneyPrinterTurbo для генерации видео.")


register(Action(
    name="studio_status",
    description="Проверить доступность студии генерации (ComfyUI).",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=studio_status,
))

register(Action(
    name="studio_generate_image",
    description="Сгенерировать фото через ComfyUI в студии (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Описание изображения."},
            "steps": {"type": "integer", "description": "Шаги сэмплинга (1-100).", "default": 20},
            "width": {"type": "integer", "description": "Ширина.", "default": 1024},
            "height": {"type": "integer", "description": "Высота.", "default": 1024},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=studio_generate_image,
    details_fn=lambda a: [
        f"Промпт: {str(a.get('prompt', ''))[:200]}",
        f"Размер: {a.get('width', 1024)}x{a.get('height', 1024)}, шаги: {a.get('steps', 20)}",
    ],
))

register(Action(
    name="studio_text",
    description="Сгенерировать текст через мозг Ноя в студии.",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Тема/запрос текста."},
            "max_words": {"type": "integer", "description": "Лимит символов.", "default": 500},
        },
        "required": ["prompt"],
    },
    risk="safe",
    func=studio_text,
))

register(Action(
    name="studio_video",
    description="Запустить генерацию видео в студии (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Описание видео."},
            "script": {"type": "string", "description": "Текст/сценарий (опционально)."},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=studio_video,
))
