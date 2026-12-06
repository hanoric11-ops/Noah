"""Системный наблюдатель Ноя — контроль нагрузки, процессов и привычек.

«Контроль системы по нагрузке, процессам и анализ операционной системы,
чтобы сам ИИ понимал, где что работает, где что находится, и изучал
привычки и действия пользователя (в зависимости от того, кто сидит)».

Что делает:
  • каждые INTERVAL_S секунды меряет CPU/RAM/сеть (лёгкий опрос psutil) и
    ведёт краткую историю в data/system.db (старые показания вытесняются);
  • раз в TOP_EVERY_S снимает топ процессов (кто грузит систему);
  • копит ПРИВЫЧКИ по профилям: чат-активность по часам, какие программы
    открывает, напоминания — чтобы отвечать «что ты обо мне знаешь»
    осмысленно и предлагать утренний брифинг в будущем.

Всё локально, ничего не отправляется наружу.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path

INTERVAL_S = 5.0
TOP_EVERY_S = 30.0
MAX_SAMPLES = 2000            # строк истории (при 5с — ~2,8 часа)
MAX_HABITS = 20000            # строк привычек

# зачем нам события (вид события → подпись в отчёте)
_EVENT_LABELS = {
    "chat": "сообщений в чате",
    "open": "запусков программ",
    "remind": "напоминаний",
    "search": "поисков",
    "file": "поисков файлов",
}


class SystemWatcher:
    """Фоновый сбор показателей системы + привычки по профилям."""

    def __init__(self, data_dir: Path, interval: float = INTERVAL_S) -> None:
        self.data_dir = Path(data_dir)
        self.interval = float(interval or INTERVAL_S)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._cpu = 0.0
        self._ram = 0.0
        self._net_sent = 0.0          # КБ/с (усреднение за интервал)
        self._net_recv = 0.0
        self._top: list[dict] = []    # последний топ процессов
        self._last_top = 0.0
        self._last_io = None
        self._samples = 0
        self._init_db()

    # ---------------------------------------------------------------- база
    def set_interval(self, seconds: float) -> None:
        """v0.34.10 (пункт 2): bgops регулирует частоту опроса системы.

        В простое — редкий опрос (цель: нагрузка 0–3%), при активном
        взаимодействии — чаще (30–40% при голосе/запросах).
        Изменение для следующего тика цикла (_run читает self.interval).
        """
        self.interval = max(1.0, float(seconds))

    def _init_db(self) -> None:
        # check_same_thread=False: события пишут из потока диалога, читает
        # любой — все обращения к базе под self._lock
        self.db = sqlite3.connect(str(self.data_dir / "system.db"),
                                  check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS samples ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL,"
            "cpu REAL, ram REAL, net_sent REAL, net_recv REAL)")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS habits ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL,"
            "profile TEXT, kind TEXT, detail TEXT)")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_habits_profile ON habits (profile, kind)")
        self.db.commit()

    # ---------------------------------------------------------------- поток
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="noah-systemwatch")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.sample_once()
            except Exception:
                pass

    # -------------------------------------------------------------- замеры
    def sample_once(self) -> dict:
        """Один замер: CPU/RAM/сеть (+топ процессов по расписанию)."""
        import psutil
        now = time.time()
        self._cpu = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        self._ram = vm.percent
        try:
            io = psutil.net_io_counters()
            with self._lock:
                if self._last_io is not None:
                    dt = max(0.001, now - self._last_io[0])
                    self._net_sent = max(0.0, (io.bytes_sent - self._last_io[1].bytes_sent) / dt / 1024)
                    self._net_recv = max(0.0, (io.bytes_recv - self._last_io[2].bytes_recv) / dt / 1024)
                self._last_io = (now, io, io)
        except Exception:
            pass
        if now - self._last_top > TOP_EVERY_S:
            self._top = self.top_processes()
            self._last_top = now
        with self._lock:
            self.db.execute(
                "INSERT INTO samples (ts, cpu, ram, net_sent, net_recv) VALUES (?,?,?,?,?)",
                (now, self._cpu, self._ram, self._net_sent, self._net_recv))
            self._samples += 1
            if self._samples % 500 == 0:
                self.db.execute(
                    "DELETE FROM samples WHERE id NOT IN ("
                    "SELECT id FROM samples ORDER BY id DESC LIMIT ?)", (MAX_SAMPLES,))
        self.db.commit()
        return {"ts": now, "cpu": self._cpu, "ram": self._ram}

    def top_processes(self, n: int = 8) -> list[dict]:
        """Топ процессов по CPU (учёт cpu_percent) и RAM."""
        import psutil
        procs = []
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                i = p.info
                if i.get("cpu_percent") is None:
                    continue
                procs.append({"pid": i.get("pid"), "name": str(i.get("name") or "?"),
                              "cpu": float(i.get("cpu_percent") or 0),
                              "mem": float(i.get("memory_percent") or 0)})
            except Exception:
                continue
        procs.sort(key=lambda x: (x["cpu"], x["mem"]), reverse=True)
        return procs[:int(n)]

    # ------------------------------------------------------------- привычки
    def note(self, kind: str, detail: str = "", profile: str = "") -> None:
        """Запомнить событие пользователя (чат/запуск программы/поиск…)."""
        try:
            with self._lock:
                self.db.execute(
                    "INSERT INTO habits (ts, profile, kind, detail) VALUES (?,?,?,?)",
                    (time.time(), str(profile or "")[:60], str(kind)[:20],
                     str(detail)[:200]))
                n = self.db.execute("SELECT COUNT(*) FROM habits").fetchone()[0]
                if n > MAX_HABITS:
                    self.db.execute(
                        "DELETE FROM habits WHERE id IN (SELECT id FROM habits "
                        "ORDER BY id LIMIT ?)", (n - MAX_HABITS,))
                self.db.commit()
        except Exception:
            pass

    def habits_report(self, profile: str = "") -> dict:
        """Сводка привычек: часы активности, любимые программы, счётчики."""
        q, args = ("SELECT ts, kind, detail FROM habits WHERE profile=?",
                   (profile,)) if profile else \
                  ("SELECT ts, kind, detail FROM habits", ())
        try:
            with self._lock:
                rows = self.db.execute(q, args).fetchall()
        except Exception:
            rows = []
        hours = Counter(time.localtime(r[0]).tm_hour for r in rows)
        kinds = Counter(r[1] for r in rows)
        opens = Counter(r[2] for r in rows if r[1] == "open" and r[2])
        return {"total": len(rows), "hours": dict(hours), "kinds": dict(kinds),
                "top_opens": opens.most_common(5)}

    # ---------------------------------------------------------------- отчёт
    def snapshot_report(self) -> str:
        """Текст для чата: «что сейчас грузит систему»."""
        with self._lock:
            cpu, ram = self._cpu, self._ram
            sent, recv = self._net_sent, self._net_recv
            top = list(self._top)
        lines = [f"Система сейчас: CPU {cpu:.0f}%, RAM {ram:.0f}%"
                 f", сеть ↓{recv:.0f} КБ/с ↑{sent:.0f} КБ/с."]
        if not top:
            try:
                top = self.top_processes()
            except Exception:
                top = []
        if top:
            fmt = ", ".join(f"{p['name']} ({p['cpu']:.0f}% CPU, {p['mem']:.0f}% RAM)"
                            for p in top[:3])
            lines.append(f"Больше всех грузят: {fmt}.")
            lines.append("Топ процессов обновляю каждые 30 секунд — скажите "
                         "«топ процессов» ещё раз, если стало тормозить.")
        else:
            lines.append("Показания пока копятся — попросите ещё раз через минуту.")
        return "\n".join(lines)

    def habits_text(self, profile: str = "", name: str = "") -> str:
        """Текст для чата: «мои привычки»."""
        h = self.habits_report(profile)
        if not h["total"]:
            return ("Привычки пока не накопились — я только начал наблюдать. "
                    "Общайтесь и открывайте программы как обычно: через "
                    "несколько дней я расскажу, когда вы активнее всего и чем "
                    "пользуетесь чаще.")
        parts = [f"Мои заметки о ваших привычках: я накопил(а) {h['total']} "
                 f"событий активности"
                 + (f" профиля «{name or profile}»" if (profile or name) else "") + "."]
        if h["top_opens"]:
            tops = ", ".join(f"{d} ({n})" for d, n in h["top_opens"])
            parts.append(f"Чаще всего вы открываете: {tops}.")
        if h["hours"]:
            peak = max(h["hours"].items(), key=lambda kv: kv[1])[0]
            parts.append(f"Пик вашей активности — около {peak:02d}:00.")
        labels = [_EVENT_LABELS.get(k, k) for k in h["kinds"]]
        if labels:
            parts.append("Наблюдаю за: " + ", ".join(sorted(labels)) + ".")
        parts.append("Всё это — только на вашем компьютере, наружу не уходит.")
        return "\n".join(parts)

    def close(self) -> None:
        self.stop()
        with self._lock:
            try:
                self.db.close()
            except Exception:
                pass
