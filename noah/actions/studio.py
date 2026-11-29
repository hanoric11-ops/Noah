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
  studio_history        — safe   : история генерации (что/когда создано).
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


def _build_video_workflow(prompt: str, model: str, frames: int,
                          width: int, height: int) -> dict:
    """Построить ComfyUI-workflow для видео (LTX-Video).

    Базовый граф: checkpoint → LTX зум/текст → KSampler → VAE Decode →
    SaveAnimatedWEBP/PNG (по帧). Модель и узлы LTX зависят от installed
     custom-nodes; если нода не найдена, ComfyUI честно отклонит workflow.
    """
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": model or "ltx-video-2b-v0.9.safetensors"}},
        "2": {"class_type": "CLIPTextEncode",
              "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode",
              "inputs": {"text": ", cinematic, smooth motion", "clip": ["1", 1]}},
        "4": {"class_type": "LTXVConditioning",
              "inputs": {"positive_prompt": ["2", 0], "negative_prompt": ["3", 0]}},
        "5": {"class_type": "EmptyLTXVLatentVideo",
              "inputs": {"width": width, "height": height, "length": frames}},
        "6": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["4", 0],
                         "negative": ["4", 1], "latent_image": ["5", 0],
                         "seed": 0, "steps": 20, "cfg": 7.0,
                         "sampler_name": "euler", "scheduler": "normal"}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveAnimatedWEBP",
              "inputs": {"images": ["7", 0], "filename_prefix": "noah_video",
                         "fps": 16}},
    }


def _history_dir() -> str:
    import os
    from noah.paths import app_data_dir
    d = os.path.join(str(app_data_dir()), "studio")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _history_path() -> str:
    return _history_dir() + "/history.jsonl"


def _record_gen(kind: str, prompt: str, prompt_id: str,
                filename: str, subfolder: str = "") -> None:
    """Записать генерацию в историю (data/studio/history.jsonl)."""
    import time
    entry = {"kind": kind, "prompt": str(prompt or "")[:200],
             "prompt_id": str(prompt_id), "file": filename,
             "subfolder": subfolder, "ts": time.time()}
    try:
        with open(_history_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _run_workflow(cfg: dict, workflow: dict, label: str,
                  wait_rounds: int = 30, wait_sec: int = 3) -> str:
    """Запустить workflow в ComfyUI и дождаться результата (общая логика).

    POST /prompt → polling /history/{prompt_id}. Возвращает человекочитаемый
    отчёт. `label` — что генерается (для отчёта). При успехе — запись
    в историю генерации (studio_history).
    """
    import time as _time
    # промпт из workflow (CLIPTextEncode, узел "2")
    prompt_text = (workflow.get("2", {}).get("inputs", {}).get("text", "")
                   if isinstance(workflow.get("2"), dict) else "")
    ok, data = _api(cfg, "POST", "/prompt", json={"prompt": workflow})
    if not ok:
        return f"Студия: ComfyUI отклонил workflow — {data.get('error') or data}."
    prompt_id = data.get("prompt_id") or "?"
    for _ in range(wait_rounds):
        _time.sleep(wait_sec)
        ok2, hist = _api(cfg, "GET", f"/history/{prompt_id}")
        if ok2 and hist.get(prompt_id):
            outputs = (hist[prompt_id].get("outputs") or {})
            files = []
            for node, o in outputs.items():
                for img in (o.get("images") or []):
                    files.append((img.get("filename"), img.get("subfolder", "")))
            if files:
                fn, sub = files[0]
                _record_gen(label, prompt_text, prompt_id, fn, sub)
                return (f"Студия: {label} готово (prompt_id={prompt_id}). "
                        f"Файл: {fn} (подпапка {sub or 'root'}). "
                        f"Загрузите через /view?filename=...")
            return f"Студия: выполнение {prompt_id} завершено, но файл не найден."
    return (f"Студия: генерация {prompt_id} не завершилась за "
            f"{wait_rounds * wait_sec} с — проверьте /queue в ComfyUI.")


def studio_history(limit: int = 20) -> str:
    """История генерации студии (safe): что и когда было создано.

    Список последних фото/видео генерации ComfyUI — для отслеживания,
    что создалось и где файлы.
    """
    import os as _os
    import time as _time
    path = _history_path()
    if not _os.path.isfile(path):
        return "Студия: генераций пока нет. Запустите studio_generate_image / studio_video."
    limit = max(1, min(int(limit or 20), 100))
    try:
        with open(path, encoding="utf-8") as f:
            lines = [ln for ln in f.readlines() if ln.strip()][-limit:]
    except Exception as exc:
        return f"Студия: ошибка чтения истории — {exc}"
    rows = []
    for ln in lines:
        try:
            e = json.loads(ln)
            ts = _time.strftime("%H:%M", _time.localtime(e.get("ts", 0)))
            rows.append(f"• {ts} {e.get('kind', '?')} «{str(e.get('prompt', ''))[:50]}»"
                        f" → {e.get('file', '?')}")
        except Exception:
            pass
    return f"Студия: последних {len(rows)} генерации:\n" + "\n".join(rows)


def studio_generate_image(prompt: str, steps: int = 20, width: int = 1024,
                          height: int = 1024) -> str:
    """Запустить генерацию фото через ComfyUI (confirm).

    Отправляет workflow /prompt, ожидает выполнения, затем по history
    получает результат. Требует подтверждения.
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
    return _run_workflow(cfg, workflow, "фото")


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


def studio_video(prompt: str, script: str = "", frames: int = 16,
                 width: int = 768, height: int = 512) -> str:
    """Видео-генерация через ComfyUI (LTX-Video) (confirm).

    Построение LTX-Video workflow → POST /prompt → polling → файл.
    Нужен ComfyUI с LTX-Video (custom nodes). Если ComfyUI не запущен —
    честный пропуск. MoneyPrinterTurbo — отдельный путь (планируется).
    """
    cfg = _cfg()
    if not _is_up(cfg):
        return ("Студия-видео: ComfyUI не доступен на "
                f"{cfg['comfy']}. Запустите ComfyUI с LTX-Video для генерации видео.")
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия-видео: пустой промпт — ничего не сгенерировано."
    frames = max(2, min(int(frames or 16), 64))
    width = max(64, min(int(width or 768), 1920))
    height = max(64, min(int(height or 512), 1080))
    workflow = _build_video_workflow(prompt, cfg["model"], frames, width, height)
    return _run_workflow(cfg, workflow, "видео", wait_rounds=60, wait_sec=5)


register(Action(
    name="studio_status",
    description="Проверить доступность студии генерации (ComfyUI).",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=studio_status,
))

register(Action(
    name="studio_history",
    description="История генерации студии (что и когда создано).",
    parameters={
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "description": "Сколько последних (1-100).", "default": 20},
        },
        "required": [],
    },
    risk="safe",
    func=studio_history,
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
    description="Запустить генерацию видео в студии через ComfyUI (LTX-Video, требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Описание видео."},
            "script": {"type": "string", "description": "Текст/сценарий (опционально)."},
            "frames": {"type": "integer", "description": "Количество кадров (2-64).", "default": 16},
            "width": {"type": "integer", "description": "Ширина.", "default": 768},
            "height": {"type": "integer", "description": "Высота.", "default": 512},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=studio_video,
    details_fn=lambda a: [
        f"Промпт: {str(a.get('prompt', ''))[:200]}",
        f"Размер: {a.get('width', 768)}x{a.get('height', 512)}, кадров: {a.get('frames', 16)}",
    ],
))
