"""Контроль нагрузки Ноя: фоновая работа и показатели ЦП, ОЗУ и GPU.

GUI, надзиратель, саморазвитие работают в фоне и параллельно; нагрузка системы:
  • в активном взаимодействии (голос, обработка запроса) — 30–40%;
  • в простое — 0–3%.
Разрешено использовать ЦП, оперативную память и видеокарту.

Нагрузка считается по ТРЁМ ресурсам — процессор (ЦП), память (ОЗУ) и
видеокарта (GPU), — и цифра в журнале/панели отражает реальную нагрузку,
что Ной живёт только на процессоре.

Этот модуль — лёгкий измеритель нагрузки процесса Ной:
  • псутил, если есть (точное CPU/RAM), иначе запасной путь через
    time.process_time (CPU-время процесса);
  • GPU — через nvidia-smi (noah/hwprobe.nvidia_load): загрузка
    видеокарты и занятая видеопамять; нет NVIDIA — честно пропускаем;
  • периодический даемный поток-измеритель (интервал регулируется
    bgops — в простое минимальный, при активности — чаще);
  • нет новых баз, нет сетевания — только journal и in-memory значения.

Важно: модуль НЕ паузы другие службы — он только измеряет и подсказывает
bgops, как регулировать интервалы фоновых опросов.
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("noah.loadguard")

_lock = threading.Lock()
_last: dict = {}
_thread: threading.Thread | None = None
_stop_evt = threading.Event()
_interval: float = 30.0
_heavy_profile: str | None = None

# Профили тяжёлых вычислений, снимающие пороги простоев
UNLIMITED_HEAVY_PROFILES = frozenset({
    "scientific", "studio", "training", "appgen", "rag", "code_review", "unlimited",
})

# Порог «в простое»: больше — что-то фоновое дёргает система.
# Цель пользователя: в простое 0–3% нагрузки (на процесс Ной).
IDLE_CPU_PCT_MAX = 5.0
# v0.36.4: потолок памяти процесса — выше 3 ГБ в простое это уже не «0–3 %».
IDLE_MEM_GB_MAX = 3.0
# Вклад GPU в общую нагрузку: 100 % загрузки видеокарты = 100 % по шкале.
# В «простое» видеокарта Ноя молчит (модель речи — на процессоре), поэтому
# всплеск GPU — это либо мозг на GPU, либо чужая программа: пишем в журнал.
IDLE_GPU_PCT_MAX = 10.0


def _psutil():
    try:
        import psutil
        return psutil
    except Exception:
        return None


def sample(interval: float = 1.0) -> dict:
    """Снять одно измерение нагрузки процесса Ной. Не бросает.

    v0.36.3 «Нагрузка — про Ной, а не про весь компьютер»: раньше мерили
    psutil.Process() без PID, то есть ПЕРВЫЙ процесс в списке (на Windows —
    «System Idle Process»/подсистема), и цифры не имели смысла: в журнале
    хозяина «нагрузка в простое выше цели: CPU 405.6 %» при простое.
    Теперь — os.getpid() и сумма по всем потокам процесса, делённая на
    число ядер: 100 % = одно ядро целиком.

    v0.36.4 «Не только ЦП»: к ЦП добавлены ОЗУ (ГБ процесса) и видеокарта
    (загрузка GPU и занятая видеопамять через nvidia-smi). Итоговая цифра
    `load_pct` — доля занятых ресурсов: ЦП + память (доля от всей ОЗУ) +
    GPU, поделённая на число измеренных ресурсов. Так журнал больше не
    говорит «нагрузка 0 %», когда мозг реально считает на видеокарте.
    """
    ps = _psutil()
    out: dict = {}
    if ps is not None:
        try:
            proc = ps.Process(os.getpid())
            # первый замер — baseline (сам интервал не блокируем дважды)
            proc.cpu_percent(interval=None)
            time.sleep(min(1.0, max(0.2, interval / 2)))
            cpu = proc.cpu_percent(interval=None)
            try:
                cores = ps.cpu_count(logical=True) or 1
            except Exception:
                cores = 1
            cpu = float(cpu) / max(1, cores)
            mem = proc.memory_info().rss / (1 << 30)
            out = {
                "cpu_pct": round(float(cpu), 1),
                "mem_gb": round(float(mem), 2),
                "cores": int(cores),
                "source": "psutil",
                "ts": round(time.time(), 1),
            }
        except Exception:
            out = {}
    if not out:
        # запасной путь: CPU-время процесса за интервал (в % от интервала)
        c0 = time.process_time()
        time.sleep(interval)
        c1 = time.process_time()
        out = {
            "cpu_pct": round(100.0 * (c1 - c0) / max(interval, 0.05), 1),
            "mem_gb": 0.0,
            "source": "process_time",
            "ts": round(time.time(), 1),
        }
    _add_gpu(out)
    out["load_pct"] = _weighted_load(out, ps)
    return out


def _add_gpu(out: dict) -> None:
    """Дописать GPU-поля в измерение (нет NVIDIA — поля не появляются)."""
    try:
        from noah.hwprobe import nvidia_load
        g = nvidia_load()
    except Exception:
        g = None
    if not g:
        return
    out["gpu_pct"] = round(float(g.get("util_pct") or 0.0), 1)
    out["vram_used_gb"] = round(float(g.get("vram_used_mb") or 0.0) / 1024.0, 2)
    out["vram_total_gb"] = round(float(g.get("vram_total_mb") or 0.0) / 1024.0, 1)


def _weighted_load(out: dict, ps=None) -> float:
    """Общая нагрузка Ноя: среднее по измеренным ресурсам (ЦП, ОЗУ, GPU).

    • ЦП — проценты процесса от всех ядер (100 % = все ядра);
    • ОЗУ — занятая процессом память как доля от всей памяти системы;
    • GPU — загрузка видеокарты (только если NVIDIA отвечает).
    Не измеренный ресурс в среднем не участвует — никаких «нулей за
    отсутствие видеокарты».
    """
    parts: list[float] = [float(out.get("cpu_pct") or 0.0)]
    mem_gb = float(out.get("mem_gb") or 0.0)
    total_ram = 0.0
    if ps is not None:
        try:
            total_ram = ps.virtual_memory().total / (1 << 30)
        except Exception:
            total_ram = 0.0
    if total_ram > 0.0:
        parts.append(100.0 * mem_gb / total_ram)
    if "gpu_pct" in out:
        parts.append(float(out.get("gpu_pct") or 0.0))
    return round(sum(parts) / max(1, len(parts)), 1)


def last() -> dict:
    with _lock:
        return dict(_last)


def set_interval(seconds: float) -> None:
    """bgops регулирует частоту измерения (проста — редко, актив — чаще)."""
    global _interval
    _interval = max(5.0, float(seconds))


def set_heavy_profile(profile: str | None) -> str | None:
    """Пометить активный режим тяжёлых вычислений (например, 'scientific') без лимита нагрузки."""
    global _heavy_profile
    with _lock:
        val = str(profile or "").strip().lower() or None
        _heavy_profile = val
        return _heavy_profile


def heavy_profile() -> str | None:
    with _lock:
        return _heavy_profile


class heavy_profile_scope:
    """Контекстный менеджер профиля без лимита нагрузки (например, для научных расчётов)."""

    def __init__(self, profile: str = "scientific"):
        self._profile = str(profile or "scientific").strip().lower() or "scientific"
        self._prev: str | None = None

    def __enter__(self):
        self._prev = heavy_profile()
        set_heavy_profile(self._profile)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        set_heavy_profile(self._prev)
        return False


_WARMUP_SEC = 20.0
_WARN_COOLDOWN_SEC = 180.0


def _run() -> None:
    started_mono = time.monotonic()
    last_warn_mono = 0.0
    last_mem_warn_mono = 0.0
    # Не считаем прогрев при старте UI/моделей «нагрузкой в простое»
    _stop_evt.wait(min(_interval, _WARMUP_SEC))
    while not _stop_evt.is_set():
        try:
            s = sample(interval=max(0.5, _interval / 2))
            with _lock:
                _last.update(s)
                prof = _heavy_profile
            # Для тяжёлых профилей (scientific и др.) предупреждения о лимитах нагрузки отключены
            if prof in UNLIMITED_HEAVY_PROFILES:
                _stop_evt.wait(_interval)
                continue
            now_mono = time.monotonic()
            if (now_mono - started_mono) < _WARMUP_SEC:
                _stop_evt.wait(_interval)
                continue
            # в простое — только journal, если что-то выше порога (с rate-limit от спама)
            cpu_val = float(s.get("cpu_pct", 0) or 0.0)
            if cpu_val > IDLE_CPU_PCT_MAX:
                if (now_mono - last_warn_mono) >= _WARN_COOLDOWN_SEC or cpu_val >= 25.0:
                    last_warn_mono = now_mono
                    log.warning("нагрузка в простое выше цели: CPU %.1f%% "
                                "(цель 0–3%%, порог %.0f%%)",
                                cpu_val, IDLE_CPU_PCT_MAX)
                else:
                    log.debug("нагрузка в простое: CPU %.1f%%", cpu_val)
            # v0.36.4: память и видеокарта — тоже повод сказать честно
            mem_val = float(s.get("mem_gb", 0.0) or 0.0)
            if mem_val > IDLE_MEM_GB_MAX:
                if (now_mono - last_mem_warn_mono) >= _WARN_COOLDOWN_SEC:
                    last_mem_warn_mono = now_mono
                    log.warning("память Ноя в простое %.1f ГБ (порог %.1f ГБ) — "
                                "что-то держит модели в памяти",
                                mem_val, IDLE_MEM_GB_MAX)
            if s.get("gpu_pct", 0.0) > IDLE_GPU_PCT_MAX:
                log.info("видеокарта занята: %.0f%% GPU, %.1f из %.1f ГБ "
                         "видеопамяти (это может быть мозг или чужая программа)",
                         s.get("gpu_pct", 0.0), s.get("vram_used_gb", 0.0),
                         s.get("vram_total_gb", 0.0))
        except Exception as e:                                     # noqa: BLE001
            log.debug("loadguard sample failed: %s", e)
        _stop_evt.wait(_interval)


def start(interval: float = 30.0) -> None:
    """Запустить даемный измеритель (один раз)."""
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _stop_evt.clear()
        set_interval(interval)
        _thread = threading.Thread(target=_run, daemon=True,
                                   name="noah-loadguard")
        _thread.start()


def stop() -> None:
    _stop_evt.set()
    global _thread
    _thread = None


def vram_budget_status(budget_gb: float = 5.5) -> dict:
    """Проверить запас VRAM относительно бюджета 5–6 ГБ (IPW)."""
    try:
        from noah.ipw import vram_headroom
        s = last()
        gpu_info = None
        if s and "vram_used_gb" in s:
            gpu_info = {
                "gpu_present": True,
                "gpu_pct": s.get("gpu_pct", 0.0),
                "vram_used_gb": s.get("vram_used_gb", 0.0),
                "vram_total_gb": s.get("vram_total_gb", 0.0),
            }
        return vram_headroom(budget_gb=budget_gb, gpu_info=gpu_info)
    except Exception:
        return {"gpu_present": False, "budget_gb": budget_gb, "status": "unknown"}


def is_unlimited_heavy_mode(cfg: dict | None = None) -> bool:
    """Включено ли снятие лимитов для тяжёлых задач (конфиг или активный heavy-профиль)."""
    if heavy_profile() in UNLIMITED_HEAVY_PROFILES:
        return True
    try:
        if cfg is None:
            from noah.config import load as _load_cfg
            cfg = _load_cfg()
        return bool(((cfg or {}).get("brains") or {}).get("unlimited_heavy_mode", False))
    except Exception:
        return False


def can_run_heavy_task(task_kind: str = "heavy", cfg: dict | None = None,
                       unlimited: bool | None = None) -> tuple[bool, str]:
    """Проверка допуска тяжёлой задачи без искусственного урезания при unlimited_heavy_mode."""
    unlim = is_unlimited_heavy_mode(cfg) if unlimited is None else bool(unlimited)
    if unlim:
        return True, f"Тяжёлая задача «{task_kind}»: режим без ограничений (сняты потолки токенов/шагов/VRAM)."
    s = last()
    cpu = float(s.get("cpu_pct") or 0.0) if s else 0.0
    if cpu > 95.0:
        return True, f"CPU занят ({cpu:.0f}%), задача «{task_kind}» разрешена с предупреждением о нагрузке."
    return True, f"Ресурсы готовы для «{task_kind}»."


def release_vram_for_studio(cfg: dict | None = None) -> dict:
    """Освободить VRAM перед рендером в Студии: выгрузить llama-server и Ollama-модель."""
    freed: list[str] = []
    notes: list[str] = []
    if cfg is None:
        try:
            from noah.config import load as _load_cfg
            cfg = _load_cfg()
        except Exception:
            cfg = {}

    # 1. Остановить управляемые llama-server процессы Ноя (main / role / vision)
    try:
        from noah import llama_server as _ls
        had_procs = bool(getattr(_ls, "_procs", None) or getattr(_ls, "_proc", None))
        if hasattr(_ls, "stop"):
            _ls.stop()
            if had_procs:
                freed.append("llama-server")
        elif hasattr(_ls, "stop_server"):
            _ls.stop_server()
            freed.append("llama-server")
    except Exception as exc:
        notes.append(f"llama-server: {exc}")

    # 2. Попросить Ollama выгрузить активные модели (keep_alive=0), если используется ollama
    try:
        local_cfg = ((cfg or {}).get("brains") or {}).get("local") or {}
        if str(local_cfg.get("provider", "")).lower() == "ollama":
            base_url = str(local_cfg.get("base_url") or "http://127.0.0.1:11434").rstrip("/")
            import requests
            r = requests.get(f"{base_url}/api/ps", timeout=2)
            if r.status_code == 200:
                models = (r.json() or {}).get("models") or []
                for m in models:
                    mname = str(m.get("name") or m.get("model") or "").strip()
                    if mname:
                        requests.post(
                            f"{base_url}/api/generate",
                            json={"model": mname, "keep_alive": 0, "prompt": ""},
                            timeout=3,
                        )
                        freed.append(f"ollama:{mname}")
    except Exception as exc:
        notes.append(f"ollama: {exc}")

    # 3. Освободить кэш нейросетевого TTS (Qwen3-TTS) и GPU ONNX-сессии речи
    try:
        from noah.voice_director import Qwen3TTSStudio
        unloaded_qwen = Qwen3TTSStudio.unload_models()
        for qm in unloaded_qwen:
            freed.append(f"qwen3-tts:{qm}")
    except Exception as exc:
        notes.append(f"qwen3-tts: {exc}")

    try:
        from noah import voice_engine as _ve
        eng = getattr(_ve, "ENGINE", None)
        mouth = getattr(eng, "mouth", None) if eng is not None else None
        if mouth is not None and getattr(mouth, "_tts", None) is not None:
            m_prov = str(getattr(mouth, "_active_provider", "") or "")
            if m_prov in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                if mouth.unload():
                    freed.append("bluetts-gpu")
        ears = getattr(eng, "ears", None) if eng is not None else None
        gigaam = getattr(ears, "_gigaam", None) if ears is not None else None
        if gigaam is not None and getattr(gigaam, "_sess", None) is not None:
            g_prov = str(getattr(gigaam, "_provider", "") or "")
            if g_prov in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                gigaam.unload()
                freed.append("gigaam-gpu")
    except Exception as exc:
        notes.append(f"voice-gpu: {exc}")

    before_after = vram_budget_status()
    msg = (
        f"Освобождена VRAM: выгружено {', '.join(freed)}."
        if freed
        else "Активные локальные LLM не занимали VRAM (либо уже выгружены)."
    )
    if notes:
        msg += " Примечания: " + "; ".join(notes[:3])
    return {"ok": True, "freed": freed, "vram": before_after, "message": msg}


def report_line() -> str:
    """Строка состояния для панели/журнала — ЦП, ОЗУ и (если есть) GPU."""
    s = last()
    if not s:
        base = "Нагрузка: измерения ещё нет"
    else:
        base = (f"Нагрузка: ЦП {s.get('cpu_pct', '?')}% · ОЗУ процесса "
                f"{s.get('mem_gb', '?')} ГБ")
        if "gpu_pct" in s:
            base += (f" · GPU {s.get('gpu_pct', '?')}% "
                     f"({s.get('vram_used_gb', '?')} из {s.get('vram_total_gb', '?')} ГБ "
                     "видеопамяти)")
        else:
            base += " · GPU не найден (NVIDIA) — считаем ЦП и ОЗУ"
        base += f" · всего по ресурсам {s.get('load_pct', '?')}%"
    prof = heavy_profile()
    if prof:
        base += f" · профиль «{prof}» (без лимита нагрузки)"
    try:
        from noah.ipw import get_tracker
        ipw = get_tracker().summary()
        if ipw.get("calls"):
            base += f" · IPW {ipw['avg_tps']} tok/с (индекс {ipw['avg_ipw']})"
    except Exception:
        pass
    return base
