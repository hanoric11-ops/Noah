"""Координатор фоновых служб Ной (пункт 2: параллельная фоновая работа).

Цель пользователя (29.11.2026, пункт 2): GUI, надзиратель, саморазвитие
и подобные функции работают в фоне и параллельно:
  • активное взаимодействие (голос, обработка запроса) — нагрузка 30–40%;
  • в простое — 0–3%;
  • разрешён ЦП, оперативная память и видеокарта.

Что управляется здесь (всё — даемные потоки, без блокировки GUI):
  • hub (шина) — отдельный поток лаунчера (не здесь, но включается в отчёт);
  • core (ядро) — даемная служба на шине (serve_forever);
  • supervisor (надзиратель) — опрос правил + сетевой гвардии;
  • systemwatch (системный наблюдатель) — CPU/RAM/процессы + привычки;
  • loadguard (контроль нагрузки) — измерение и подсказка;
  • evolution (саморазвитие) — цикл самоанализа (TaskManager, ~30 мин);
  • fileindex (проводник) — индекс файлов в фоне;
  • reminders — проверка порат напоминаний.

Ключевая функция: адаптивные интервалы. Когда пользователь активен
(голос/запрос), опросы — интенсивные; когда в простое — расслабленные,
чтобы в простое не дёргать систему (цель: 0–3%). set_active() вызывается
из ядра при начале/окончании обработки запроса и голосового тракта.

Ничего не бросает: все службы опциональны, отчёт всегда честный.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("noah.bgops")

# Интервалы опросов (секунды). Актив — при взаимодействии; простой —
# минимально, чтобы в простое система не чувствовала Ной (цель 0–3%).
TIGHT = {"supervisor": 10.0, "syswatch": 5.0, "loadguard": 5.0}
RELAXED = {"supervisor": 60.0, "syswatch": 60.0, "loadguard": 30.0}

_lock = threading.Lock()
_active: bool = False
_started: bool = False


class BackgroundServices:
    """Адаптивный контроь фоновых служб."""

    def __init__(self, supervisor=None, syswatch=None) -> None:
        self.supervisor = supervisor
        self.syswatch = syswatch

    # ------------------------------------------------------------- интервалы
    def _apply(self, table: dict) -> None:
        if self.supervisor is not None:
            try:
                self.supervisor.set_interval(table["supervisor"])
            except Exception as e:                                  # noqa: BLE001
                log.debug("supervisor.set_interval: %s", e)
        if self.syswatch is not None:
            try:
                self.syswatch.set_interval(table["syswatch"])
            except Exception as e:                                  # noqa: BLE001
                log.debug("syswatch.set_interval: %s", e)
        try:
            from noah.loadguard import set_interval
            set_interval(table["loadguard"])
        except Exception as e:                                       # noqa: BLE001
            log.debug("loadguard.set_interval: %s", e)

    def set_active(self, active: bool) -> None:
        """Активное взаимодействие (голос/запрос) или простой."""
        global _active
        with _lock:
            if _active == bool(active):
                return
            _active = bool(active)
        self._apply(TIGHT if _active else RELAXED)
        log.debug("фоновые службы: режим %s (интервалы %s)",
                  "актив" if _active else "прост",
                  TIGHT if _active else RELAXED)

    def active(self) -> bool:
        return _active

    # ------------------------------------------------------------- запуск
    def start(self, *, start_loadguard: bool = True) -> None:
        """Запустить координатор (регулятор + loadguard)."""
        global _started
        with _lock:
            if _started:
                return
            _started = True
        self._apply(RELAXED)
        if start_loadguard:
            try:
                from noah.loadguard import start as _lg_start
                _lg_start(interval=RELAXED["loadguard"])
            except Exception as e:                                   # noqa: BLE001
                log.debug("loadguard start: %s", e)
        log.debug("bgops запущен (фоновые службы в адаптивном режиме)")

    def stop(self) -> None:
        """Остановить координатор (только loadguard; остальные жизненный
        цикл ведут ядро/лаунчер)."""
        global _started
        with _lock:
            _started = False
        try:
            from noah.loadguard import stop as _lg_stop
            _lg_stop()
        except Exception:
            pass

    # ------------------------------------------------------------- отчёт
    def report(self) -> dict:
        """Сводка фоновых служб — для панели/журнала (честно, без птички)."""
        from noah.loadguard import report_line as _lg_line
        supervisor_running = bool(self.supervisor and getattr(
            self.supervisor, "_thread", None) and
            self.supervisor._thread.is_alive())
        syswatch_running = bool(self.syswatch and getattr(
            self.syswatch, "_thread", None) and
            self.syswatch._thread.is_alive())
        return {
            "mode": "актив" if _active else "прост",
            "supervisor": {"running": supervisor_running,
                           "interval": getattr(self.supervisor, "interval", None)},
            "syswatch": {"running": syswatch_running,
                         "interval": getattr(self.syswatch, "interval", None)},
            "loadguard": _lg_line(),
            "intervals": dict(TIGHT if _active else RELAXED),
        }

    def report_line(self) -> str:
        r = self.report()
        sv_state = (f"{r['supervisor']['interval']}с"
                    if r["supervisor"]["interval"] is not None else "не запущен")
        sw_state = (f"{r['syswatch']['interval']}с"
                    if r["syswatch"]["interval"] is not None else "не запущен")
        return (f"Фон: режим {r['mode']} · надзиратель "
                f"{'✓' if r['supervisor']['running'] else '—'} ({sv_state}) · "
                f"наблюдатель {'✓' if r['syswatch']['running'] else '—'} "
                f"({sw_state}) · {r['loadguard']}")


_bg: "BackgroundServices | None" = None


def get_bgops(supervisor=None, syswatch=None) -> BackgroundServices:
    """Единый координатор (set, если ещё не создан)."""
    global _bg
    if _bg is None:
        _bg = BackgroundServices(supervisor=supervisor, syswatch=syswatch)
    return _bg
