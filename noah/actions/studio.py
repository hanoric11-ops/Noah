"""Внутренняя студия Ноя: генерация фото, видео, фильмов, книг и текстов.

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


def _maybe_auto_unload_vram(cfg: dict) -> str:
    """Выгрузить локальную LLM (llama-server/Ollama) из VRAM перед рендером фото/видео на единственной GPU."""
    try:
        from noah.config import load as _load_cfg
        raw_cfg = _load_cfg() or {}
        sec = raw_cfg.get("studio") or {}
        if not bool(sec.get("auto_unload_llm", True)):
            return ""
        from noah.loadguard import release_vram_for_studio
        res = release_vram_for_studio(raw_cfg)
        return str(res.get("message") or "")
    except Exception:
        return ""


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
    _maybe_auto_unload_vram(cfg)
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
    _maybe_auto_unload_vram(cfg)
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


# =============================================================================
# Генерация книг с удержанием сюжета + менеджер ComfyUI/MoneyPrinterTurbo
# =============================================================================

_STUDIO_PROCS: dict[str, object] = {}


def _books_dir() -> str:
    import os
    d = os.path.join(_history_dir(), "books")
    os.makedirs(d, exist_ok=True)
    return d


def _engines_dir() -> str:
    import os
    d = os.path.join(_history_dir(), "engines")
    os.makedirs(d, exist_ok=True)
    return d


def _book_chat(prompt: str, system: str = "", *, unlimited: bool = True) -> tuple[bool, str]:
    """Вызвать мозг (studio профиль) с быстрым фолбэком, если локальная/облачная LLM недоступны."""
    try:
        import socket as _sock
        from urllib.parse import urlparse as _up
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        brains = cfg.get("brains") or {}
        if not brains:
            return False, ""
        local = brains.get("local") or {}
        cloud = brains.get("cloud") or {}
        cloud_ready = bool(cloud.get("enabled", False) and str(cloud.get("api_key") or "").strip())
        local_ready = False
        if local.get("enabled", True):
            try:
                u = _up(str(local.get("base_url") or "http://127.0.0.1:8080/v1"))
                raw_host = u.hostname or "127.0.0.1"
                host = "127.0.0.1" if raw_host.lower() == "localhost" else raw_host
                port = u.port or (443 if u.scheme == "https" else 80)
                with _sock.create_connection((host, port), timeout=0.25):
                    local_ready = True
            except Exception:
                local_ready = False
        if not local_ready and not cloud_ready:
            return False, ""
        from noah.brains import Router
        router = Router(brains_cfg=brains, privacy_cfg=cfg.get("privacy") or {})
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt})
        ans, _, _ = router.chat(
            msgs,
            tools=None,
            role="main",
            task_profile="studio",
            unlimited=unlimited,
        )
        ans_s = str(ans or "").strip()
        if not ans_s or ans_s.startswith("[ОШИБКА]"):
            return False, ""
        return True, ans_s
    except Exception:
        return False, ""


def _parse_outline(raw: str, chapters_count: int, topic: str) -> list[tuple[str, str]]:
    lines = [ln.strip() for ln in str(raw or "").splitlines() if ln.strip()]
    parsed: list[tuple[str, str]] = []
    for ln in lines:
        if ln[0].isdigit() or ln.startswith(("-", "•", "*")):
            cleaned = ln.lstrip("0123456789.-•*) ").strip()
            if cleaned:
                if "—" in cleaned:
                    t, d = cleaned.split("—", 1)
                elif ":" in cleaned:
                    t, d = cleaned.split(":", 1)
                else:
                    t, d = cleaned, topic
                parsed.append((t.strip()[:120], d.strip()[:300]))
        if len(parsed) >= chapters_count:
            break
    while len(parsed) < chapters_count:
        n = len(parsed) + 1
        parsed.append((f"Глава {n}. Развитие темы «{topic[:60]}»", f"Ключевые события и выводы этапа {n} по теме: {topic}"))
    return parsed[:chapters_count]


def _render_fb2(title: str, author: str, genre: str, annotation: str,
                chapters: list[dict]) -> str:
    from xml.sax.saxutils import escape
    esc = escape
    parts = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">',
        "  <description>",
        "    <title-info>",
        f"      <genre>{esc(genre or 'prose_contemporary')}</genre>",
        f"      <author><first-name>{esc(author or 'Ной')}</first-name><last-name>AI</last-name></author>",
        f"      <book-title>{esc(title)}</book-title>",
        f"      <annotation><p>{esc(annotation)}</p></annotation>",
        "      <lang>ru</lang>",
        "    </title-info>",
        "  </description>",
        "  <body>",
        f"    <title><p>{esc(title)}</p></title>",
    ]
    for ch in chapters:
        parts.append("    <section>")
        parts.append(f"      <title><p>{esc(ch['title'])}</p></title>")
        for para in str(ch.get("text") or "").split("\n\n"):
            p_clean = para.strip()
            if p_clean:
                parts.append(f"      <p>{esc(p_clean)}</p>")
        parts.append("    </section>")
    parts.extend(["  </body>", "</FictionBook>"])
    return "\n".join(parts)


def generate_book_structured(
    topic: str,
    *,
    title: str = "",
    chapters: int = 4,
    words_per_chapter: int = 450,
    genre: str = "fiction",
    fmt: str = "md",
    style: str = "",
    author: str = "Ной",
    use_llm: bool = True,
    progress_cb=None,
) -> dict:
    """Полноценная генерация книги: план → поглавная запись с памятью сюжета → .md/.docx/.pdf/.fb2."""
    import os
    import time as _time
    clean_topic = str(topic or "").strip()
    if not clean_topic:
        return {"ok": False, "message": "Студия-книга: укажите тему/идею книги."}

    ch_count = max(1, min(int(chapters or 4), 40))
    wpc = max(80, min(int(words_per_chapter or 450), 5000))
    fmt_clean = str(fmt or "md").strip().lower().lstrip(".")
    if fmt_clean not in ("md", "docx", "pdf", "fb2"):
        fmt_clean = "md"

    book_title = str(title or "").strip() or f"Книга: {clean_topic[:70]}"
    if progress_cb:
        progress_cb(5, "Составляю план книги…")

    outline_raw = ""
    llm_used = False
    if use_llm:
        ok_p, ans_p = _book_chat(
            f"Составь чёткий план книги на тему «{clean_topic}» (жанр: {genre}) ровно из {ch_count} глав.\n"
            "Формат каждой строки: `1. Название главы — краткий сюжет/содержание`.",
            system="Ты опытный писатель и редактор. Пиши по-русски.",
            unlimited=True,
        )
        if ok_p:
            outline_raw = ans_p
            llm_used = True

    plan = _parse_outline(outline_raw, ch_count, clean_topic)
    story_memory: list[str] = []
    built_chapters: list[dict] = []

    for idx, (ch_title, ch_desc) in enumerate(plan, 1):
        pct = 10 + int((idx - 1) / max(1, ch_count) * 75)
        if progress_cb:
            progress_cb(pct, f"Пишу главу {idx}/{ch_count}: {ch_title}…")

        mem_ctx = "\n".join(story_memory[-6:]) if story_memory else "Это первая глава книги."
        ch_text = ""
        if use_llm and llm_used:
            prompt_ch = (
                f"Книга: «{book_title}» (жанр: {genre}, стиль: {style or 'живой литературный'}).\n"
                f"Память сюжета (предыдущие главы):\n{mem_ctx}\n\n"
                f"Напиши ГЛАВУ {idx}: «{ch_title}».\n"
                f"План этой главы: {ch_desc}.\n"
                f"Ориентир объёма: ~{wpc} слов. Удерживай преемственность персонажей и фактов из памяти сюжета."
            )
            ok_c, ans_c = _book_chat(prompt_ch, system="Пиши целостный художественный/экспертный текст главы на русском языке.", unlimited=True)
            if ok_c:
                ch_text = ans_c

        if not ch_text:
            ch_text = (
                f"{ch_desc}\n\n"
                f"В рамках главы «{ch_title}» развивается основная линия произведения «{book_title}». "
                f"Опираясь на предыдущий контекст ({story_memory[-1] if story_memory else 'экспозиция'}), "
                f"герои и ключевые идеи переходят к следующему этапу повествования по теме «{clean_topic}»."
            )

        # Краткая фиксация памяти сюжета (первое и ключевое предложение)
        first_sent = ch_text.replace("\n", " ").strip()[:220]
        summary_line = f"Глава {idx} ({ch_title}): {first_sent}"
        story_memory.append(summary_line)
        built_chapters.append({"index": idx, "title": ch_title, "outline": ch_desc, "text": ch_text, "summary": summary_line})

    if progress_cb:
        progress_cb(90, f"Собираю книгу в формат .{fmt_clean}…")

    slug = _style_slug(book_title)
    stamp = _time.strftime("%Y%m%d_%H%M%S")
    books_root = _books_dir()
    os.makedirs(books_root, exist_ok=True)
    out_base = os.path.join(books_root, f"{slug}_{stamp}")
    out_path = f"{out_base}.{fmt_clean}"

    md_lines = [f"# {book_title}", "", f"*Автор: {author} · Жанр: {genre}*", "", "## Содержание"]
    for ch in built_chapters:
        md_lines.append(f"- Глава {ch['index']}. {ch['title']}")
    md_lines.append("")
    for ch in built_chapters:
        md_lines.extend([f"## Глава {ch['index']}. {ch['title']}", "", ch["text"], ""])
    md_text = "\n".join(md_lines)

    actual_fmt = fmt_clean
    if fmt_clean == "md":
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(md_text)
    elif fmt_clean == "fb2":
        fb2_xml = _render_fb2(book_title, author, genre, clean_topic, built_chapters)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(fb2_xml)
    elif fmt_clean == "docx":
        try:
            from noah.actions.office import office_docx_create
            office_docx_create(path=out_path, title=book_title, content=md_text)
        except Exception:
            actual_fmt = "md"
            out_path = f"{out_base}.md"
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(md_text)
    elif fmt_clean == "pdf":
        pdf_note = ""
        try:
            from noah.actions.office import office_pdf_create
            pdf_res = office_pdf_create(path=out_path, title=book_title, content=md_text)
            if not os.path.isfile(out_path):
                pdf_note = pdf_res
        except Exception as _pe:
            pdf_note = str(_pe)
        if not os.path.isfile(out_path):
            actual_fmt = "md"
            out_path = f"{out_base}.md"
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(md_text + (f"\n\n<!-- PDF fallback: {pdf_note} -->\n" if pdf_note else ""))

    if not os.path.isfile(out_path):
        actual_fmt = "md"
        out_path = f"{out_base}.md"
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(md_text)

    _record_gen("книга", book_title, f"book-{stamp}", os.path.basename(out_path), "books")
    if progress_cb:
        progress_cb(100, f"Книга готова: {out_path}")
    return {
        "ok": True,
        "title": book_title,
        "chapters": built_chapters,
        "story_memory": story_memory,
        "format": actual_fmt,
        "path": out_path,
        "llm_used": llm_used,
        "message": (
            f"Студия-книга: «{book_title}» готова ({len(built_chapters)} глав, "
            f"память сюжета сохранена, формат .{actual_fmt}) → {out_path}"
        ),
    }


def studio_book(
    topic: str,
    title: str = "",
    chapters: int = 4,
    words_per_chapter: int = 450,
    genre: str = "fiction",
    fmt: str = "md",
    style: str = "",
    author: str = "Ной",
    use_llm: bool = True,
    progress_cb=None,
) -> str:
    """Сгенерировать книгу по главам с удержанием сюжета в памяти (confirm)."""
    res = generate_book_structured(
        topic=topic,
        title=title,
        chapters=chapters,
        words_per_chapter=words_per_chapter,
        genre=genre,
        fmt=fmt,
        style=style,
        author=author,
        use_llm=use_llm,
        progress_cb=progress_cb,
    )
    return str(res.get("message") or res)


def discover_studio_engines(cfg: dict | None = None) -> dict:
    """Автопоиск локальных установок ComfyUI и MoneyPrinterTurbo + проверка портов."""
    from pathlib import Path
    c = cfg or _cfg()
    eng_root = Path(_engines_dir())
    home = Path.home()

    comfy_candidates = [
        eng_root / "ComfyUI",
        home / "ComfyUI",
        Path("C:/ComfyUI"),
        Path("D:/ComfyUI"),
    ]
    mp_candidates = [
        eng_root / "MoneyPrinterTurbo",
        home / "MoneyPrinterTurbo",
        Path("C:/MoneyPrinterTurbo"),
        Path("D:/MoneyPrinterTurbo"),
    ]

    comfy_dir = next((str(p) for p in comfy_candidates if (p / "main.py").is_file()), "")
    mp_dir = next((str(p) for p in mp_candidates if (p / "main.py").is_file() or (p / "webui.py").is_file()), "")

    comfy_running = _is_up(c)
    mp_running = _mp_up(c)

    comfy_proc = _STUDIO_PROCS.get("comfyui")
    mp_proc = _STUDIO_PROCS.get("moneyprinter")
    return {
        "comfyui": {
            "installed": bool(comfy_dir),
            "path": comfy_dir,
            "url": c["comfy"],
            "running": comfy_running or (comfy_proc is not None and comfy_proc.poll() is None),
            "pid": comfy_proc.pid if (comfy_proc is not None and comfy_proc.poll() is None) else None,
        },
        "moneyprinter": {
            "installed": bool(mp_dir),
            "path": mp_dir,
            "url": c["moneyprinter"],
            "running": mp_running or (mp_proc is not None and mp_proc.poll() is None),
            "pid": mp_proc.pid if (mp_proc is not None and mp_proc.poll() is None) else None,
        },
        "engines_root": str(eng_root),
    }


def studio_engine_install(engine: str = "comfyui", target_dir: str = "", dry_run: bool = False) -> dict:
    """Мастер установки ComfyUI или MoneyPrinterTurbo в 1 клик (через git clone + pip)."""
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    eng = str(engine or "comfyui").strip().lower()
    repos = {
        "comfyui": ("ComfyUI", "https://github.com/comfyanonymous/ComfyUI.git"),
        "moneyprinter": ("MoneyPrinterTurbo", "https://github.com/harry0703/MoneyPrinterTurbo.git"),
    }
    if eng not in repos:
        return {"ok": False, "message": f"Неизвестный движок «{eng}». Доступно: comfyui, moneyprinter."}

    folder_name, repo_url = repos[eng]
    dest = Path(target_dir).expanduser() if str(target_dir or "").strip() else (Path(_engines_dir()) / folder_name)
    git_exe = shutil.which("git")
    if not git_exe:
        return {"ok": False, "message": f"Для установки {folder_name} нужен git. Установите Git и повторите."}

    py_exe = (
        (shutil.which("python") or shutil.which("py") or shutil.which("python3") or "")
        if getattr(sys, "frozen", False)
        else sys.executable
    )
    steps_plan = [
        [git_exe, "clone", "--depth", "1", repo_url, str(dest)],
        ([py_exe, "-m", "pip", "install", "-r", str(dest / "requirements.txt")] if py_exe else []),
    ]
    if dry_run:
        return {"ok": True, "dry_run": True, "path": str(dest), "commands": [s for s in steps_plan if s],
                "message": f"План установки {folder_name} в {dest} готов."}

    try:
        from noah.supervisor import guard_outbound_url
        for check_u, svc_name in ((repo_url, f"{folder_name} (GitHub)"), ("https://pypi.org", f"{folder_name} (PyPI)")):
            wl_ok, wl_msg = guard_outbound_url(check_u, service=svc_name)
            if not wl_ok:
                return {"ok": False, "message": wl_msg}
    except ImportError:
        pass

    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        if not dest.exists():
            r1 = subprocess.run(steps_plan[0], capture_output=True, text=True, timeout=300, shell=False)
            if r1.returncode != 0:
                return {"ok": False, "message": f"Ошибка git clone {folder_name}: {(r1.stderr or r1.stdout)[:300]}"}
        req_f = dest / "requirements.txt"
        if req_f.is_file():
            if not steps_plan[1]:
                return {"ok": False, "path": str(dest),
                        "message": f"Репозиторий склонирован в {dest}, но для установки зависимостей требуется Python в PATH."}
            r2 = subprocess.run(steps_plan[1], capture_output=True, text=True, timeout=600, shell=False)
            if r2.returncode != 0:
                return {"ok": False, "path": str(dest),
                        "message": f"Репозиторий склонирован в {dest}, но pip install завершился с ошибкой: {(r2.stderr or r2.stdout)[:300]}"}
        return {"ok": True, "path": str(dest), "message": f"Движок {folder_name} установлен в {dest}."}
    except Exception as exc:
        return {"ok": False, "message": f"Ошибка установки {folder_name}: {exc}"}


def studio_engine_control(engine: str = "comfyui", command: str = "status",
                          auto_unload_llm: bool = True) -> dict:
    """Управление локальным движком студии: status | start | stop | unload_llm."""
    import subprocess
    import sys
    from pathlib import Path

    cmd = str(command or "status").strip().lower()
    if cmd == "unload_llm":
        from noah.loadguard import release_vram_for_studio
        return release_vram_for_studio()

    info = discover_studio_engines()
    if cmd == "status":
        c = info["comfyui"]
        m = info["moneyprinter"]
        msg = (
            f"ComfyUI: {'установлен (' + c['path'] + ')' if c['installed'] else 'не найден'}, "
            f"{'ЗАПУЩЕН' if c['running'] else 'остановлен'} ({c['url']}).\n"
            f"MoneyPrinterTurbo: {'установлен (' + m['path'] + ')' if m['installed'] else 'не найден'}, "
            f"{'ЗАПУЩЕН' if m['running'] else 'остановлен'} ({m['url']})."
        )
        return {"ok": True, "engines": info, "message": msg}

    eng = str(engine or "comfyui").strip().lower()
    if eng not in ("comfyui", "moneyprinter"):
        return {"ok": False, "message": f"Неизвестный движок «{eng}»."}

    if cmd == "stop":
        proc = _STUDIO_PROCS.get(eng)
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            _STUDIO_PROCS.pop(eng, None)
            return {"ok": True, "message": f"Движок {eng} остановлен."}
        return {"ok": True, "message": f"Управляемый процесс {eng} не запущен."}

    if cmd == "start":
        entry = info[eng]
        if entry["running"]:
            return {"ok": True, "message": f"Движок {eng} уже запущен ({entry['url']})."}
        if not entry["installed"]:
            return {"ok": False, "message": f"Движок {eng} не найден на ПК. Нажмите «Установить {eng}»."}
        vram_note = ""
        if auto_unload_llm:
            from noah.loadguard import release_vram_for_studio
            vr = release_vram_for_studio()
            if vr.get("freed"):
                vram_note = f" ({vr['message']})"
        ep = Path(entry["path"])
        if eng == "comfyui":
            argv = [sys.executable, str(ep / "main.py"), "--listen", "127.0.0.1", "--port", "8188"]
        else:
            main_f = ep / "main.py"
            argv = [sys.executable, str(main_f if main_f.is_file() else (ep / "webui.py"))]
        try:
            proc = subprocess.Popen(argv, cwd=str(ep), shell=False)
            _STUDIO_PROCS[eng] = proc
            return {"ok": True, "pid": proc.pid,
                    "message": f"Движок {eng} запущен (PID {proc.pid}) на {entry['url']}{vram_note}."}
        except Exception as exc:
            return {"ok": False, "message": f"Ошибка запуска {eng}: {exc}"}

    return {"ok": False, "message": f"Неизвестная команда «{cmd}». Доступно: status, start, stop, unload_llm."}


def studio_gallery_data(limit: int = 40) -> list[dict]:
    """Вернуть структурированный список результатов Студии (фото, видео, фильмы, книги)."""
    import os
    items: list[dict] = []
    hp = _history_path()
    if os.path.isfile(hp):
        try:
            with open(hp, encoding="utf-8") as fh:
                lines = [ln for ln in fh.readlines() if ln.strip()][-max(1, int(limit or 40)):]
            for ln in reversed(lines):
                try:
                    rec = json.loads(ln)
                    fname = str(rec.get("file") or "")
                    sub = str(rec.get("subfolder") or "")
                    local_path = os.path.join(_history_dir(), sub, fname) if sub else os.path.join(_history_dir(), fname)
                    rec["local_path"] = local_path if os.path.isfile(local_path) else ""
                    items.append(rec)
                except Exception:
                    continue
        except Exception:
            pass
    # Также проверим книги в data/studio/books даже если удалена история
    bdir = _books_dir()
    known_paths = {it.get("local_path") for it in items if it.get("local_path")}
    try:
        for fn in sorted(os.listdir(bdir), reverse=True):
            full = os.path.join(bdir, fn)
            if os.path.isfile(full) and full not in known_paths:
                items.append({
                    "kind": "книга",
                    "prompt": fn,
                    "prompt_id": fn,
                    "file": fn,
                    "subfolder": "books",
                    "local_path": full,
                    "ts": os.path.getmtime(full),
                })
    except Exception:
        pass
    return items[:max(1, int(limit or 40))]


def studio_engine(command: str = "status", engine: str = "comfyui",
                  auto_unload_llm: bool = True, target_dir: str = "") -> str:
    """Управление движками Студии (ComfyUI / MoneyPrinterTurbo): status/install/start/stop/unload_llm."""
    c = str(command or "status").strip().lower()
    if c == "install":
        res = studio_engine_install(engine=engine, target_dir=target_dir)
        return str(res.get("message") or res)
    res = studio_engine_control(engine=engine, command=c, auto_unload_llm=bool(auto_unload_llm))
    return str(res.get("message") or res)


def studio_gallery(limit: int = 20) -> str:
    """Галерея результатов Студии (фото, видео, фильмы, книги)."""
    items = studio_gallery_data(limit=limit)
    if not items:
        return "Галерея Студии пока пуста."
    lines = [f"Галерея Студии ({len(items)}):"]
    for it in items:
        lp = f" [{it['local_path']}]" if it.get("local_path") else ""
        lines.append(f"• [{it.get('kind', '?')}] {str(it.get('prompt', ''))[:60]} → {it.get('file', '?')}{lp}")
    return "\n".join(lines)


register(Action(
    name="studio_book",
    description="Сгенерировать книгу по главам с памятью сюжета и экспортом в .md/.docx/.pdf/.fb2 (confirm).",
    parameters={
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "Тема, задумка или сюжет книги."},
            "title": {"type": "string", "description": "Название книги.", "default": ""},
            "chapters": {"type": "integer", "description": "Число глав (1-40).", "default": 4},
            "words_per_chapter": {"type": "integer", "description": "Слов в главе.", "default": 450},
            "genre": {"type": "string", "description": "Жанр (fiction, sci-fi, guide и др.).", "default": "fiction"},
            "fmt": {"type": "string", "description": "Формат файла: md, docx, pdf или fb2.", "default": "md"},
            "style": {"type": "string", "description": "Стиль повествования.", "default": ""},
            "author": {"type": "string", "description": "Автор.", "default": "Ной"},
        },
        "required": ["topic"],
    },
    risk="confirm",
    func=studio_book,
))

register(Action(
    name="studio_engine",
    description="Управление движками Студии (ComfyUI / MoneyPrinterTurbo): status, install, start, stop, unload_llm.",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "status | install | start | stop | unload_llm", "default": "status"},
            "engine": {"type": "string", "description": "comfyui или moneyprinter", "default": "comfyui"},
            "auto_unload_llm": {"type": "boolean", "description": "Автоматически выгружать локальную LLM из VRAM", "default": True},
            "target_dir": {"type": "string", "description": "Папка установки для command=install.", "default": ""},
        },
        "required": [],
    },
    risk=lambda args: "safe" if str((args or {}).get("command") or "status").lower() == "status" else "confirm",
    func=studio_engine,
))

register(Action(
    name="studio_gallery",
    description="Просмотреть галерею результатов Студии (фото, видео, фильмы, книги).",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer", "description": "Сколько записей показать.", "default": 20}},
        "required": [],
    },
    risk="safe",
    func=studio_gallery,
))
