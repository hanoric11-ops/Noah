"""Менеджер задач Ной — параллельная работа фоновых подсистем.

Основные задачи:
  1. интерфейс (панель и аватар);
  2. саморазвитие (анализ и предложения);
  3. надзиратель (контроль безопасности и сети);
  4. системный наблюдатель (нагрузка, процессы и привычки).

Менеджер следит, чтобы каждая задача была жива, и отвечает в чат фразой
«какие задачи работают». Задачи:
  • interface     — панель (UI-процесс Ной); менеджер отражает её состояние;
  • selfdev       — цикл самоанализа, память и модули по запросу;
                    собирает факты и готовит предложения в рамках
                    правил Надзирателя без автоматического изменения кода;
  • supervisor    — Надзиратель (см. supervisor.py);
  • systemwatch   — системный наблюдатель + привычки (см. systemwatch.py).

Также поддерживаются планировщик привычек/брифингов и автоматический
перезапуск фоновых задач в рамках _guard.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

PULSE_S = 30 * 60            # совместимость: базовый период пульса
PULSE_CHECK_S = 5 * 60       # как часто проверяем окно простоя для приоритетного фона selfdev
GUARD_S = 15.0               # как часто проверяем живучесть задач

TASK_TITLES = {
    "interface": "Интерфейс (панель и аватар)",
    "selfdev": "Саморазвитие (Разум Ной, под присмотром Надзирателя)",
    "supervisor": "Надзиратель (защита и белый список сети)",
    "systemwatch": "Контроль системы и привычки",
}


class TaskManager:
    """Запуск/остановка/статус фоновых задач Ной."""

    def __init__(self, supervisor=None, systemwatch=None, data_dir=None,
                 mind=None, gateway_daemon=None, *, mind_autocreate: bool = True) -> None:
        self.supervisor = supervisor
        self.syswatch = systemwatch
        self.data_dir = Path(data_dir) if data_dir else None
        self.mind = mind                    # v0.29.0: Разум Ной (или None)
        self._mind_autocreate = bool(mind_autocreate)
        self.gateway_daemon = gateway_daemon
        self._stop = threading.Event()
        self._threads: dict[str, threading.Thread] = {}
        self._started_at = 0.0
        self._selfdev_beats = 0
        self._last_ok_ts = 0.0
        self._last_error = ""
        self._guard_ticks = 0

    # ------------------------------------------------------------------- API
    def start(self, version: str = "") -> None:
        self._started_at = time.time()
        self._version = str(version or "")
        if self.supervisor is not None:
            self.supervisor.start()
        if self.syswatch is not None:
            self.syswatch.start()
        # v0.29.0: если Разум не передали снаружи — создаём сами (пульс
        # памяти и саморазвития должен жить на любом способе запуска).
        # Секция "mind" с enabled=false полностью выключает Разум.
        if self.mind is None and self._mind_autocreate:
            try:
                from noah.config import load as _load_cfg
                _mind_cfg = (_load_cfg().get("mind") or {})
                if bool(_mind_cfg.get("enabled", True)):
                    from noah.mind import Mind
                    self.mind = Mind(data_dir=self.data_dir,
                                     version=self._version, cfg=_load_cfg())
            except Exception:
                self.mind = None
        t = threading.Thread(target=self._selfdev_loop, daemon=True,
                             name="noah-selfdev")
        t.start()
        self._threads["selfdev"] = t
        g = threading.Thread(target=self._guard_loop, daemon=True,
                             name="noah-tasks-guard")
        g.start()
        self._threads["guard"] = g
        if self.gateway_daemon is not None:
            try:
                self.gateway_daemon.start()
            except Exception:
                pass

    def stop(self) -> None:
        self._stop.set()
        if self.gateway_daemon is not None:
            try:
                self.gateway_daemon.stop()
            except Exception:
                pass
        if self.supervisor is not None:
            try:
                self.supervisor.close()
            except Exception:
                pass
        if self.syswatch is not None:
            try:
                self.syswatch.close()
            except Exception:
                pass
        if self.mind is not None:
            try:
                self.mind.close()
            except Exception:
                pass

    # -------------------------------------------------------------- задачи
    def _selfdev_loop(self) -> None:
        """Пульс саморазвития: проверяет окно простоя каждые PULSE_CHECK_S.

        Приоритет — фоновый анализ (пока ПК работает, без ожидания ночи);
        ночной режим — вторичный. Код Разум не правит, только предложения.
        """
        first = True
        first_wait = 0.2 if os.environ.get("PYTEST_CURRENT_TEST") else 30.0
        while not self._stop.wait(first_wait if first else PULSE_CHECK_S):
            first = False
            try:
                self._selfdev_beats += 1
                if self.data_dir is not None:
                    self.data_dir.mkdir(parents=True, exist_ok=True)
                    (self.data_dir / "selfdev_heartbeat.json").write_text(
                        json.dumps({"ts": time.time(),
                                    "beats": self._selfdev_beats,
                                    "version": self._version,
                                    "mind": "Разум Ной"},
                                   ensure_ascii=False), encoding="utf-8")
                    try:
                        from noah.build_log import BuildLog
                        bl = BuildLog(self.data_dir)
                        snap = bl.snapshot()
                        self._selfdev_log_state = (len(snap["done"]),
                                                   len(snap["in_flight"]),
                                                   len(snap["next"]))
                    except Exception:
                        pass
            except Exception:
                pass
            if self.mind is not None:
                try:
                    self.mind.pulse()        # фоновый (primary) + ночной (secondary)
                except Exception:
                    pass
            try:
                from noah.actions.game_saves import auto_backup_tracked_games
                auto_backup_tracked_games(only_if_changed=True)
            except Exception:
                pass

    def _guard_loop(self) -> None:
        """Авто-перезапуск задач, если поток умер (Надзиратель/наблюдатель)."""
        while not self._stop.wait(GUARD_S):
            try:
                if self.supervisor is not None and not self.supervisor.running:
                    self.supervisor.start()
                if self.syswatch is not None and not self.syswatch.running:
                    self.syswatch.start()
                if (self.gateway_daemon is not None and not self.gateway_daemon.running
                        and not getattr(self.gateway_daemon, "stop_requested", False)):
                    self.gateway_daemon.start()
            except Exception:
                pass
            # Unified kernel-manager health tick (safe/idempotent; backoff-limited).
            try:
                from noah.core_kernel_runtime import get_current_kernel_manager
                km = get_current_kernel_manager()
                if km is not None:
                    km.health_tick(("supervisor", "selfdev", "usage"))
            except Exception as e:
                self._last_error = f"health_tick:{type(e).__name__}"[:200]
            self._guard_ticks = int(getattr(self, "_guard_ticks", 0) or 0) + 1
            self._last_ok_ts = time.time()

    # -------------------------------------------------------------- статусы
    def status(self) -> dict:
        """Состояние каждой из 4 задач (для шины/чата/журнала)."""
        if self.mind is not None:
            try:
                selfdev_info = self.mind.status_summary()
            except Exception:
                selfdev_info = "Разум Ной активен"
            evolution_core = getattr(self.mind, "_evolution_core", None)
            if evolution_core is None:
                selfdev_running = True
            else:
                selfdev_running = bool(getattr(evolution_core, "running", False))
                evolution = getattr(self.mind, "evolution", None)
                try:
                    evolution_enabled = bool(evolution.evolve_enabled())
                except Exception:
                    evolution_enabled = True
                if selfdev_running:
                    selfdev_info += "; отдельное ядро процесса активно"
                elif evolution_enabled:
                    selfdev_info += "; отдельное ядро саморазвития недоступно"
                else:
                    selfdev_info += "; саморазвитие выключено, процесс остановлен"
        else:
            selfdev_info = f"пульс ×{self._selfdev_beats} (Разум не инициализирован)"
            selfdev_running = self._selfdev_beats > 0
        started = float(getattr(self, "_started_at", 0.0) or 0.0)
        uptime_s = max(0.0, time.time() - started) if started > 0 else 0.0
        tasks = {
            "interface": {"running": True, "info": "панель активна"},
            "selfdev": {"running": selfdev_running, "info": selfdev_info},
            "supervisor": {"running": bool(self.supervisor and self.supervisor.running),
                           "info": "белый список сети + DLP + поиск копий"},
            "systemwatch": {"running": bool(self.syswatch and self.syswatch.running),
                            "info": "CPU/RAM/процессы + привычки"},
        }
        alive = sum(1 for v in tasks.values() if v.get("running"))
        return {
            **tasks,
            "name": "tasks",
            "kind": "component",
            "running": bool(started > 0 and not self._stop.is_set()),
            "ready": alive > 0,
            "uptime_s": round(uptime_s, 3),
            "tasks_alive": alive,
            "tasks_total": len(tasks),
            "guard_ticks": int(getattr(self, "_guard_ticks", 0) or 0),
            "last_ok_ts": float(getattr(self, "_last_ok_ts", 0.0) or 0.0),
            "last_error": str(getattr(self, "_last_error", "") or "")[:200],
        }

    def status_report(self) -> str:
        """Текст в чат: «какие задачи работают?»."""
        st = self.status()
        task_keys = ("interface", "selfdev", "supervisor", "systemwatch")
        alive = sum(1 for key in task_keys if isinstance(st.get(key), dict) and st[key].get("running"))
        lines = [f"Работаю по плану пользователя: {alive} из 4 задач живы."]
        for key in task_keys:
            item = st.get(key) if isinstance(st.get(key), dict) else {}
            mark = "●" if item.get("running") else "○"
            lines.append(f"{mark} {TASK_TITLES[key]} — {item.get('info')}")
        if self.mind is not None:
            lines.append("Разум Ной (v0.29.1): память «запомни …», самоанализ "
                         "«проверь себя», модули «запусти модуль …». Правки "
                         "кода — только через Надзирателя и ваше решение.")
        else:
            lines.append("Дальше по плану: саморазвитие подключается только "
                         "через Надзирателя — он смотрит за каждой правкой.")
        return "\n".join(lines)
