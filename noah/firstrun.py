"""Визард первого запуска и автоподбор комплекта Ной под железо.

Пользовательский сценарий:
  1) при запуске Ной анализирует ресурсы ПК (ЦП, ОЗУ, VRAM) и все диски;
  2) выбирает оптимальный диск для хранения моделей с достаточным свободным
     местом (сохраняется в config.brains.models_dir);
  3) автоматически подбирает полный комплект моделей под ресурсы ПК:
       • локальный мозг (GGUF чат-модель под ОЗУ/VRAM/диск),
       • модель зрения (Qwen2.5-VL 3B или SmolVLM 500M + mmproj),
       • движок llama-server (PrismML / llama.cpp),
       • голос и слух (Blue TTS v3 + GigaAM-v3 + Whisper);
  4) при отсутствии готовых моделей автоматически скачивает выбранный
     комплект в фоне (с полоской прогресса dlman) без Ollama;
  5) в настройках можно отказаться от облачных (route_mode = local_only)
     или использовать облачные (cloud_first / local_first).
"""
from __future__ import annotations

import logging
import os
import socket
import threading

from noah import hwprobe
from noah.modelstore import (
    discover_storage_candidates,
    hardware_line,
    install,
    is_installed,
    model,
    recommend,
    select,
    select_optimal_models_dir,
    status_line,
)
from noah import modelstore as _ms

log = logging.getLogger("noah.firstrun")
_provision_lock = threading.Lock()
_provision_thread: threading.Thread | None = None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _provision_lock_path():
    from noah.config import app_data_dir
    return app_data_dir() / ".autoprovision.lock"


