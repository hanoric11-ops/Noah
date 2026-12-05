"""Внутренняя студия Ноя (требование №1): генерация фото/видео/текстов.

Студия — это фасад над локальными сервисами генерации. Сейчас
реализована фото-ветка через **ComfyUI** (https://github.com/comfyanonymous/ComfyUI),
локальный сервер генерации (обычно http://127.0.0.1:8188). ComfyUI
слушает localhost — supervisor пропускает (127.0.0.1 в whitelist).

Теги (из плана):
  - фото   — ComfyUI (SDXL/SD/Flux и т.п.) — через REST API;
  - текст  — мозг Ноя (облачный/локальный) — генерация текста/книг;
  - видео  — LTX-Video (ComfyUI workflow);
  - фильмы — MoneyPrinterTurbo (REST API: задача → polling → готово).

Действия:
  studio_status         — safe   : проверить доступность студии (ComfyUI).
  studio_history        — safe   : история генерации (что/когда создано).
  studio_style_save     — confirm: сохранить пресет стиля (настройки
                          генерации для повторного использования).
  studio_style_list     — safe   : список пресетов стилей.
  studio_style_delete   — confirm: удалить пресет стиля.
  studio_generate_image — confirm: запустить генерацию фото (ComfyUI).
                          Требует подтверждение (съёмка ресурсов/моделей).
                          style — применить сохранённый стиль.
  studio_movie          — confirm: запустить генерацию фильма через
                          MoneyPrinterTurbo (REST API + polling задачи).
  studio_text           — safe   : генерация текста через мозг (честный
                          пропуск, если мозг не настроен).
  studio_video          — confirm: запустить видео-генерацию
                          (MoneyPrinterTurbo) — пока планируется.
                          style — применить сохранённый стиль.

Настройки из config.json → секция "studio":
  comfy_url          — адрес ComfyUI (default http://127.0.0.1:8188);
  model              — базовая модель-промпт (для шаблона workflow);
  moneyprinter_url   — адрес MoneyPrinterTurbo (фильмы; пустой = вкл.);
  timeout            — тайм-аут.

Если ComfyUI/MoneyPrinterTurbo не запущен — честный пропуск с
инструкцией, не ошибка.
"""
import json

