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


from noah.actions.registry import Action, register

DEFAULT_COMFY = "http://127.0.0.1:8188"
DEFAULT_MONEYPRINTER = "http://127.0.0.1:8085"
STUDIO_ENGINE_STARTUP_TIMEOUT_SECONDS = 120


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    cfg = _load_cfg() or {}
    sec = cfg.get("studio") or {}
    comfy = str(sec.get("comfy_url") or cfg.get("studio_comfy_url")
                or DEFAULT_COMFY).rstrip("/")
    raw_mp = str(sec.get("moneyprinter_url") or cfg.get("studio_moneyprinter_url") or "").strip()
    mp = (raw_mp or DEFAULT_MONEYPRINTER).rstrip("/")
    model = str(sec.get("model") or cfg.get("studio_model") or "").strip()
    video_model = str(sec.get("video_model") or cfg.get("studio_video_model") or "").strip()
    timeout = int(sec.get("timeout") or 60)
    return {
        "comfy": comfy,
        "model": model,
        "video_model": video_model,
        "timeout": timeout,
        "moneyprinter": mp,
        "mp_custom": bool(raw_mp),
    }


def _is_mp_response(r) -> bool:
    """Строго отличить MoneyPrinterTurbo API от другого сервера (например llama-server на 8080)."""
    if getattr(r, "status_code", 500) != 200:
        return False
    try:
        data = r.json()
    except Exception:
        return False
    if isinstance(data, dict) and "error" in data and not data.get("data"):
        return False
    return isinstance(data, (dict, list))


def _mp_up(cfg: dict) -> bool:
    """Проверить readiness MoneyPrinterTurbo через ping (новый API) или legacy config."""
    if requests is None:
        return False
    base_url = str(cfg.get("moneyprinter") or "").rstrip("/")
    try:
        timeout = min(float(cfg.get("timeout") or 5), 10)
    except (TypeError, ValueError):
        timeout = 5
    try:
        ping = requests.get(base_url + "/ping", timeout=timeout)
        if getattr(ping, "status_code", 500) == 200:
            try:
                ping_data = ping.json()
            except Exception:
                ping_data = str(getattr(ping, "text", "") or "").strip().strip('"')
            if ping_data == "pong":
                return True
    except Exception:
        pass
    try:
        legacy = requests.get(base_url + "/api/v1/config", timeout=timeout)
        return _is_mp_response(legacy)
    except Exception:
        return False


def _engine_api_ready(engine: str, cfg: dict) -> bool:
    """Проверить готовность HTTP/API, ограничивая один зонд коротким тайм-аутом."""
    probe_cfg = dict(cfg or {})
    try:
        configured_timeout = float(probe_cfg.get("timeout") or 5)
    except (TypeError, ValueError):
        configured_timeout = 5.0
    probe_cfg["timeout"] = max(0.5, min(configured_timeout, 5.0))
    if engine == "comfyui":
        return _is_up(probe_cfg)
    if engine == "moneyprinter":
        return _mp_up(probe_cfg)
    return False


def _engine_log_tail(engine: str, limit: int = 3000) -> str:
    """Прочитать хвост журнала запуска движка, если он существует."""
    from pathlib import Path
    try:
        path = Path(_engines_dir()) / f"{engine}.log"
        return path.read_text(encoding="utf-8", errors="replace")[-max(1, int(limit)):].strip()
    except Exception:
        return ""


def _find_installed_engine_dir(eng: str) -> str:
    """Быстрая локальная проверка наличия установленного движка на диске (без HTTP)."""
    from pathlib import Path
    eng_root = Path(_engines_dir())
    home = Path.home()
    if eng == "comfyui":
        candidates = [
            eng_root / "ComfyUI",
            eng_root / "ComfyUI_windows_portable" / "ComfyUI",
            home / "ComfyUI",
            home / "ComfyUI_windows_portable" / "ComfyUI",
            Path("C:/ComfyUI"),
            Path("C:/ComfyUI_windows_portable/ComfyUI"),
            Path("D:/ComfyUI"),
            Path("D:/ComfyUI_windows_portable/ComfyUI"),
        ]
        return next((str(p) for p in candidates if (p / "main.py").is_file()), "")
    candidates = [
        eng_root / "MoneyPrinterTurbo",
        home / "MoneyPrinterTurbo",
        Path("C:/MoneyPrinterTurbo"),
        Path("D:/MoneyPrinterTurbo"),
    ]
    return next((str(p) for p in candidates if (p / "main.py").is_file() or (p / "webui.py").is_file()), "")


def _download_local_media(url: str, subdir: str, fallback_name: str) -> str:
    """Попытаться скачать сгенерированный локальным движком файл в data/studio/."""
    import os
    from urllib.parse import urlparse
    u = str(url or "").strip()
    if not u:
        return ""
    if os.path.isfile(u):
        return u
    parsed = urlparse(u)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in ("127.0.0.1", "localhost", "::1"):
        return ""
    if requests is None:
        return ""
    try:
        r = requests.get(u, timeout=30)
        if not getattr(r, "ok", False) or not getattr(r, "content", b""):
            return ""
        name = os.path.basename(parsed.path) or fallback_name
        dest_dir = os.path.join(_history_dir(), subdir) if subdir else _history_dir()
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, name)
        with open(dest, "wb") as fh:
            fh.write(r.content)
        return dest
    except Exception:
        return ""