def _acquire_cross_process_lock() -> bool:
    """Межпроцессный lock между ядром и панелью, чтобы не качать одно и то же дважды."""
    import json
    import time as _t
    lp = _provision_lock_path()
    lp.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(str(lp), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                payload = json.dumps({"pid": os.getpid(), "ts": _t.time()}).encode("utf-8")
                os.write(fd, payload)
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                raw = json.loads(lp.read_text(encoding="utf-8"))
                pid = int(raw.get("pid") or 0)
                ts = float(raw.get("ts") or 0.0)
                if pid == os.getpid():
                    return True
                if _pid_alive(pid) and (_t.time() - ts) < 7200:
                    return False
                lp.unlink(missing_ok=True)
            except Exception:
                try:
                    lp.unlink(missing_ok=True)
                except Exception:
                    return False
        except Exception:
            return True
    return False


def _release_cross_process_lock() -> None:
    try:
        import json
        lp = _provision_lock_path()
        if not lp.exists():
            return
        try:
            raw = json.loads(lp.read_text(encoding="utf-8"))
            if int(raw.get("pid") or 0) == os.getpid():
                lp.unlink(missing_ok=True)
        except Exception:
            lp.unlink(missing_ok=True)
    except Exception:
        pass


def _ollama_reachable(timeout_s: float = 0.35) -> bool:
    """Быстрая проверка: запущен ли локальный Ollama-сервер на 11434."""
    try:
        with socket.create_connection(("127.0.0.1", 11434), timeout=timeout_s):
            return True
    except OSError:
        return False


def _pick_whisper_model(ram_gb: float, setup_profile: str = "recommended") -> str:
    sp = str(setup_profile or "recommended").strip().lower()
    if sp == "lite":
        return "tiny" if ram_gb < 12.0 else "base"
    if sp == "performance" and ram_gb >= 8.0:
        return "small"
    if ram_gb >= 12.0:
        return "small"
    if ram_gb >= 6.0:
        return "base"
    return "tiny"


def build_full_stack_plan(
    prof: dict | None = None,
    *,
    persist_dir: bool = False,
    setup_profile: str | None = None,
) -> dict:
    """Подобрать полный комплект моделей (мозг, зрение, голос, слух) и лучший диск."""
    from noah.config import load as _load_cfg

    cfg = _load_cfg()
    brains_cfg = cfg.get("brains") or {}
    eff_profile = str(setup_profile or brains_cfg.get("setup_profile") or "recommended").strip().lower()
    if eff_profile not in ("recommended", "lite", "performance", "manual"):
        eff_profile = "recommended"

    p = dict(prof or hwprobe.probe())
    storage_cands = discover_storage_candidates()
    best_disk_gb = max(
        [float(p.get("disk_free_gb") or 0.0)]
        + [float(c.get("free_gb") or 0.0) for c in storage_cands]
    )
    eff_prof = dict(p)
    eff_prof["disk_free_gb"] = best_disk_gb

    import inspect as _insp
    _rec_params = _insp.signature(recommend).parameters
    if "role" in _rec_params:
        main_recs = recommend(eff_prof, limit=5, role="main")
        vision_recs = recommend(eff_prof, limit=2, role="vision")
    else:
        main_recs = recommend(eff_prof, limit=5)
        vision_recs = []

    if eff_profile == "lite" and len(main_recs) > 1:
        lite_only = [(s, r) for s, r in main_recs if getattr(s, "profile", "") == "everyday" or float(s.size_gb) <= 3.0]
        if lite_only:
            main_recs = lite_only + [pair for pair in main_recs if pair not in lite_only]
    elif eff_profile == "performance" and len(main_recs) > 1:
        perf_first = sorted(
            main_recs,
            key=lambda pair: (float(getattr(pair[0], "size_gb", 0.0)), pair[0].profile == "strong"),
            reverse=True,
        )
        main_recs = perf_first

    main_spec, main_reason = main_recs[0] if main_recs else (None, "не хватает ресурсов ОЗУ/диска")
    vis_spec, vis_reason = vision_recs[0] if vision_recs else (None, "не хватает ресурсов ОЗУ/диска")
    if eff_profile == "lite" and len(vision_recs) > 1:
        smol = [pair for pair in vision_recs if float(pair[0].size_gb) <= 1.0]
        if smol:
            vis_spec, vis_reason = smol[0]

    # Размер для подбора диска: чат + зрение + голос
    need_gb = 1.0
    if main_spec is not None:
        need_gb += float(main_spec.disk_gb)
    if vis_spec is not None:
        need_gb += float(vis_spec.disk_gb)

    chosen_dir, dir_info = select_optimal_models_dir(
        required_gb=need_gb,
        persist=persist_dir,
        candidates=None,
    )

    ram_gb = float(p.get("ram_gb") or 0.0)
    whisper_tier = _pick_whisper_model(ram_gb, setup_profile=eff_profile)

    try:
        from noah.llama_server import find_server_binary
        need_server = find_server_binary() is None
    except Exception:
        need_server = False

    return {
        "setup_profile": eff_profile,
        "hardware": p,
        "hardware_line": hardware_line(eff_prof),
        "storage_candidates": storage_cands,
        "models_dir": str(chosen_dir),
        "models_dir_reason": dir_info.get("reason", ""),
        "models_dir_free_gb": float(dir_info.get("free_gb") or best_disk_gb),
        "main_model": {
            "id": main_spec.id,
            "name": main_spec.name,
            "size_gb": main_spec.size_gb,
            "reason": main_reason,
            "installed": is_installed(main_spec.id),
        } if main_spec else None,
        "vision_model": {
            "id": vis_spec.id,
            "name": vis_spec.name,
            "size_gb": vis_spec.size_gb,
            "reason": vis_reason,
            "installed": is_installed(vis_spec.id),
        } if vis_spec else None,
        "voice": {
            "mouth": "Blue TTS v3 (ONNX, 44.1 кГц)",
            "ears_primary": "GigaAM-v3 (ONNX int8)",
            "ears_fallback": f"faster-whisper ({whisper_tier})",
        },
        "needs_server_binary": need_server,
        "recommendations": [
            {"id": spec.id, "name": spec.name, "description": spec.description,
             "size_gb": spec.size_gb, "reason": reason}
            for spec, reason in main_recs
        ],
    }


def needs_auto_provision() -> bool:
    """Нужно ли автоматически доустановить базовый локальный стек (мозг или зрение)."""
    from noah.config import load as _load_cfg
    cfg = _load_cfg()
    brains = cfg.get("brains") or {}
    if str(brains.get("setup_profile") or "recommended").strip().lower() == "manual":
        return False
    local = brains.get("local") or {}
    if not local.get("enabled", True):
        return False
    prov = str(local.get("provider") or "llamacpp").strip().lower()
    # Если пользователь явно поднял живую Ollama с моделью — не перебиваем её
    if prov == "ollama" and _ollama_reachable():
        return False
    need_main = _ms.needs_wizard()
    # Если хотя бы одна vision-модель уже установлена, её не качаем повторно
    need_vision = not any(is_installed(v.id) for v in _ms.vision_models())
    return bool(need_main or need_vision)


def auto_provision_stack(*, progress=None, on_step=None, route_mode: str | None = None) -> dict:
    """Автоматически настроить оптимальный диск, модели (мозг + глаза) и скачать недостающее."""
    from noah.config import load as _load_cfg, save as _save_cfg

    plan = build_full_stack_plan(persist_dir=True)
    cfg = _load_cfg()
    brains = cfg.setdefault("brains", {})
    local = brains.setdefault("local", {})
    prov = str(local.get("provider") or "llamacpp").strip().lower()

    # Убираем устаревшие ссылки на ollama / несуществующую gemma3:4b-it-qat, если Ollama нет
    if prov == "ollama" and not _ollama_reachable():
        local["provider"] = "llamacpp"
        cur_base = str(local.get("base_url") or "").strip().rstrip("/")
        if not cur_base or cur_base in ("http://127.0.0.1:11434", "http://localhost:11434"):
            local["base_url"] = "http://127.0.0.1:8080/v1"
        _save_cfg(cfg)

    def _emit(stage: str, msg: str, frac: float | None = None) -> None:
        log.info("автоподбор [%s]: %s", stage, msg)
        if progress is not None and frac is not None:
            try:
                progress(frac, msg)
            except Exception:
                pass
        if on_step is not None:
            try:
                on_step(stage, msg)
            except Exception:
                pass

    _emit("plan", f"Хранилище: {plan['models_dir']} ({plan['models_dir_reason']})", 0.04)

    installed_any: list[str] = []
    errors: list[str] = []

    def _sub_prog(lo: float, hi: float):
        def _cb(frac, note=""):
            if progress is None:
                return
            try:
                f = float(frac)
            except (TypeError, ValueError):
                f = -1.0
            scaled = (lo + max(0.0, min(1.0, f)) * (hi - lo)) if f >= 0 else -1.0
            try:
                progress(scaled, str(note or ""))
            except Exception:
                pass
        return _cb

    # 1. Бинарник llama-server (если ещё не установлен)
    if plan.get("needs_server_binary"):
        _emit("engine", "Скачиваю встроенный движок llama-server…", 0.06)
        try:
            from noah.llama_server import download_prismml_server
            download_prismml_server(progress=_sub_prog(0.06, 0.24))
            installed_any.append("llama-server")
        except Exception as exc:
            errors.append(f"llama-server: {exc}")

    # 2. Основной чат-мозг под железо (с запасными кандидатами при сбое источника)
    main_info = plan.get("main_model")
    chosen_chat_id = (main_info or {}).get("id", "")
    if main_info and not main_info.get("installed"):
        candidates = [main_info] + [
            r for r in (plan.get("recommendations") or [])
            if isinstance(r, dict) and r.get("id") and r.get("id") != main_info["id"]
        ]
        main_ok = False
        main_errs: list[str] = []
        for idx_c, cand in enumerate(candidates):
            mid = str(cand["id"])
            cname = str(cand.get("name") or mid)
            cgb = float(cand.get("size_gb") or 0.0)
            note_prefix = "" if idx_c == 0 else "Пробую запасную модель: "
            _emit("main", f"{note_prefix}Устанавливаю локальный мозг: {cname} (~{cgb:.1f} ГБ)…", 0.25)
            try:
                install(mid, progress=_sub_prog(0.25, 0.72))
                eff_route = route_mode or str(brains.get("route_mode") or "local_first")
                select(mid, route_mode=eff_route)
                installed_any.append(mid)
                chosen_chat_id = mid
                main_ok = True
                break
            except Exception as exc:
                main_errs.append(f"{mid}: {exc}")
        if not main_ok and main_errs:
            errors.extend(main_errs[:2])
    elif main_info and main_info.get("installed"):
        # Убеждаемся, что модель выбрана вместо старых заглушек (вроде gemma3:4b-it-qat)
        cur_m = str(local.get("model") or "")
        spec_m = model(main_info["id"])
        if spec_m and (not cur_m or ":" in cur_m or _ms.resolve_model_path(cur_m) is None):
            select(main_info["id"], route_mode=route_mode or str(brains.get("route_mode") or "local_first"))

    # 3. Локальная VLM-модель зрения (глаза + mmproj)
    vis_info = plan.get("vision_model")
    if vis_info and not vis_info.get("installed"):
        vid = vis_info["id"]
        _emit("vision", f"Устанавливаю модель зрения: {vis_info['name']} (~{vis_info['size_gb']:.2f} ГБ)…", 0.74)
        try:
            install(vid, progress=_sub_prog(0.74, 0.96))
            select(vid)
            installed_any.append(vid)
        except Exception as exc:
            errors.append(f"{vid}: {exc}")
    elif vis_info and vis_info.get("installed"):
        cfg_now = _load_cfg()
        ss = cfg_now.setdefault("screensense", {})
        if not ss.get("vision_model") or ss.get("vision_model") in ("moondream", "auto"):
            select(vis_info["id"])

    # 4. Запуск локального llama-server, если чат-модель на месте
    try:
        from noah.llama_server import ensure_for_config
        ensure_for_config()
    except Exception:
        pass

    try:
        from noah.modelstore import sync_models_to_knowledge
        sync_models_to_knowledge(event="autoprovision", extra=chosen_chat_id or "ok")
    except Exception:
        pass

    _emit("done", "Автоподбор и загрузка завершены." if not errors else "Завершено с предупреждениями.", 1.0)
    return {
        "ok": len(errors) == 0,
        "chat_model": chosen_chat_id,
        "vision_model": (vis_info or {}).get("id", ""),
        "models_dir": plan.get("models_dir", ""),
        "plan": plan,
        "installed": installed_any,
        "errors": errors,
    }


def is_provision_running() -> bool:
    """True, пока идёт фоновое авто-скачивание моделей (в этом или другом процессе Ной)."""
    with _provision_lock:
        if _provision_thread is not None and _provision_thread.is_alive():
            return True
    try:
        import json
        import time as _t
        lp = _provision_lock_path()
        if lp.exists():
            raw = json.loads(lp.read_text(encoding="utf-8"))
            pid = int(raw.get("pid") or 0)
            ts = float(raw.get("ts") or 0.0)
            if _pid_alive(pid) and (_t.time() - ts) < 7200:
                return True
    except Exception:
        pass
    return False


def auto_provision_async(
    *,
    progress=None,
    on_step=None,
    on_done=None,
    force: bool = False,
) -> threading.Thread | None:
    """Запустить автоподбор и скачивание комплекта в фоне (не блокируя GUI и не дублируясь)."""
    if not force and (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")):
        return None
    global _provision_thread
    with _provision_lock:
        if _provision_thread is not None and _provision_thread.is_alive():
            return _provision_thread
        if not force and not needs_auto_provision():
            if on_done is not None:
                try:
                    on_done({"ok": True, "skipped": True})
                except Exception:
                    pass
            return None
        if not _acquire_cross_process_lock():
            if on_done is not None:
                try:
                    on_done({"ok": True, "skipped": True})
                except Exception:
                    pass
            return None

        def _worker() -> None:
            res: dict = {}
            try:
                res = auto_provision_stack(progress=progress, on_step=on_step)
            except Exception as exc:
                res = {"ok": False, "error": str(exc), "errors": [str(exc)]}
            finally:
                _release_cross_process_lock()
            if on_done is not None:
                try:
                    on_done(res)
                except Exception:
                    pass

        _provision_thread = threading.Thread(
            target=_worker, daemon=True, name="noah-auto-provision"
        )
        _provision_thread.start()
        return _provision_thread


def needs_wizard() -> bool:
    """Нужно ли показать визард первого запуска (см. modelstore)."""
    return _ms.needs_wizard()


def wizard_plan() -> dict:
    """Железо + рекомендации + оптимальный диск + состояние — для панели/консоли."""
    full = build_full_stack_plan(persist_dir=False)
    return {
        "needed": needs_wizard(),
        "hardware": full["hardware"],
        "hardware_line": full["hardware_line"],
        "models_dir": full["models_dir"],
        "models_dir_reason": full["models_dir_reason"],
        "vision_model": full["vision_model"],
        "voice": full["voice"],
        "recommendations": full["recommendations"],
        "status": status_line(),
    }


def run_wizard(choose=None, progress=None, route_mode: str = "local_first") -> dict:
    """Показать визард и провести первого запуска.

    choose(recommendations: list[dict]) -> str | None:
        колбэк выбора модели (GUI/консоль). Если None — берётся первая
        рекомендация (автоприём — визард не блокирует пользователя).
    progress(p: float, note: str):
        прогресс загрузки модели (по закону dlman).

    Результат — отчёт dict: ok, chosen, installed, message.
    """
    plan = wizard_plan()
    recs = plan.get("recommendations") or []
    if not recs:
        return {
            "ok": False,
            "message": ("Железо не позволяет ни одну модель каталога "
                        "(не хватает ОЗУ/VRAM/диска) — используйте облачные "
                        "мозги или ослабьте требования диска."),
        }

    chosen_id = None
    if choose is not None:
        try:
            chosen_id = choose(recs)
        except Exception as e:                                     # noqa: BLE001
            log.warning("колбэк выбора упал (%s) — автовыбор первой модели", e)
    if not chosen_id or not model(chosen_id):
        chosen_id = recs[0]["id"]
        log.info("визард: выбрана автоматически лучшая рекомендация %s", chosen_id)

    spec = model(chosen_id)
    # 1) загрузка модели в корень программы
    install(chosen_id, progress=progress)
    # 2) выбор модели + настройка route-mode
    select(chosen_id, route_mode=route_mode)
    return {
        "ok": True,
        "chosen": chosen_id,
        "chosen_name": spec.name,
        "message": (f"Модель {spec.name} установлена и выбрана. Ной работает "
                    "с ней локально — без Ollama, всё внутри программы. "
                    "Облачные мозги: настройки → маршрут (local_only/cloud_first)."),
    }