# v0.34.0 (пункт 3/4: минимизация нагрузки на старт): requests импортируется
# лениво через proxy — без него цепочка старта noah.core экономит ~60-90 мс.
# requests — жёсткая зависимость (requirements.txt), но в runtime он нужен
# только при реальном внешнем запросе.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests.

    Если requests не установлен — поднимает ModuleNotFoundError; в
    вызовах защита отсутствия библиотеки остаётся на старых `requests is None`
    (proxy — объект, поэтому в installed-среде всё работает как раньше).
    """

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()


from noah.actions import Action, register

DEFAULT_COMFY = "http://127.0.0.1:8188"
DEFAULT_MONEYPRINTER = "http://127.0.0.1:8080"


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    cfg = _load_cfg() or {}
    sec = cfg.get("studio") or {}
    comfy = str(sec.get("comfy_url") or cfg.get("studio_comfy_url")
                or DEFAULT_COMFY).rstrip("/")
    mp = str(sec.get("moneyprinter_url") or cfg.get("studio_moneyprinter_url")
             or DEFAULT_MONEYPRINTER).rstrip("/")
    model = str(sec.get("model") or cfg.get("studio_model") or "").strip()
    timeout = int(sec.get("timeout") or 60)
    return {"comfy": comfy, "model": model, "timeout": timeout,
            "moneyprinter": mp}


def _mp_up(cfg: dict) -> bool:
    """Проверить доступность MoneyPrinterTurbo (фильмы)."""
    if requests is None:
        return False
    try:
        r = requests.get(cfg["moneyprinter"] + "/api/v1/config",
                         timeout=min(cfg["timeout"], 10))
        return r.status_code < 500
    except Exception:
        return False


def studio_movie(prompt: str, script: str = "") -> str:
    """Сгенерировать фильм через MoneyPrinterTurbo (confirm).

    Отправляет задачу генерации видео в MoneyPrinterTurbo (REST API:
    POST /api/v1/video/generate → poll GET /api/v1/video/tasks/<id>),
    ожидает готовности и получает путь к готовому ролику. Если
    MoneyPrinterTurbo не запущен или не настроен — честный пропуск.
    """
    cfg = _cfg()
    if not _mp_up(cfg):
        return ("Студия-фильм: MoneyPrinterTurbo не доступен на "
                f"{cfg['moneyprinter']}. Запустите MoneyPrinterTurbo для "
                "генерации фильмов.")
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия-фильм: пустой промпт — ничего не сгенерировано."
    script = str(script or "").strip()
    payload = {"video_script": prompt, "video_material": script or prompt}
    ok, resp = _mp_api(cfg, "post", "/api/v1/video/generate", json=payload)
    if not ok or not isinstance(resp, dict):
        return f"Студия-фильм: задача не создана — {resp.get('error', 'ошибка API')}."
    task_id = resp.get("task_id") or resp.get("id") or ""
    if not task_id:
        return "Студия-фильм: API вернул задачу без task_id — не удаётся ждать."
    rounds, wait_sec = min(cfg["timeout"], 60), 3
    for _ in range(rounds):
        ok, resp = _mp_api(cfg, "get", f"/api/v1/video/tasks/{task_id}")
        if ok and isinstance(resp, dict):
            status = str(resp.get("status") or resp.get("state") or "").lower()
            if status in ("completed", "success", "done"):
                url = resp.get("video_url") or resp.get("url") or ""
                _record_gen("фильм", prompt, task_id,
                            url or f"task/{task_id}", "moneyprinterturbo")
                return (f"Студия-фильм: готово ({task_id}) — "
                        f"{url or 'файл на сервере MoneyPrinterTurbo'}")
            if status in ("failed", "error"):
                return f"Студия-фильм: задача {task_id} завершилась с ошибкой."
        import time
        time.sleep(wait_sec)
    return f"Студия-фильм: задача {task_id} не завершилась за {rounds * wait_sec}s."


def _api_base(cfg: dict, base: str, method: str, path: str, **kw) -> tuple[bool, dict]:
    if requests is None:
        return False, {"error": "requests не установлен — студия недоступна."}
    url = base + path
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


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, dict]:
    """HTTP-вызов к ComfyUI."""
    return _api_base(cfg, cfg["comfy"], method, path, **kw)


def _mp_api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, dict]:
    """HTTP-вызов к MoneyPrinterTurbo."""
    return _api_base(cfg, cfg["moneyprinter"], method, path, **kw)


def _is_up(cfg: dict) -> bool:
    """Проверить, живой ли ComfyUI (системная статистика)."""
    ok, _ = _api(cfg, "GET", "/system_stats")
    return ok


def studio_status() -> str:
    """Проверить доступность студии (ComfyUI + MoneyPrinterTurbo)."""
    cfg = _cfg()
    ok, data = _api(cfg, "GET", "/system_stats")
    if not ok:
        mp = "MoneyPrinterTurbo " + ("доступен" if _mp_up(cfg) else "не доступен")
        return (f"Студия: ComfyUI не доступен на {cfg['comfy']}. "
                f"Запустите ComfyUI (pip install comfyui) и укажите studio.comfy_url. "
                f"{mp}. Причина: {data.get('error', 'не отклики')}.")
    try:
        devices = (data.get("devices") or [{}])[0]
        vram = devices.get("vram_total", "?")
        name = devices.get("name", "?")
    except Exception:
        vram, name = "?", "?"
    mp = "MoneyPrinterTurbo " + (f"доступен ({cfg['moneyprinter']})"
                                 if _mp_up(cfg) else "не доступен")
    return (f"Студия: ComfyUI жив ({cfg['comfy']}), устройство {name}, "
            f"VRAM {vram}. Модель по умолчанию: {cfg['model'] or 'не задана'}. "
            f"{mp}.")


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


def _styles_path() -> str:
    return _history_dir() + "/styles.json"


def _load_styles() -> dict:
    try:
        with open(_styles_path(), encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _save_styles(styles: dict) -> bool:
    try:
        with open(_styles_path(), "w", encoding="utf-8") as f:
            json.dump(styles, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _style_slug(name: str) -> str:
    import re
    return re.sub(r"[^a-zA-Zа-яА-Я0-9_-]+", "-", str(name or "").strip().lower()).strip("-")[:40] or "style"


def studio_style_save(name: str, prompt_suffix: str = "", steps: int = 20,
                      width: int = 1024, height: int = 1024,
                      frames: int = 16) -> str:
    """Сохранить пресет стиля студии (confirm).

    Стиль — настройки генерации (suffix к промпту, шаги, размер, кадры),
    которые применяются при генерации по названию стиля. Позволяет
    запомнить «почерк» студии и использовать его повторно.
    """
    name = str(name or "").strip()
    if not name:
        return "Студия: нужен 'name' для стиля."
    slug = _style_slug(name)
    styles = _load_styles()
    styles[slug] = {
        "name": name,
        "prompt_suffix": str(prompt_suffix or "").strip(),
        "steps": max(1, min(int(steps or 20), 100)),
        "width": max(64, min(int(width or 1024), 4096)),
        "height": max(64, min(int(height or 1024), 4096)),
        "frames": max(2, min(int(frames or 16), 64)),
    }
    if not _save_styles(styles):
        return "Студия: не удалось сохранить стиль — ошибка записи."
    return f"Студия: стиль «{name}» сохранён ({slug}). Используйте style=«{name}» при генерации."


def studio_style_list() -> str:
    """Список пресетов стилей студии (safe)."""
    styles = _load_styles()
    if not styles:
        return "Студия: стилей пока нет. Сохраните стиль studio_style_save."
    rows = []
    for slug, st in sorted(styles.items()):
        suf = st.get("prompt_suffix", "")
        rows.append(f"• {st.get('name', slug)} [{slug}]: "
                    f"шаги {st.get('steps')}, {st.get('width')}x{st.get('height')}, "
                    f"кадры {st.get('frames')}" + (f", suffix «{suf[:40]}»" if suf else ""))
    return f"Студия: стилей: {len(styles)}:\n" + "\n".join(rows)


def studio_style_delete(name: str) -> str:
    """Удалить пресет стиля (confirm)."""
    slug = _style_slug(name)
    styles = _load_styles()
    if slug not in styles:
        return f"Студия: стиль «{name}» не найден."
    del styles[slug]
    if not _save_styles(styles):
        return "Студия: не удалось удалить стиль — ошибка записи."
    return f"Студия: стиль «{name}» удалён."


def _apply_style(prompt: str, style: str, steps: int, width: int, height: int,
                 frames: int) -> tuple[str, int, int, int, int]:
    """Применить стиль к промпту и настройкам. Возвращает (промпт, steps,
    width, height, frames) — настройки стиля перекрывают дефолты."""
    style = str(style or "").strip()
    if not style:
        return prompt, steps, width, height, frames
    slug = _style_slug(style)
    st = _load_styles().get(slug)
    if st is None:
        return prompt, steps, width, height, frames
    suffix = str(st.get("prompt_suffix", "") or "").strip()
    full = (prompt + (f" {suffix}" if suffix and prompt else suffix)).strip()
    return (full,
            int(st.get("steps", steps)), int(st.get("width", width)),
            int(st.get("height", height)), int(st.get("frames", frames)))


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
                          height: int = 1024, style: str = "") -> str:
    """Запустить генерацию фото через ComfyUI (confirm).

    Отправляет workflow /prompt, ожидает выполнения, затем по history
    получает результат. Требует подтверждения. При указании style
    применяется сохранённый пресет стиля (suffix к промпту + настройки).
    """
    cfg = _cfg()
    if not _is_up(cfg):
        return (f"Студия: ComfyUI не доступен на {cfg['comfy']}. "
                "Запустите ComfyUI перед генерацией фото.")
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия: пустой промпт — ничего не сгенерировано."
    prompt, steps, width, height, _ = _apply_style(
        prompt, style, int(steps or 20), int(width or 1024),
        int(height or 1024), 16)
    steps = max(1, min(int(steps or 20), 100))
    width = max(64, min(int(width or 1024), 4096))
    height = max(64, min(int(height or 1024), 4096))
    workflow = _build_workflow(prompt, cfg["model"], steps, width, height)
    return _run_workflow(cfg, workflow, "фото")


def studio_text(prompt: str, max_words: int = 500) -> str:
    """Генерация текста через мозг Ноя (safe; честный пропуск без мозга).

    Полный текст/книги — задача мозга (llama.cpp / ollama / облако). Здесь
    лёгкий вызов через Router без повторного подъёма NoahCore/Hub.
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия: пустой запрос текста."
    try:
        from noah.brains import Router
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        brains = cfg.get("brains") or {}
        if not brains:
            return ("Студия-текст: мозг не настроен (brains в config.json). "
                    "Включите мозг для генерации текста/книг.")
        router = Router(brains_cfg=brains, privacy_cfg=cfg.get("privacy") or {})
        limit_words = max(10, int(max_words or 500))
        answer, _, _ = router.chat(
            messages=[
                {
                    "role": "system",
                    "content": f"Ответь по-русски и по существу (примерно до {limit_words} слов).",
                },
                {"role": "user", "content": prompt},
            ],
            tools=None,
            role="main",
        )
        answer_s = str(answer or "").strip()
        if answer_s.startswith("[ОШИБКА]"):
            return f"Студия-текст: мозг недоступен — {answer_s}"
        if answer_s:
            words = answer_s.split()
            if len(words) > limit_words:
                answer_s = " ".join(words[:limit_words])
            return f"Студия-текст: готово ({len(answer_s)} симв.):\n{answer_s}"
        return "Студия-текст: мозг пустой ответ."
    except Exception as exc:
        return f"Студия-текст: мозг недоступен — {type(exc).__name__}: {exc}"