def studio_movie(prompt: str, script: str = "") -> str:
    """Сгенерировать фильм через MoneyPrinterTurbo (confirm).

    Отправляет задачу генерации видео в MoneyPrinterTurbo (REST API:
    POST /api/v1/video/generate → poll GET /api/v1/video/tasks/<id>),
    ожидает готовности и получает путь к готовому ролику. Если
    MoneyPrinterTurbo не запущен или не настроен — честный пропуск.
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия-фильм: пустой промпт — ничего не сгенерировано."
    cfg = _cfg()
    mp_ready = _mp_up(cfg)
    # Если пользователь сам не переопределял URL и 8085 не отвечает, проверим legacy-порт 8080
    # только в случае, если там сидит именно MoneyPrinterTurbo (не llama-server!)
    if not mp_ready and not cfg.get("mp_custom") and cfg["moneyprinter"] != "http://127.0.0.1:8080":
        legacy_cfg = dict(cfg, moneyprinter="http://127.0.0.1:8080")
        if _mp_up(legacy_cfg):
            cfg = legacy_cfg
            mp_ready = True
    if not mp_ready:
        mp_dir = _find_installed_engine_dir("moneyprinter")
        if mp_dir:
            return (
                f"Студия-фильм: MoneyPrinterTurbo не доступен на {cfg['moneyprinter']} "
                f"(установлен в {mp_dir}, но не запущен). Нажмите «▶ MoneyPrinter» в Студии."
            )
        return (
            f"Студия-фильм: MoneyPrinterTurbo не доступен на {cfg['moneyprinter']} "
            "и не установлен на ПК. Нажмите «⬇ Установить MoneyPrinter» в Студии "
            "или запустите MoneyPrinterTurbo для генерации фильмов."
        )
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
                import os
                url = str(resp.get("video_url") or resp.get("url") or "").strip()
                local_file = _download_local_media(url, "movies", f"{task_id}.mp4")
                if local_file:
                    _record_gen("фильм", prompt, task_id,
                                os.path.basename(local_file), "movies")
                    return f"Студия-фильм: готово ({task_id}) — {local_file}"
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
        return False, {"error": f"HTTP {r.status_code}: {data}", "raw_json": data, "status_code": r.status_code}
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


def _comfy_list_checkpoints(cfg: dict) -> tuple[bool, list[str]]:
    """Получить список доступных чекпоинтов ComfyUI (/models/checkpoints или /object_info)."""
    ok, data = _api(cfg, "GET", "/models/checkpoints")
    if ok and isinstance(data, list):
        return True, [str(x).strip() for x in data if str(x).strip()]
    ok2, info = _api(cfg, "GET", "/object_info/CheckpointLoaderSimple")
    if ok2 and isinstance(info, dict):
        try:
            ckpts = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
            if isinstance(ckpts, list):
                return True, [str(x).strip() for x in ckpts if str(x).strip()]
        except Exception:
            pass
    return False, []


def _comfy_node_exists(cfg: dict, node_name: str) -> bool | None:
    """Проверить наличие ноды ComfyUI через /object_info/{node_name}."""
    ok, data = _api(cfg, "GET", f"/object_info/{node_name}")
    if not ok:
        if isinstance(data, dict) and data.get("status_code") == 404:
            return False
        return None
    if isinstance(data, dict):
        return node_name in data and bool(data.get(node_name))
    return None


def _resolve_comfy_checkpoint(cfg: dict, kind: str = "image") -> tuple[str, str | None]:
    """Подобрать реальный чекпоинт из ComfyUI или вернуть понятную подсказку."""
    preferred = cfg.get("video_model") if kind == "video" else cfg.get("model")
    listed, avail = _comfy_list_checkpoints(cfg)
    if not listed:
        return str(preferred or cfg.get("model") or "").strip(), None
    if not avail:
        if kind == "video":
            return "", (
                f"Студия-видео: ComfyUI работает ({cfg['comfy']}), но в папке "
                "`models/checkpoints/` нет ни одной видео-модели (.safetensors). "
                "Положите видео-чекпоинт (например `ltx-video-2b-v0.9.safetensors`) "
                "в папку чекпоинтов ComfyUI и повторите."
            )
        return "", (
            f"Студия: ComfyUI работает ({cfg['comfy']}), но в папке "
            "`models/checkpoints/` нет ни одной модели (.safetensors / .ckpt). "
            "Положите чекпоинт (например SDXL или SD 1.5) в `ComfyUI/models/checkpoints/` и повторите."
        )
    if preferred and preferred in avail:
        return preferred, None
    if kind == "video":
        video_keys = ("ltx", "svd", "wan", "video", "hunyuan", "mochi", "cog")
        for ck in avail:
            low = ck.lower()
            if any(k in low for k in video_keys):
                return ck, None
        return "", (
            f"Студия-видео: в ComfyUI найдены только обычные чекпоинты ({', '.join(avail[:3])}), "
            "но не найден видео-чекпоинт (LTX-Video / SVD / Wan). "
            "Установите видео-модель (например `ltx-video-2b-v0.9.safetensors`) "
            "или укажите её в `studio.video_model`."
        )
    non_video = [ck for ck in avail if not any(k in ck.lower() for k in ("ltx", "svd", "hunyuan", "mochi"))]
    return (non_video[0] if non_video else avail[0]), None


def studio_status() -> str:
    """Проверить доступность студии (ComfyUI + MoneyPrinterTurbo)."""
    cfg = _cfg()
    ok, data = _api(cfg, "GET", "/system_stats")
    mp_up = _mp_up(cfg)
    if mp_up:
        mp = f"MoneyPrinterTurbo доступен ({cfg['moneyprinter']})"
    else:
        mp_dir = _find_installed_engine_dir("moneyprinter")
        mp = (
            f"MoneyPrinterTurbo не доступен ({cfg['moneyprinter']}; установлен в {mp_dir} — нажмите ▶ MoneyPrinter)"
            if mp_dir else f"MoneyPrinterTurbo не доступен ({cfg['moneyprinter']})"
        )
    if not ok:
        c_dir = _find_installed_engine_dir("comfyui")
        c_hint = f" (установлен в {c_dir} — нажмите ▶ ComfyUI)" if c_dir else " Запустите ComfyUI и укажите studio.comfy_url."
        return (f"Студия: ComfyUI не доступен на {cfg['comfy']}.{c_hint} "
                f"{mp}. Причина: {data.get('error', 'не откликается')}.")
    try:
        devices = (data.get("devices") or [{}])[0]
        vram = devices.get("vram_total", "?")
        name = devices.get("name", "?")
    except Exception:
        vram, name = "?", "?"
    listed, avail = _comfy_list_checkpoints(cfg)
    ck_info = (
        f"чекпоинтов: {len(avail)}" + (f" ({', '.join(avail[:3])})" if avail else " — нет моделей!")
        if listed else f"модель по умолчанию: {cfg['model'] or 'не задана'}"
    )
    return (f"Студия: ComfyUI жив ({cfg['comfy']}), устройство {name}, "
            f"VRAM {vram}, {ck_info}. {mp}.")


def _next_seed() -> int:
    import time
    return (int(time.time() * 1000) ^ (id(object()) >> 4)) & 0x7FFFFFFF


def _build_workflow(prompt: str, model: str, steps: int, width: int, height: int,
                    seed: int | None = None) -> dict:
    """Построить валидный ComfyUI-workflow (текст→изображение)."""
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": model or "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "CLIPTextEncode",
              "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode",
              "inputs": {"text": "blurry, lowres, watermark, deformed, bad anatomy", "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage",
              "inputs": {"width": width, "height": height, "batch_size": 1}},
        "5": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["2", 0],
                         "negative": ["3", 0], "latent_image": ["4", 0],
                         "seed": int(seed) if seed is not None else _next_seed(),
                         "steps": steps, "cfg": 7.0,
                         "sampler_name": "euler", "scheduler": "normal",
                         "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0],
               "filename_prefix": "noah_studio"}},
    }


def _build_video_workflow(prompt: str, model: str, frames: int,
                          width: int, height: int,
                          seed: int | None = None) -> dict:
    """Построить валидный ComfyUI-workflow для видео (LTX-Video)."""
    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": model or "ltx-video-2b-v0.9.safetensors"}},
        "2": {"class_type": "CLIPTextEncode",
              "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode",
              "inputs": {"text": "blurry, lowres, watermark, static, distorted", "clip": ["1", 1]}},
        "4": {"class_type": "LTXVConditioning",
              "inputs": {"positive": ["2", 0], "negative": ["3", 0], "frame_rate": 24.0}},
        "5": {"class_type": "EmptyLTXVLatentVideo",
              "inputs": {"width": width, "height": height, "length": frames, "batch_size": 1}},
        "6": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["4", 0],
                         "negative": ["4", 1], "latent_image": ["5", 0],
                         "seed": int(seed) if seed is not None else _next_seed(),
                         "steps": 20, "cfg": 3.5,
                         "sampler_name": "euler", "scheduler": "normal",
                         "denoise": 1.0}},
        "7": {"class_type": "VAEDecode", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveAnimatedWEBP",
              "inputs": {"images": ["7", 0], "filename_prefix": "noah_video",
                         "fps": 16.0, "lossless": False, "quality": 85,
                         "method": "default"}},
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


def _format_comfy_error(data) -> str:
    """Сформировать лаконичный и понятный разбор ошибки ComfyUI (без сырой простыни JSON)."""
    if not isinstance(data, dict):
        return str(data)[:300]
    raw_json = data.get("raw_json") if isinstance(data.get("raw_json"), dict) else None
    if raw_json:
        err = raw_json.get("error") or {}
        err_msg = err.get("message") if isinstance(err, dict) else str(err)
        ne = raw_json.get("node_errors") or {}
        parts = []
        if isinstance(ne, dict):
            for nid, info in list(ne.items())[:4]:
                if not isinstance(info, dict):
                    continue
                ctype = info.get("class_type", f"node {nid}")
                errs = info.get("errors") or []
                det = "; ".join(
                    str(e.get("details") or e.get("message") or "")
                    for e in errs[:2] if isinstance(e, dict)
                )
                parts.append(f"{ctype} (#{nid}): {det}" if det else str(ctype))
        if parts:
            head = f"{err_msg}: " if err_msg else ""
            return f"HTTP {data.get('status_code', 400)} — {head}" + " | ".join(parts)
    return str(data.get("error") or data)[:400]


def _download_comfy_output(cfg: dict, fn: str, sub: str = "", ftype: str = "output",
                           *, prompt_id: str) -> str:
    """Write a bounded output atomically in a per-job directory, never execute it."""
    import os
    from pathlib import Path
    from tempfile import NamedTemporaryFile

    if not _valid_prompt_id(prompt_id) or not _valid_comfy_output(fn, sub, ftype):
        return ""
    temp = None
    try:
        root = Path(_history_dir()).resolve() / "comfy_outputs"
        directory = root / prompt_id
        directory.mkdir(parents=True, exist_ok=True)
        if root.is_symlink() or directory.resolve() != directory:
            return ""
        dest = directory / fn
        if dest.is_file() and not dest.is_symlink() and dest.stat().st_size:
            return str(dest)
        with requests.get(cfg["comfy"] + "/view",
                          params={"filename": fn, "subfolder": sub, "type": ftype},
                          timeout=min(cfg["timeout"], 30), allow_redirects=False,
                          stream=True) as response:
            if response.status_code != 200:
                return ""
            total = 0
            with NamedTemporaryFile(dir=directory, delete=False) as handle:
                temp = handle.name
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    total += len(chunk)
                    if total > 256 * (1 << 20):
                        return ""
                    handle.write(chunk)
            if not total:
                return ""
            os.replace(temp, dest)
            return str(dest)
    except (OSError, ValueError, ImportError):
        return ""
    finally:
        if temp is not None:
            try:
                os.unlink(temp)
            except OSError:
                pass


def _valid_prompt_id(prompt_id) -> bool:
    import re
    return isinstance(prompt_id, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,100}", prompt_id))


def _valid_comfy_output(fn, sub, ftype) -> bool:
    from pathlib import PurePosixPath, PureWindowsPath
    import re
    if (ftype != "output" or not isinstance(fn, str) or not isinstance(sub, str)
            or len(fn) > 180 or len(sub) > 250 or PureWindowsPath(fn).is_reserved()
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', fn) or fn.startswith('.')):
        return False
    if sub and any(not re.fullmatch(r"[\w .-]+", piece) or piece in {".", ".."}
                   for piece in sub.split("/")):
        return False
    return PurePosixPath(fn).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mov"}


def _comfy_job_path(prompt_id: str):
    from pathlib import Path
    return Path(_history_dir()) / "comfy_jobs" / f"{prompt_id}.json"


def _save_comfy_job(prompt_id: str, job: dict) -> bool:
    import os
    from tempfile import NamedTemporaryFile
    path = _comfy_job_path(prompt_id)
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
            tmp = handle.name
            json.dump(job, handle, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError:
        return False
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _comfy_result(cfg: dict, prompt_id: str, job: dict) -> str | None:
    ok, history = _api(cfg, "GET", f"/history/{prompt_id}")
    if not ok or not isinstance(history, dict):
        return f"Студия: не удалось проверить задание {prompt_id}. Повторно генерация не отправлялась."
    row = history.get(prompt_id)
    if not isinstance(row, dict):
        return None
    status = row.get("status")
    if isinstance(status, dict) and status.get("status_str") == "error":
        return f"Студия: ComfyUI сообщил об ошибке задания {prompt_id}."
    outputs = row.get("outputs")
    if not isinstance(outputs, dict):
        return None
    for node in outputs.values():
        if not isinstance(node, dict):
            continue
        for key in ("images", "gifs", "videos"):
            items = node.get(key)
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict):
                    continue
                fn, sub, ftype = item.get("filename"), item.get("subfolder", ""), item.get("type", "output")
                if not _valid_comfy_output(fn, sub, ftype):
                    continue
                local = _download_comfy_output(cfg, fn, sub, ftype, prompt_id=prompt_id)
                if not local:
                    return f"Студия: {job['label']} готово на сервере (prompt_id={prompt_id}), но файл не сохранён локально."
                if not job.get("recorded") and _save_comfy_job(prompt_id, {**job, "recorded": True}):
                    _record_gen(job["label"], job["prompt"], prompt_id, fn, f"comfy_outputs/{prompt_id}")
                return f"Студия: {job['label']} готово (prompt_id={prompt_id}). Файл: {local}"
    return f"Студия: задание {prompt_id} в истории, но поддерживаемый результат не найден."


def studio_collect_result(prompt_id: str) -> str:
    """Recover media for an earlier Noah submission without enqueueing a render."""
    if not _valid_prompt_id(prompt_id):
        return "Студия: неверный ID задания."
    cfg = _cfg()
    try:
        job = json.loads(_comfy_job_path(prompt_id).read_text(encoding="utf-8"))
        if (not isinstance(job, dict) or job.get("base") != cfg["comfy"]
                or not isinstance(job.get("label"), str) or not isinstance(job.get("prompt"), str)):
            raise ValueError
    except (OSError, ValueError):
        return "Студия: Ной не нашёл сохранённое задание для текущего сервера ComfyUI."
    result = _comfy_result(cfg, prompt_id, job)
    if result is not None:
        return result
    ok, queue = _api(cfg, "GET", "/queue")
    if ok and isinstance(queue, dict):
        for key, state in (("queue_running", "выполняется"), ("queue_pending", "ожидает в очереди")):
            entries = queue.get(key)
            if isinstance(entries, list) and any(isinstance(item, list) and len(item) > 1
                                                 and item[1] == prompt_id for item in entries):
                return f"Студия: задание {prompt_id} {state}. Генерация повторно не запускалась."
    return f"Студия: состояние задания {prompt_id} не подтверждено. Генерация повторно не запускалась."


def _run_workflow(cfg: dict, workflow: dict, label: str,
                  wait_rounds: int = 30, wait_sec: int = 3) -> str:
    """Submit once and persist the prompt ID before polling."""
    import time
    ok, data = _api(cfg, "POST", "/prompt", json={"prompt": workflow})
    if not ok:
        return f"Студия: результат отправки не подтверждён — {_format_comfy_error(data)}. Автоповтора не было."
    prompt_id = data.get("prompt_id") if isinstance(data, dict) else None
    if not _valid_prompt_id(prompt_id):
        return "Студия: сервер не вернул корректный ID; повторно запрос не отправлялся."
    node = workflow.get("2")
    prompt = (node.get("inputs") or {}).get("text", "") if isinstance(node, dict) else ""
    job = {"base": cfg["comfy"], "label": label, "prompt": str(prompt)[:200]}
    saved = _save_comfy_job(prompt_id, job)
    for _ in range(wait_rounds):
        time.sleep(wait_sec)
        result = _comfy_result(cfg, prompt_id, job)
        if result is not None:
            return result
    recovery = ("проверьте результат по этому ID, не отправляя ещё одну генерацию"
                if saved else "ID не сохранился локально; проверьте задание в ComfyUI")
    return f"Студия: ожидание задания {prompt_id} истекло — {recovery}."


register(Action(name="studio_collect_result",
                description="Проверить ранее отправленное Ноем задание ComfyUI по prompt_id и забрать готовый файл без повторной генерации.",
                parameters={"type": "object", "properties": {"prompt_id": {"type": "string"}},
                            "required": ["prompt_id"]},
                risk="safe", func=studio_collect_result))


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
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия: пустой промпт — ничего не сгенерировано."
    cfg = _cfg()
    if not _is_up(cfg):
        return (f"Студия: ComfyUI не доступен на {cfg['comfy']}. "
                "Запустите ComfyUI перед генерацией фото.")
    ckpt, ckpt_err = _resolve_comfy_checkpoint(cfg, kind="image")
    if ckpt_err:
        return ckpt_err
    _maybe_auto_unload_vram(cfg)
    prompt, steps, width, height, _ = _apply_style(
        prompt, style, int(steps or 20), int(width or 1024),
        int(height or 1024), 16)
    steps = max(1, min(int(steps or 20), 100))
    width = max(64, min(int(width or 1024), 4096))
    height = max(64, min(int(height or 1024), 4096))
    workflow = _build_workflow(prompt, ckpt or cfg["model"], steps, width, height)
    return _run_workflow(cfg, workflow, "фото")


# ---------------------------------------------------------------------------
# Языковая защита для Студии (исключаем срыв Qwen/LLM в китайский и мета-вывод)
# ---------------------------------------------------------------------------
import re as _re

_CJK_CHAR_RE = _re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")
_THINK_CLOSED_RE = _re.compile(r"<think>.*?</think>", _re.S | _re.I)
_THINK_OPEN_RE = _re.compile(r"<think>.*$", _re.S | _re.I)


def _has_cjk(text: str) -> bool:
    return bool(_CJK_CHAR_RE.search(str(text or "")))


def _detect_target_lang(prompt: str, ui_lang: str = "ru") -> str:
    txt = str(prompt or "")
    if _has_cjk(txt):
        return "cjk"
    if _re.search(r"[іїєґІЇЄҐ]", txt):
        return "uk"
    if _re.search(r"[әғқңөұүһӘҒҚҢӨҰҮҺ]", txt):
        return "kk"
    if _re.search(r"[а-яА-ЯёЁ]", txt):
        return "ru"
    if len(_re.findall(r"[A-Za-z]{2,}", txt)) >= 2:
        return "en"
    lang = str(ui_lang or "ru").strip().lower()
    return lang if lang in ("ru", "en", "uk", "kk", "de", "fr", "es") else "ru"


def _lang_system_guard(lang: str) -> str:
    guards = {
        "ru": (
            "ЯЗЫК ОТВЕТА: СТРОГО ТОЛЬКО РУССКИЙ (кириллица). "
            "Категорически запрещено использовать китайские, японские или корейские иероглифы, "
            "переключаться на другой язык в середине текста или писать мета-комментарии о переводе. "
            "Выводи только готовый чистый текст без тегов <think>."
        ),
        "uk": (
            "МОВА ВІДПОВІДІ: ЛИШЕ УКРАЇНСЬКА (кирилиця). "
            "Суворо заборонено використовувати китайські, японські чи корейські ієрогліфи "
            "та службові коментарі про переклад. Виводь лише чистий текст."
        ),
        "kk": (
            "ЖАУАП ТІЛІ: ТЕК ҚАНА ҚАЗАҚ ТІЛІ. "
            "Қытай, жапон немесе корей иероглифтерін және қызметтік түсіндірмелерді жазуға тыйым салынады."
        ),
        "en": (
            "OUTPUT LANGUAGE: STRICTLY ENGLISH ONLY. "
            "Never switch to Chinese, Japanese, or Korean characters mid-response "
            "and never output translation meta-commentary or <think> tags."
        ),
    }
    return guards.get(lang, guards["ru"])


def _clean_studio_llm_text(text: str) -> str:
    s = str(text or "")
    s = _THINK_CLOSED_RE.sub("", s)
    s = _THINK_OPEN_RE.sub("", s)
    return s.strip()


def _strip_unexpected_cjk(text: str, lang: str) -> tuple[str, bool]:
    """Удалить CJK-срыв и китайские мета-блоки, если исходный запрос не был на CJK."""
    s = _clean_studio_llm_text(text)
    if lang == "cjk" or not _has_cjk(s):
        return s, False
    kept_lines: list[str] = []
    for raw_ln in s.splitlines():
        m = _CJK_CHAR_RE.search(raw_ln)
        if not m:
            kept_lines.append(raw_ln)
            continue
        # Если CJK появился в середине строки (например «ждал его反应过快，...»),
        # оставляем только чистую часть до иероглифов.
        prefix = raw_ln[:m.start()].rstrip(" \t*#-_—:,;([{«\"'")
        if prefix and len(_re.findall(r"[а-яА-ЯёЁa-zA-Z0-9]", prefix)) >= 3:
            if not prefix.endswith((".", "!", "?", "…")):
                prefix += "."
            kept_lines.append(prefix)
    cleaned = "\n".join(kept_lines)
    cleaned = _re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, True


def _studio_chat_with_lang_guard(router, messages: list[dict], source_prompt: str,
                                 ui_lang: str = "ru", role: str = "main",
                                 task_profile: str = "", unlimited: bool | None = None) -> str:
    """Вызов Router.chat с жёсткой проверкой языка и автоматическим retry при срыве в CJK."""
    target_lang = _detect_target_lang(source_prompt, ui_lang)

    def _call(msgs: list[dict], temp: float | None = None) -> str:
        kw = {"tools": None, "role": role}
        if task_profile:
            kw["task_profile"] = task_profile
        if unlimited is not None:
            kw["unlimited"] = unlimited
        if temp is not None:
            kw["temperature"] = temp
        try:
            ans, _, _ = router.chat(msgs, **kw)
        except TypeError:
            # На случай лёгких mock-роутеров в тестах, не принимающих temperature/task_profile
            kw.pop("temperature", None)
            try:
                ans, _, _ = router.chat(msgs, **kw)
            except TypeError:
                ans, _, _ = router.chat(msgs, tools=None, role=role)
        return str(ans or "").strip()

    first_raw = _call(messages)
    if not first_raw or first_raw.startswith("[ОШИБКА]"):
        return first_raw
    first_clean = _clean_studio_llm_text(first_raw)
    if target_lang == "cjk" or not _has_cjk(first_clean):
        return first_clean

    # LLM сорвалась на китайские/японские/корейские иероглифы — перегенерируем один раз при низкой температуре
    retry_msgs = list(messages) + [
        {
            "role": "user",
            "content": (
                "ОШИБКА ЯЗЫКА: твой предыдущий ответ содержал китайские или иные иероглифы. "
                f"{_lang_system_guard(target_lang)} "
                "Напиши ответ заново полностью с нуля без единого иероглифа."
            ),
        }
    ]
    second_raw = _call(retry_msgs, temp=0.35)
    if second_raw and not second_raw.startswith("[ОШИБКА]"):
        second_clean = _clean_studio_llm_text(second_raw)
        if not _has_cjk(second_clean):
            return second_clean
        stripped2, _ = _strip_unexpected_cjk(second_clean, target_lang)
        stripped1, _ = _strip_unexpected_cjk(first_clean, target_lang)
        return stripped2 if len(stripped2) >= len(stripped1) else stripped1

    stripped1, _ = _strip_unexpected_cjk(first_clean, target_lang)
    return stripped1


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
        ui_lang = str((cfg.get("ui") or {}).get("language") or "ru")
        target_lang = _detect_target_lang(prompt, ui_lang)
        sys_prompt = (
            f"Напиши качественный текст по существу (ориентир объёма: до {limit_words} слов).\n"
            f"{_lang_system_guard(target_lang)}"
        ).strip()
        answer_s = _studio_chat_with_lang_guard(
            router,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": prompt},
            ],
            source_prompt=prompt,
            ui_lang=ui_lang,
            role="main",
        )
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
    честный пропуск. MoneyPrinterTurbo — отдельный путь (фильмы).
    При указании style применяется сохранённый пресет стиля.
    """
    prompt = str(prompt or "").strip()
    if not prompt:
        return "Студия-видео: пустой промпт — ничего не сгенерировано."
    cfg = _cfg()
    if not _is_up(cfg):
        return ("Студия-видео: ComfyUI не доступен на "
                f"{cfg['comfy']}. Запустите ComfyUI с LTX-Video для генерации видео.")
    ckpt, ckpt_err = _resolve_comfy_checkpoint(cfg, kind="video")
    if ckpt_err:
        return ckpt_err
    has_ltx = _comfy_node_exists(cfg, "LTXVConditioning")
    if has_ltx is False:
        return (
            "Студия-видео: в вашем ComfyUI отсутствуют ноды LTX-Video (`LTXVConditioning`). "
            "Обновите ComfyUI или установите LTX-Video ноды и повторите."
        )
    _maybe_auto_unload_vram(cfg)
    prompt, _, width, height, frames = _apply_style(
        prompt, style, 20, int(width or 768), int(height or 512),
        int(frames or 16))
    frames = max(2, min(int(frames or 16), 64))
    width = max(64, (min(int(width or 768), 1920) // 32) * 32)
    height = max(64, (min(int(height or 512), 1080) // 32) * 32)
    workflow = _build_video_workflow(prompt, ckpt or cfg["video_model"] or cfg["model"], frames, width, height)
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
    """Вызвать мозг (studio профиль) с языковой защитой и быстрым фолбэком, если LLM недоступны."""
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
        ui_lang = str((cfg.get("ui") or {}).get("language") or "ru")
        target_lang = _detect_target_lang(prompt, ui_lang)
        guard = _lang_system_guard(target_lang)
        full_sys = f"{system}\n{guard}".strip() if system else guard
        msgs = []
        if full_sys:
            msgs.append({"role": "system", "content": full_sys})
        msgs.append({"role": "user", "content": prompt})
        ans_s = _studio_chat_with_lang_guard(
            router,
            messages=msgs,
            source_prompt=prompt,
            ui_lang=ui_lang,
            role="main",
            task_profile="studio",
            unlimited=unlimited,
        )
        if not ans_s or ans_s.startswith("[ОШИБКА]"):
            return False, ""
        return True, ans_s
    except Exception:
        return False, ""


def _strip_md_title(s: str) -> str:
    txt = _re.sub(r"[*_`#]+", "", str(s or "")).strip()
    return txt.strip(" \t«»\"':.-—") if len(txt) < 3 else txt.strip()


def _parse_outline(raw: str, chapters_count: int, topic: str) -> list[tuple[str, str]]:
    clean_topic = _strip_md_title(topic) or str(topic or "").strip()
    lines = [ln.strip() for ln in str(raw or "").splitlines() if ln.strip()]
    parsed: list[tuple[str, str]] = []
    for ln in lines:
        ln_plain = _re.sub(r"[*_`#]+", "", ln).strip()
        if not ln_plain:
            continue
        is_item = (
            ln_plain[0].isdigit()
            or ln.startswith(("-", "•", "*"))
            or bool(_re.match(r"^(?:глава|chapter|часть)\s+\d+", ln_plain, _re.I))
        )
        if not is_item:
            continue
        cleaned = _re.sub(
            r"^(?:(?:глава|chapter|часть)\s+\d+\s*[.:—-]?\s*|\d+\s*[.)—:-]\s*|[-•*]\s+)",
            "",
            ln_plain,
            flags=_re.I,
        ).strip()
        if cleaned:
            if "—" in cleaned:
                t, d = cleaned.split("—", 1)
            elif ":" in cleaned:
                t, d = cleaned.split(":", 1)
            else:
                t, d = cleaned, clean_topic
            t_clean = _strip_md_title(t)[:120]
            d_clean = _strip_md_title(d)[:300] or clean_topic
            if t_clean and not _has_cjk(t_clean):
                parsed.append((t_clean, d_clean))
        if len(parsed) >= chapters_count:
            break

    default_arcs = [
        "Завязка истории",
        "Новые испытания",
        "Переломный момент",
        "Развязка и итоги",
    ]
    while len(parsed) < chapters_count:
        n = len(parsed) + 1
        if chapters_count == 1:
            parsed.append((clean_topic[:80] or "Глава 1", f"Цельная история по теме: {clean_topic}"))
        else:
            arc = default_arcs[n - 1] if n <= len(default_arcs) else f"Этап {n}"
            parsed.append((f"{arc}", f"Ключевые события этапа {n} по теме: {clean_topic}"))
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

    raw_title = str(title or "").strip()
    if not raw_title or (raw_title == "Книга Ноя" and clean_topic.lower() != "книга ноя"):
        book_title = clean_topic[:70]
    else:
        book_title = raw_title
    target_lang = _detect_target_lang(clean_topic)
    if progress_cb:
        progress_cb(5, "Составляю план книги…")

    outline_raw = ""
    llm_used = False
    if use_llm:
        ok_p, ans_p = _book_chat(
            f"Составь чёткий план книги на тему «{clean_topic}» (жанр: {genre}) ровно из {ch_count} глав.\n"
            "Формат каждой строки: 1. Название главы — краткий сюжет/содержание.\n"
            "Не используй китайские, японские или корейские иероглифы.",
            system=f"Ты опытный писатель и редактор. {_lang_system_guard(target_lang)}",
            unlimited=True,
        )
        if ok_p:
            ans_p_clean, _ = _strip_unexpected_cjk(ans_p, target_lang)
            outline_raw = ans_p_clean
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
                f"Ориентир объёма: ~{wpc} слов. Удерживай преемственность персонажей и фактов из памяти сюжета.\n"
                "Пиши строго на одном языке без перехода на китайский/другие языки и без служебных комментариев."
            )
            ok_c, ans_c = _book_chat(
                prompt_ch,
                system=f"Пиши целостный художественный или экспертный текст главы. {_lang_system_guard(target_lang)}",
                unlimited=True,
            )
            if ok_c:
                ch_clean, _ = _strip_unexpected_cjk(ans_c, target_lang)
                # Если модель сорвалась слишком рано и после удаления CJK осталось мало текста — перегенерируем с жёсткой рамкой
                if len(ch_clean.split()) < 25 and _has_cjk(ans_c):
                    ok_c2, ans_c2 = _book_chat(
                        f"Перепиши заново главу {idx} «{ch_title}» для книги «{book_title}» на тему «{clean_topic}». "
                        f"Сюжет: {ch_desc}. ОБЯЗАТЕЛЬНО только кириллица / русский язык, без иероглифов!",
                        system=_lang_system_guard(target_lang),
                        unlimited=True,
                    )
                    if ok_c2:
                        ch_clean2, _ = _strip_unexpected_cjk(ans_c2, target_lang)
                        if len(ch_clean2) > len(ch_clean):
                            ch_clean = ch_clean2
                ch_text = ch_clean

        if not ch_text:
            ch_text = (
                f"{ch_desc}\n\n"
                f"В рамках главы «{ch_title}» развивается основная линия произведения «{book_title}». "
                f"Опираясь на предыдущий контекст ({story_memory[-1] if story_memory else 'экспозиция'}), "
                f"герои и ключевые идеи переходят к следующему этапу повествования по теме «{clean_topic}»."
            )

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
    export_body = "\n".join(md_lines[2:])  # без дубля # book_title, т.к. title передаётся отдельно

    actual_fmt = fmt_clean
    export_warn = ""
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
            docx_res = office_docx_create(path=out_path, title=book_title, content=export_body)
            if not os.path.isfile(out_path):
                export_warn = f"DOCX не создан ({docx_res}); сохранён .md"
        except Exception as _de:
            export_warn = f"DOCX ошибка ({_de}); сохранён .md"
        if not os.path.isfile(out_path):
            actual_fmt = "md"
            out_path = f"{out_base}.md"
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(md_text)
    elif fmt_clean == "pdf":
        pdf_note = ""
        try:
            from noah.actions.office import office_pdf_create
            pdf_res = office_pdf_create(path=out_path, title=book_title, content=export_body)
            if not os.path.isfile(out_path):
                pdf_note = pdf_res
        except Exception as _pe:
            pdf_note = str(_pe)
        if not os.path.isfile(out_path):
            actual_fmt = "md"
            out_path = f"{out_base}.md"
            export_warn = f"PDF не удалось создать ({pdf_note or 'неизвестная ошибка'}); сохранён .md"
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
    preview = ""
    if built_chapters:
        ch1 = built_chapters[0]
        preview = f"Глава 1. {ch1['title']}\n\n{ch1['text'][:700]}".strip()
    msg = (
        f"Студия-книга: «{book_title}» готова ({len(built_chapters)} глав, "
        f"память сюжета сохранена, формат .{actual_fmt}) → {out_path}"
    )
    if export_warn:
        msg += f"\n⚠️ {export_warn}"
    return {
        "ok": True,
        "title": book_title,
        "chapters": built_chapters,
        "story_memory": story_memory,
        "format": actual_fmt,
        "fmt": actual_fmt,
        "path": out_path,
        "llm_used": llm_used,
        "preview": preview,
        "message": msg,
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
    c = cfg or _cfg()
    eng_root = _engines_dir()
    comfy_dir = _find_installed_engine_dir("comfyui")
    mp_dir = _find_installed_engine_dir("moneyprinter")

    comfy_running = _engine_api_ready("comfyui", c)
    mp_running = _engine_api_ready("moneyprinter", c)

    comfy_proc = _STUDIO_PROCS.get("comfyui")
    mp_proc = _STUDIO_PROCS.get("moneyprinter")
    comfy_alive = comfy_proc is not None and comfy_proc.poll() is None
    mp_alive = mp_proc is not None and mp_proc.poll() is None
    return {
        "comfyui": {
            "installed": bool(comfy_dir),
            "path": comfy_dir,
            "url": c["comfy"],
            # `running` means the API responds; a live child without a healthy API
            # is reported separately, so the UI never presents it as ready.
            "running": comfy_running,
            "api_ready": comfy_running,
            "process_alive": comfy_alive,
            "pid": comfy_proc.pid if comfy_alive else None,
        },
        "moneyprinter": {
            "installed": bool(mp_dir),
            "path": mp_dir,
            "url": c["moneyprinter"],
            "running": mp_running,
            "api_ready": mp_running,
            "process_alive": mp_alive,
            "pid": mp_proc.pid if mp_alive else None,
        },
        "engines_root": str(eng_root),
    }


def _engine_python(ep) -> str:
    """Найти Python движка: его venv/runtime, затем проверенный системный Python; не возвращать Noah.exe или пустой py-launcher."""
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    ep = Path(ep)
    candidates = [
        ep / ".venv" / "Scripts" / "python.exe",
        ep / "venv" / "Scripts" / "python.exe",
        ep / ".venv" / "bin" / "python",
        ep / "venv" / "bin" / "python",
        ep.parent / "python_embeded" / "python.exe",
        ep.parent / "python_embedded" / "python.exe",
    ]
    # Studio engines are normally installed below <Noah>/data/studio/engines.
    # In a portable/source install the usable interpreter may therefore live in
    # an ancestor's runtime/ or project venv, not beside the engine folder.
    for parent in ep.parents:
        candidates.extend((
            parent / "runtime" / "python.exe",
            parent / ".venv" / "Scripts" / "python.exe",
            parent / "venv" / "Scripts" / "python.exe",
            parent / ".venv" / "bin" / "python",
            parent / "venv" / "bin" / "python",
        ))
    explicit = str(os.environ.get("NOAH_ENGINE_PYTHON") or "").strip()
    if explicit:
        candidates.insert(0, Path(explicit).expanduser())
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    if not getattr(sys, "frozen", False):
        return sys.executable

    def _probe_python(executable: str, prefix_args: tuple[str, ...] = ()) -> str:
        try:
            probe = subprocess.run(
                [executable, *prefix_args, "-c", "import sys; print(sys.executable)"],
                capture_output=True, text=True, timeout=8, check=False,
            )
            lines = (probe.stdout or "").strip().splitlines()
            resolved = lines[-1].strip() if lines else ""
            if probe.returncode == 0 and resolved and Path(resolved).is_file():
                return resolved
        except Exception:
            pass
        return ""

    # Probe executables rather than trusting aliases/shims on PATH.
    for command in ("python", "python3"):
        exe = shutil.which(command)
        if exe and "windowsapps" not in exe.lower():
            resolved = _probe_python(exe)
            if resolved:
                return resolved

    # Do not treat the Windows `py.exe` launcher as an interpreter: it can be
    # present even when it has no registered Python runtime (exit code 112).
    py_launcher = shutil.which("py")
    if py_launcher:
        for prefix_args in (("-3",), ()):
            resolved = _probe_python(py_launcher, prefix_args)
            if resolved:
                return resolved
    return ""


def _ensure_moneyprinter_port(ep, port: int) -> None:
    """Настроить config.toml у MoneyPrinterTurbo на свободный порт (по умолчанию 8085, не 8080)."""
    import shutil
    cfg_toml = ep / "config.toml"
    ex_toml = ep / "config.example.toml"
    if not cfg_toml.is_file() and ex_toml.is_file():
        try:
            shutil.copyfile(ex_toml, cfg_toml)
        except Exception:
            return
    if not cfg_toml.is_file():
        return
    try:
        raw = cfg_toml.read_text(encoding="utf-8")
        if _re.search(r"(?m)^\s*listen_port\s*=", raw):
            updated = _re.sub(r"(?m)^(\s*listen_port\s*=\s*)\d+", rf"\g<1>{int(port)}", raw)
        elif "[app]" in raw:
            updated = raw.replace("[app]", f"[app]\nlisten_port = {int(port)}", 1)
        else:
            updated = raw + f"\n[app]\nlisten_port = {int(port)}\n"
        if updated != raw:
            cfg_toml.write_text(updated, encoding="utf-8")
    except Exception:
        pass


def studio_engine_install(engine: str = "comfyui", target_dir: str = "", dry_run: bool = False) -> dict:
    """Установить ComfyUI или MoneyPrinterTurbo; зависимости MPT изолировать в .venv, если возможно."""
    import os
    import shutil
    import subprocess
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

    py_exe = _engine_python(dest)
    requirements = dest / "requirements.txt"
    engine_venv_python = next((
        candidate for candidate in (
            dest / ".venv" / "Scripts" / "python.exe",
            dest / ".venv" / "bin" / "python",
            dest / "venv" / "Scripts" / "python.exe",
            dest / "venv" / "bin" / "python",
        ) if candidate.is_file()
    ), None)
    create_engine_venv = bool(
        eng == "moneyprinter" and engine_venv_python is None and py_exe
        and (requirements.is_file() or not dest.exists())
    )
    venv_dir = dest / ".venv"
    if create_engine_venv:
        venv_python = (
            venv_dir / "Scripts" / "python.exe" if os.name == "nt"
            else venv_dir / "bin" / "python"
        )
        venv_command = [py_exe, "-m", "venv", "--clear", str(venv_dir)]
        install_python = str(venv_python)
    else:
        venv_python = engine_venv_python
        venv_command = []
        install_python = str(engine_venv_python) if engine_venv_python else py_exe
    clone_command = [git_exe, "clone", "--depth", "1", repo_url, str(dest)]
    pip_command = (
        [install_python, "-m", "pip", "install", "-r", str(requirements)]
        if install_python else []
    )
    steps_plan = [clone_command]
    if venv_command:
        steps_plan.append(venv_command)
    if pip_command:
        steps_plan.append(pip_command)
    if dry_run:
        return {"ok": True, "dry_run": True, "path": str(dest), "commands": steps_plan,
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
    venv_fallback = False
    try:
        if not dest.exists():
            r1 = subprocess.run(clone_command, capture_output=True, text=True, timeout=300, shell=False)
            if r1.returncode != 0:
                return {"ok": False, "message": f"Ошибка git clone {folder_name}: {(r1.stderr or r1.stdout)[:300]}"}
        req_f = dest / "requirements.txt"
        if req_f.is_file():
            if not pip_command:
                return {"ok": False, "path": str(dest),
                        "message": (f"Репозиторий склонирован в {dest}, но не найден рабочий Python "
                                    "для установки зависимостей. Установите Python 3 или задайте "
                                    "NOAH_ENGINE_PYTHON.")}
            if venv_command:
                venv_result = subprocess.run(
                    venv_command, capture_output=True, text=True, timeout=300, shell=False,
                )
                if venv_result.returncode != 0 or not venv_python.is_file():
                    venv_fallback = True
                    shutil.rmtree(venv_dir, ignore_errors=True)
                    if not py_exe:
                        return {"ok": False, "path": str(dest),
                                "message": ("Не удалось создать .venv для MoneyPrinterTurbo и "
                                            "нет рабочего Python для запасной установки.")}
                    pip_command = [py_exe, "-m", "pip", "install", "-r", str(req_f)]
                else:
                    engine_venv_python = venv_python
            r2 = subprocess.run(pip_command, capture_output=True, text=True, timeout=600, shell=False)
            if r2.returncode != 0:
                return {"ok": False, "path": str(dest),
                        "message": f"Репозиторий склонирован в {dest}, но pip install завершился с ошибкой: {(r2.stderr or r2.stdout)[:300]}"}
        if eng == "moneyprinter":
            from urllib.parse import urlparse as _up
            mp_port = _up(_cfg()["moneyprinter"]).port or 8085
            _ensure_moneyprinter_port(dest, mp_port)
        install_note = ""
        if req_f.is_file() and engine_venv_python and not venv_fallback:
            install_note = " Зависимости установлены в изолированное окружение движка."
        elif req_f.is_file() and venv_fallback:
            install_note = " .venv недоступно; зависимости установлены в Python приложения."
        return {"ok": True, "path": str(dest), "message": f"Движок {folder_name} установлен в {dest}.{install_note}"}
    except Exception as exc:
        return {"ok": False, "message": f"Ошибка установки {folder_name}: {exc}"}


def studio_engine_control(engine: str = "comfyui", command: str = "status",
                          auto_unload_llm: bool = True) -> dict:
    """Управление локальным движком студии: status | start | stop | unload_llm."""
    import os
    import subprocess
    import time as _time
    from pathlib import Path
    from urllib.parse import urlparse as _up

    cmd = str(command or "status").strip().lower()
    if cmd == "unload_llm":
        from noah.loadguard import release_vram_for_studio
        return release_vram_for_studio()

    info = discover_studio_engines()
    if cmd == "status":
        c = info["comfyui"]
        m = info["moneyprinter"]

        def _engine_state(entry: dict) -> str:
            if entry.get("api_ready", entry.get("running", False)):
                return "API готов"
            if entry.get("process_alive", False):
                return "процесс жив, API не готов"
            return "остановлен"

        msg = (
            f"ComfyUI: {'установлен (' + c['path'] + ')' if c['installed'] else 'не найден'}, "
            f"{_engine_state(c)} ({c['url']}).\n"
            f"MoneyPrinterTurbo: {'установлен (' + m['path'] + ')' if m['installed'] else 'не найден'}, "
            f"{_engine_state(m)} ({m['url']})."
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
            return {"ok": True, "message": f"Движок {eng} уже доступен по API ({entry['url']})."}
        if entry.get("process_alive", False):
            tail = _engine_log_tail(eng, limit=1200)
            return {
                "ok": False,
                "pid": entry.get("pid"),
                "process_alive": True,
                "message": (
                    f"Движок {eng}: процесс работает, но API ещё не доступен ({entry['url']}); "
                    f"повторный запуск не выполнен, чтобы не создать дубликат. "
                    f"Лог: {tail or 'см. ' + str(Path(_engines_dir()) / f'{eng}.log')}"
                ),
            }
        if not entry["installed"]:
            return {"ok": False, "message": f"Движок {eng} не найден на ПК. Нажмите «Установить {eng}»."}
        vram_note = ""
        if auto_unload_llm:
            from noah.loadguard import release_vram_for_studio
            vr = release_vram_for_studio()
            if vr.get("freed"):
                vram_note = f" ({vr['message']})"
        ep = Path(entry["path"])
        py_exe = _engine_python(ep)
        if not py_exe:
            return {"ok": False, "message": f"Не найден Python для запуска {eng}. Установите Python или venv в {ep}."}
        parsed_u = _up(str(entry["url"] or ""))
        env = dict(os.environ)
        if eng == "comfyui":
            comfy_port = str(parsed_u.port or 8188)
            argv = [py_exe, str(ep / "main.py"), "--listen", "127.0.0.1", "--port", comfy_port]
        else:
            mp_port = int(parsed_u.port or 8085)
            _ensure_moneyprinter_port(ep, mp_port)
            env["LISTEN_PORT"] = str(mp_port)
            env["PORT"] = str(mp_port)
            main_f = ep / "main.py"
            if main_f.is_file():
                argv = [py_exe, str(main_f)]
            else:
                argv = [py_exe, "-m", "streamlit", "run", str(ep / "webui.py"), "--server.port", str(mp_port)]
        log_path = Path(_engines_dir()) / f"{eng}.log"
        try:
            log_fh = open(log_path, "a", encoding="utf-8")
            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=str(ep),
                    env=env,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    shell=False,
                )
            finally:
                log_fh.close()
            _STUDIO_PROCS[eng] = proc
            startup_cfg = _cfg()
            deadline = _time.monotonic() + max(1, int(STUDIO_ENGINE_STARTUP_TIMEOUT_SECONDS))
            while True:
                rc = proc.poll()
                if rc is not None:
                    _STUDIO_PROCS.pop(eng, None)
                    tail = _engine_log_tail(eng, limit=3000)
                    return {
                        "ok": False,
                        "message": (
                            f"Движок {eng} завершился при запуске (код {rc}): "
                            f"{tail or 'см. лог ' + str(log_path)}"
                        ),
                    }
                if _engine_api_ready(eng, startup_cfg):
                    # API health, а не просто жизнь дочернего процесса — критерий успеха.
                    rc = proc.poll()
                    if rc is None:
                        return {
                            "ok": True,
                            "pid": proc.pid,
                            "api_ready": True,
                            "message": f"Движок {eng} запущен и API готово (PID {proc.pid}) на {entry['url']}{vram_note}.",
                        }
                    _STUDIO_PROCS.pop(eng, None)
                    tail = _engine_log_tail(eng, limit=3000)
                    return {
                        "ok": False,
                        "message": (
                            f"Движок {eng} ответил на проверку API, но процесс завершился "
                            f"(код {rc}): {tail or 'см. лог ' + str(log_path)}"
                        ),
                    }
                if _time.monotonic() >= deadline:
                    tail = _engine_log_tail(eng, limit=3000)
                    return {
                        "ok": False,
                        "pid": proc.pid,
                        "process_alive": True,
                        "api_ready": False,
                        "message": (
                            f"Движок {eng} запущен как процесс (PID {proc.pid}), но API "
                            f"не стало доступно за {int(STUDIO_ENGINE_STARTUP_TIMEOUT_SECONDS)} с "
                            f"({entry['url']}). Процесс оставлен работать; остановите его "
                            f"командой studio_engine(command='stop', engine='{eng}') после изучения журнала: "
                            f"{tail or str(log_path)}"
                        ),
                    }
                _time.sleep(1.0)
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
