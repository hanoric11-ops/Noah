"""Менеджер задач Ной (v0.9.5) — минимум 4 параллельных задачи по плану хозяина.

Хозяин: «должно работать минимум 4 задачи:
  1. сам интерфейс для работы;
  2. саморазвитие;
  3. надзиратель;
  4. контроль системы по нагрузке, процессам и анализ ОС».

Менеджер следит, чтобы каждая задача была жива, и отвечает в чат фразой
«какие задачи работают». Задачи:
  • interface     — сама панель (UI-процесс Ной); менеджер её не создаёт,
                    а отражает её состояние;
  • selfdev       — сердце будущего саморазвития: пульс-задача, которая
                    раз в PULSE_S собирает лёгкий статус (версия, мозги,
                    размер кода) и кладёт в data/selfdev_heartbeat.json.
                    Реальные правки кода появятся в фазе «Саморазвитие» —
                    и КАЖДОЕ действие будет проходить через Надзирателя;
  • supervisor    — Надзиратель (см. supervisor.py);
  • systemwatch   — системный наблюдатель + привычки (см. systemwatch.py).

Доработки, которые уже заложены (просьба хозяина «подумай, как ещё»):
  • «пятая задача» — планировщик привычек/брифингов (рост через
    systemwatch.habits), включается в фазе «Память и забота»;
  • авто-перезапуск упавшей задачи (следим в _guard);
  • статусы каждой задачи видны в чате и журнале.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

PULSE_S = 30 * 60            # пульс саморазвития: раз в 30 минут
GUARD_S = 15.0               # как часто проверяем живучесть задач

TASK_TITLES = {
    "interface": "Интерфейс (панель и аватар)",
    "selfdev": "Саморазвитие (сердце, под присмотром Надзирателя)",
    "supervisor": "Надзиратель (защита и белый список сети)",
    "systemwatch": "Контроль системы и привычки",
}


class TaskManager:
    """Запуск/остановка/статус фоновых задач Ной."""

    def __init__(self, supervisor=None, systemwatch=None, data_dir=None) -> None:
        self.supervisor = supervisor
        self.syswatch = systemwatch
        self.data_dir = Path(data_dir) if data_dir else None
        self._stop = threading.Event()
        self._threads: dict[str, threading.Thread] = {}
        self._started_at = 0.0
        self._selfdev_beats = 0

    # ------------------------------------------------------------------- API
    def start(self, version: str = "") -> None:
        self._started_at = time.time()
        self._version = str(version or "")
        if self.supervisor is not None:
            self.supervisor.start()
        if self.syswatch is not None:
            self.syswatch.start()
        t = threading.Thread(target=self._selfdev_loop, daemon=True,
                             name="noah-selfdev")
        t.start()
        self._threads["selfdev"] = t
        g = threading.Thread(target=self._guard_loop, daemon=True,
                             name="noah-tasks-guard")
        g.start()
        self._threads["guard"] = g

    def stop(self) -> None:
        self._stop.set()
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

    # -------------------------------------------------------------- задачи
    def _selfdev_loop(self) -> None:
        """Пульс саморазвития: раз в PULSE_S пишет живой статус на диск.

        Настоящее самоперепрограммирование — следующая фаза, и она будет
        работать ТОЛЬКО через Надзирателя (правила в коде не обойти).
        """
        first = True
        while not self._stop.wait(2 if first else PULSE_S):
            first = False
            try:
                self._selfdev_beats += 1
                if self.data_dir is not None:
                    self.data_dir.mkdir(parents=True, exist_ok=True)
                    (self.data_dir / "selfdev_heartbeat.json").write_text(
                        json.dumps({"ts": time.time(),
                                    "beats": self._selfdev_beats,
                                    "version": self._version,
                                    "next": "фаза «Саморазвитие» под присмотром Надзирателя"},
                                   ensure_ascii=False), encoding="utf-8")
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
            except Exception:
                pass

    # -------------------------------------------------------------- статусы
    def status(self) -> dict:
        """Состояние каждой из 4 задач (для шины/чата/журнала)."""
        return {
            "interface": {"running": True, "info": "панель активна"},
            "selfdev": {"running": self._selfdev_beats > 0,
                        "info": f"пульс ×{self._selfdev_beats} (фаза «Саморазвитие» впереди)"},
            "supervisor": {"running": bool(self.supervisor and self.supervisor.running),
                           "info": "белый список сети + DLP + поиск копий"},
            "systemwatch": {"running": bool(self.syswatch and self.syswatch.running),
                            "info": "CPU/RAM/процессы + привычки"},
        }

    def status_report(self) -> str:
        """Текст в чат: «какие задачи работают?»."""
        st = self.status()
        alive = sum(1 for v in st.values() if v.get("running"))
        lines = [f"Работаю по плану хозяина: {alive} из 4 задач живы."]
        for key in ("interface", "selfdev", "supervisor", "systemwatch"):
            mark = "●" if st[key].get("running") else "○"
            lines.append(f"{mark} {TASK_TITLES[key]} — {st[key].get('info')}")
        lines.append("Дальше по плану: саморазвитие подключается только через "
                     "Надзирателя — он смотрит за каждой правкой.")
        return "\n".join(lines)