def studio_video(prompt: str, script: str = "", frames: int = 16,
                 width: int = 768, height: int = 512, style: str = "") -> str:
    """Видео-генерация через ComfyUI (LTX-Video) (confirm).

    Построение LTX-Video workflow → POST /prompt → polling → файл.
    Нужен ComfyUI с LTX-Video (custom nodes). Если ComfyUI не запущен —
    честный пропуск. MoneyPrinterTurbo — отдельный путь (планируется).
    При указании style применяется сохранённый пресет стиля.
    """
    cfg = _cfg()
    if not _is_up(cfg):
        return ("Студия-видео: ComfyUI не доступен на "
                f"{cfg['comfy']}. Запустите ComfyUI с LTX-Video для генерации видео.")
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия-видео: пустой промпт — ничего не сгенерировано."
    prompt, _, width, height, frames = _apply_style(
        prompt, style, 20, int(width or 768), int(height or 512),
        int(frames or 16))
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
    name="studio_style_save",
    description="Сохранить пресет стиля студии (повторное использование настроек генерации).",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Имя стиля."},
            "prompt_suffix": {"type": "string", "description": "Добавляемый suffix к промпту."},
            "steps": {"type": "integer", "description": "Шаги сэмплинга (1-100).", "default": 20},
            "width": {"type": "integer", "description": "Ширина.", "default": 1024},
            "height": {"type": "integer", "description": "Высота.", "default": 1024},
            "frames": {"type": "integer", "description": "Количество кадров для видео (2-64).", "default": 16},
        },
        "required": ["name"],
    },
    risk="confirm",
    func=studio_style_save,
    details_fn=lambda a: [
        f"Стиль: {a.get('name')}",
        f"Suffix: {str(a.get('prompt_suffix', ''))[:100]}",
        f"Размер: {a.get('width', 1024)}x{a.get('height', 1024)}, шаги: {a.get('steps', 20)}",
    ],
))

