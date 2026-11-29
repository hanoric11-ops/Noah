"""Контроль нагрузки Ной (пункт 2: фоновая работа + показатели нагрузки).

Цель пользователя (29.11.2026, пункт 2): GUI, надзиратель, саморазвитие
работают в фоне и параллельно; нагрузка системы:
  • в активном взаимодействии (голос, обработка запроса) — 30–40%;
  • в простое — 0–3%.
Разрешено использовать ЦП, оперативную память и видеокарту.

Этот модуль — лёгкий измеритель нагрузки процесса Ной:
  • псутил, если есть (точное CPU/RAM), иначе запасной путь через
    time.process_time (CPU-время процесса);
  • периодический даемный поток-измеритель (интервал регулируется
    bgops — в простое минимальный, при активности — чаще);
  • нет новых баз, нет сетевания — только journal и in-memory значения.

Важно: модуль НЕ паузы другие службы — он только измеряет и подсказывает
bgops, как регулировать интервалы фоновых опросов.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("noah.loadguard")

_lock = threading.Lock()
_last: dict = {}
_thread: threading.Thread | None = None
_stop_evt = threading.Event()
_interval: float = 30.0

# Порог «в простое»: больше — что-то фоновое дёргает система.
# Цель пользователя: в простое 0–3% нагрузки (на процесс Ной).
IDLE_CPU_PCT_MAX = 5.0


def _psutil():
    try:
        import psutil
        return psutil
    except Exception:
        return None


def sample(interval: float = 1.0) -> dict:
    """Снять одно измерение CPU/RAM процесса. Не бросает."""
    ps = _psutil()
    t0 = time.time()
    if ps is not None:
        try:
            proc = ps.Process()
            proc.cpu_percent(interval=interval)          # первый — baseline
            cpu = proc.cpu_percent(interval=interval)
            mem = proc.memory_info().rss / (1 << 30)
            return {
                "cpu_pct": round(float(cpu), 1),
                "mem_gb": round(float(mem), 2),
                "source": "psutil",
                "ts": round(time.time(), 1),
            }
        except Exception:
            pass
    # запасной путь: CPU-время процесса за интервал (в % от интервала)
    c0 = time.process_time()
    time.sleep(interval)
    c1 = time.process_time()
    return {
        "cpu_pct": round(100.0 * (c1 - c0) / max(interval, 0.05), 1),
        "mem_gb": 0.0,
        "source": "process_time",
        "ts": round(time.time(), 1),
    }


def last() -> dict:
    with _lock:
        return dict(_last)


def set_interval(seconds: float) -> None:
    """bgops регулирует частоту измерения (проста — редко, актив — чаще)."""
    global _interval
    _interval = max(5.0, float(seconds))


def _run() -> None:
    while not _stop_evt.is_set():
        try:
            s = sample(interval=max(0.5, _interval / 2))
            with _lock:
                _last.update(s)
            # в простое — только journal, если что-то выше порога
            if s.get("cpu_pct", 0) > IDLE_CPU_PCT_MAX:
                log.warning("нагрузка в простое выше цели: CPU %.1f%% "
                            "(цель 0–3%%, порог %.0f%%)",
                            s.get("cpu_pct", 0), IDLE_CPU_PCT_MAX)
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


def report_line() -> str:
    """Строка состояния для панели/журнала."""
    s = last()
    if not s:
        return "Нагрузка: измерения ещё нет"
    return (f"Нагрузка: ЦП {s.get('cpu_pct', '?')}% · ОЗУ процесса "
            f"{s.get('mem_gb', '?')} ГБ · источник {s.get('source', '?')}")