register(Action(
    name="studio_style_list",
    description="Список пресетов стилей студии.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=studio_style_list,
))

register(Action(
    name="studio_style_delete",
    description="Удалить пресет стиля студии (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Имя стиля."},
        },
        "required": ["name"],
    },
    risk="confirm",
    func=studio_style_delete,
))

register(Action(
    name="studio_movie",
    description="Сгенерировать фильм через MoneyPrinterTurbo в студии (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Описание фильма/сюжета."},
            "script": {"type": "string", "description": "Текст сценария (опционально).", "default": ""},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=studio_movie,
    details_fn=lambda a: [
        f"Сюжет: {str(a.get('prompt', ''))[:200]}",
        f"Сценарий: {str(a.get('script', ''))[:200]}",
    ],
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
            "style": {"type": "string", "description": "Имя сохранённого стиля (пресет настроек).", "default": ""},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=studio_generate_image,
    details_fn=lambda a: [
        f"Промпт: {str(a.get('prompt', ''))[:200]}",
        f"Стиль: {a.get('style', '')}",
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
            "style": {"type": "string", "description": "Имя сохранённого стиля (пресет настроек).", "default": ""},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=studio_video,
    details_fn=lambda a: [
        f"Промпт: {str(a.get('prompt', ''))[:200]}",
        f"Стиль: {a.get('style', '')}",
        f"Размер: {a.get('width', 768)}x{a.get('height', 512)}, кадров: {a.get('frames', 16)}",
    ],
))
