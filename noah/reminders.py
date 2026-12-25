"""Напоминания Ной: хранение в SQLite + распознавание времени.

Форматы времени, которые понимает parse_due:
  • "90" или "+90"          — через 90 секунд;
  • "+15m" / "+2h" / "+1d"  — минуты / часы / дни (также русские: +5мин, +3ч, +2дн);
  • "18:30"                 — сегодня (или завтра, если время уже прошло);
  • "2026-10-27T18:30"      — ISO-дата и время (рекомендуемый формат для мозга);
  • "2026-10-27 18:30:00"   — ISO с секундами;
  • "27.10.2026 18:30"      — привычный русский формат;
  • "27.10"                 — дата без года (текущий или следующий год);
  • "завтра" / "послезавтра" — утро следующего (через один) дня.

parse_reminder_input() умеет разобрать напоминание ОДНОЙ строкой:
«напомни через 5 мин выпить таблетки» → («выпить таблетки», «+300s»).
"""
import math
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path


def valid_reminder_timestamp(value: object) -> float | None:
    """A stored timestamp must be finite and displayable in local time."""
    if isinstance(value, bool):
        return None
    try:
        stamp = float(value)
        if math.isfinite(stamp):
            datetime.fromtimestamp(stamp)
            return stamp
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return None


def _local_timestamp(value: datetime) -> float | None:
    try:
        stamp = value.timestamp()
        if value.tzinfo is None and datetime.fromtimestamp(stamp) != value:
            return None  # nonexistent local civil time, e.g. spring DST gap
        return valid_reminder_timestamp(stamp)
    except (ValueError, OverflowError, OSError):
        return None


def parse_due(due: str, *, now_ts: float | None = None) -> float | None:
    """Распознаёт время напоминания → timestamp (epoch) или None."""
    s = str(due or "").strip()
    if not s:
        return None
    now = datetime.fromtimestamp(now_ts) if now_ts is not None else datetime.now()
    anchor = now_ts if now_ts is not None else now.timestamp()

    # относительное: "+90", "45", "+15m", "+2h", "+1d", "+5мин", "через 5 мин"
    m = re.fullmatch(r"(?:через\s+)?\+?(\d{1,6})\s*([a-zа-яё]*)", s, re.IGNORECASE)
    if m:
        num = int(m.group(1))
        unit = m.group(2).lower().rstrip(".")
        if unit in ("", "s", "sec", "с", "сек", "секунд", "секунды", "секунда"):
            return valid_reminder_timestamp(anchor + num)
        if unit in ("m", "min", "м", "мин", "минут", "минуты", "минута"):
            return valid_reminder_timestamp(anchor + num * 60)
        if unit in ("h", "hr", "ч", "час", "часа", "часов"):
            return valid_reminder_timestamp(anchor + num * 3600)
        if unit in ("d", "д", "дн", "день", "дня", "дней"):
            return valid_reminder_timestamp(anchor + num * 86400)

    # «завтра» / «послезавтра» / «сегодня» (утро, если время не указано)
    m = re.fullmatch(r"(завтра|послезавтра|сегодня)(?:\s+(?:в\s+)?(\d{1,2})[:.](\d{2}))?", s, re.IGNORECASE)
    if m:
        day = m.group(1).lower()
        base = now + timedelta(days={"сегодня": 0, "завтра": 1, "послезавтра": 2}[day])
        if m.group(2) is not None:
            hh, mm = int(m.group(2)), int(m.group(3))
            if 0 <= hh < 24 and 0 <= mm < 60:
                cand = base.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if cand <= now:
                    cand += timedelta(days=1)
                return _local_timestamp(cand)
            return None
        cand = base.replace(hour=9, minute=0, second=0, microsecond=0)
        if cand <= now:
            cand += timedelta(days=1)
        return _local_timestamp(cand)

    # время без даты: "18:30", "9:05"
    m = re.fullmatch(r"(\d{1,2})[:.](\d{2})", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh < 24 and 0 <= mm < 60:
            cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand <= now:
                cand += timedelta(days=1)
            return _local_timestamp(cand)
        if ":" in s:
            return None
        # DD.MM can look like an invalid clock but still be a valid date.

    # ISO-форматы
    try:
        dt = datetime.fromisoformat(s)
        return _local_timestamp(dt)
    except ValueError:
        pass

    # русские форматы
    for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y",
                "%d.%m %H:%M", "%d.%m"):
        try:
            if fmt in ("%d.%m %H:%M", "%d.%m"):
                dt = None
                for yr in range(now.year, now.year + 5):
                    try:
                        cand = datetime.strptime(f"{yr}.{s}", f"%Y.{fmt}")
                        if fmt == "%d.%m":
                            cand = cand.replace(hour=9, minute=0)
                        if cand >= now:
                            dt = cand
                            break
                    except ValueError:
                        continue
                if dt is None:
                    continue
            else:
                dt = datetime.strptime(s, fmt)
                if fmt == "%d.%m.%Y":
                    dt = dt.replace(hour=9, minute=0)  # дата без времени → утро
                    if dt < now:
                        return None
            return _local_timestamp(dt)
        except ValueError:
            continue
    return None


def fmt_local(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


# ---------------------------------------------------------------- одна строка

# «напомни…», «напомнить…», «поставь напоминание…», «напоминание: …»
_REMIND_PREFIX_RE = re.compile(
    r"^\s*(?:ну\s+)?(?:пожалуйста\s+)?(?:постав(?:ь|ьте)\s+(?:напоминание|напоминалку)\s*[:,-]?\s*"
    r"|напоминание\s*[:,-]?\s*|напомни(?:ть|те)?\s*(?:мне\s*)?(?:пожалуйста\s*)?(?:о\s+|про\s+|что(?:бы|б)\s+)?)",
    re.IGNORECASE)

# «через 5 минут», «через полчаса», «через 1.5 часа», «через 3 дня»
# v0.9.2: ПОЛНЫЕ слова ПЕРВЫЕ в чередовании — раньше «через 5 секунд»
# съедало только «5 сек», и в тексте оставалось висеть «унд» (баг хозяина).
_REL_RE = re.compile(
    r"(?:через\s+\+?|\+)?"
    r"(?:(\d+(?:[.,]\d+)?)\s*"
    r"(секунд\w*|секунды|секунда|минут\w*|минута|часа|часов?|дней|дня|дн\w*"
    r"|сек|мин|час)"
    r"|(?:через\s+|\+)(\d+(?:[.,]\d+)?)\s*(с|м|ч|д))"
    r"|через\s+(полминуты|полчаса|полдня|полтора\s+часа|пару\s+минут|пару\s+часов)",
    re.IGNORECASE)

# «в 18:30», «в 9 утра», «к 18:30»
_ABS_TIME_RE = re.compile(
    r"(?:в|к|во)\s+(\d{1,2})[:.](\d{2})"
    r"|(?:в|во)\s+(\d{1,2})\s*(?:час(?:ов|а)?|утра|дня|вечера|ночи)",
    re.IGNORECASE)

# «завтра», «послезавтра», «сегодня» (+ необязательное время)
_DAY_RE = re.compile(r"(завтра|послезавтра|сегодня)", re.IGNORECASE)

# «27.10.2026», «27.10», «27\.10\.2026 18:30»
_DATE_RE = re.compile(r"\b(\d{1,2}\.\d{1,2}(?:\.\d{4})?)\b(?:\s+(?:в\s+)?(\d{1,2})[:.](\d{2}))?")

_REL_UNITS = {
    "с": 1, "сек": 1, "секунд": 1,
    "м": 60, "мин": 60, "минут": 60,
    "ч": 3600, "час": 3600, "часов": 3600,
    "д": 86400, "дн": 86400, "дней": 86400,
}


def _rel_seconds(num: str, unit: str) -> int | None:
    u = unit.lower().rstrip(".")
    for key, mult in _REL_UNITS.items():
        if u == key or (len(u) > 2 and u.startswith(key)):
            try:
                val = float(str(num).replace(",", "."))
            except ValueError:
                return None
            return int(val * mult)
    return None


def _word_seconds(word: str) -> int | None:
    w = word.lower()
    return {"полминуты": 30, "полчаса": 1800, "полдня": 43200,
            "полтора часа": 5400, "пару минут": 120, "пару часов": 7200}.get(w)


def parse_reminder_input(text: str) -> tuple[str, str | None]:
    """Разбирает напоминание одной строкой.

    «напомни через 5 мин выпить таблетки» → («выпить таблетки", "+300s")
    «маме позвонить в 18:30»             → («маме позвонить", "18:30")
    «завтра полить цветы»                → («полить цветы", "завтра")
    Возвращает (чистый текст, выражение времени для parse_due) — если время
    найти не удалось, выражение None, а текст возвращается как был.
    """
    t = str(text or "").strip()
    if not t:
        return "", None
    # A portable time suffix works with any language in the task itself.
    # Once the separator is used, never reinterpret an invalid time as prose.
    task, separator, clock = t.rpartition(" · ")
    if separator:
        clock = clock.strip()
        try:
            if task.strip() and parse_due(clock) is not None:
                return task.strip(), clock
        except (OverflowError, ValueError, OSError):
            pass
        return t, None
    body = _REMIND_PREFIX_RE.sub("", t, count=1).strip() or t
    due: str | None = None
    day_m = _DAY_RE.search(body)

    m = _REL_RE.search(body)
    if m:
        if m.group(1) is not None:
            secs = _rel_seconds(m.group(1), m.group(2))
        elif m.group(3) is not None:
            secs = _rel_seconds(m.group(3), m.group(4))
        else:
            secs = _word_seconds(m.group(5))
        if secs and secs > 0:
            due = f"+{secs}s"
    if due is None:
        m = _ABS_TIME_RE.search(body)
        time_part = None
        if m:
            if m.group(1) is not None:
                time_part = f"{int(m.group(1)):02d}:{m.group(2)}"
            else:
                hh = int(m.group(3))
                word = body[m.start(3):m.end(3) + 12].lower()
                if "ночи" in word and hh == 12:
                    hh = 0
                elif "вечера" in word or "дня" in word:
                    if hh < 12:
                        hh += 12
                if 0 <= hh < 24:
                    time_part = f"{hh:02d}:00"
        # «послезавтра в 14:00» — день и время вместе; «завтра» — просто день
        if day_m:
            due = day_m.group(1).lower() + (f" {time_part}" if time_part else "")
        elif time_part:
            due = time_part
    if due is None:
        m = _DATE_RE.search(body)
        if m and "." in m.group(1):
            due = m.group(1) + (f" {int(m.group(2)):02d}:{m.group(3)}" if m.group(2) else "")
    if due is None and day_m:
        due = day_m.group(1).lower()
    if due is None:
        return body, None

    # вырезаем найденное время из текста напоминания
    cut = body
    for rx in (_REL_RE, _ABS_TIME_RE, _DATE_RE, _DAY_RE):
        cut = rx.sub(" ", cut, count=1)
    cut = re.sub(r"\s{2,}", " ", cut).strip(" ,.;:—-\n")
    cut = re.sub(r"^\s*(?:в|к|во|через)\s*$", "", cut, flags=re.IGNORECASE).strip()
    if not cut or len(cut) < 2:
        cut = body.strip()
    return cut, due


class ReminderStore:
    """Таблица напоминаний (SQLite). Потокобезопасна.

    Напоминания и архив уведомлений принадлежат активному профилю.
    """

    def __init__(self, db_path: str | Path, profile: str = "default"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.profile = str(profile or "default")
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                due_ts REAL NOT NULL,
                created_ts REAL NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                profile TEXT NOT NULL DEFAULT 'default'
            )
        """)
        self._conn.commit()
        # миграция старых баз: добавляем колонку профиля, если её нет
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(reminders)").fetchall()]
        if "profile" not in cols:
            self._conn.execute(
                "ALTER TABLE reminders ADD COLUMN profile TEXT NOT NULL DEFAULT 'default'")
            self._conn.commit()
        # Архив сработавших уведомлений.
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                title TEXT NOT NULL,
                text TEXT NOT NULL,
                profile TEXT
            )
        """)
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(notifications)")]
        if "pending_reminder_id" not in cols:
            self._conn.execute("ALTER TABLE notifications ADD COLUMN pending_reminder_id INTEGER")
        self._conn.execute("CREATE INDEX IF NOT EXISTS notifications_pending "
                           "ON notifications (profile, id) WHERE pending_reminder_id IS NOT NULL")
        self._conn.commit()

    def add(self, text: str, due_ts: float) -> int:
        stamp = valid_reminder_timestamp(due_ts)
        if stamp is None:
            raise ValueError("Некорректное время напоминания.")
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reminders (text, due_ts, created_ts, done, profile) "
                "VALUES (?, ?, ?, 0, ?)",
                (str(text), stamp, datetime.now().timestamp(), self.profile),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def pending(self, limit: int = 30) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, text, due_ts FROM reminders WHERE done = 0 AND profile = ? "
                "ORDER BY due_ts ASC LIMIT ?",
                (self.profile, int(limit)),
            ).fetchall()
        return [{"id": r[0], "text": r[1], "due_ts": r[2]} for r in rows]

    def due(self) -> list[dict]:
        """Просроченные напоминания активного профиля."""
        now = datetime.now().timestamp()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, text, due_ts, profile FROM reminders "
                "WHERE done = 0 AND profile = ? AND due_ts <= ? ORDER BY due_ts ASC LIMIT 20",
                (self.profile, now),
            ).fetchall()
        return [{"id": r[0], "text": r[1], "due_ts": r[2], "profile": r[3]}
                for r in rows]

    def complete_due(self, reminder_id: int, profile: str) -> bool:
        """Archive and complete a due reminder in the same transaction."""
        with self._lock, self._conn:
            if profile != self.profile:
                return False
            now = datetime.now().timestamp()
            args = (int(reminder_id), profile, now)
            cur = self._conn.execute(
                "UPDATE reminders SET done = 1 WHERE id = ? AND profile = ? AND due_ts <= ? AND done = 0",
                args,
            )
            if not cur.rowcount:
                return False
            self._conn.execute(
                "INSERT INTO notifications (ts, title, text, profile, pending_reminder_id) "
                "SELECT ?, ?, text, profile, id FROM reminders WHERE id = ? AND profile = ?",
                (now, "Напоминание", int(reminder_id), profile),
            )
            return True

    def pending_notifications(self, limit: int = 20) -> list[dict]:
        """Read this profile's durable reminder outbox in arrival order."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, text, profile, pending_reminder_id FROM notifications "
                "WHERE profile = ? AND pending_reminder_id IS NOT NULL ORDER BY id LIMIT ?",
                (self.profile, int(limit)),
            ).fetchall()
        return [dict(zip(("archive_id", "title", "text", "profile", "id"), row)) for row in rows]

    def mark_notification_sent(self, archive_id: int, profile: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE notifications SET pending_reminder_id = NULL WHERE id = ? AND profile = ?",
                (archive_id, profile),
            )

    def update_pending(self, reminder_id: int, text: str, due_ts: float, *, profile: str,
                       expected_text: str, expected_due_ts: float) -> bool:
        """Update one unchanged pending reminder, without altering its identity."""
        with self._lock, self._conn:
            now = datetime.now().timestamp()
            if profile != self.profile or valid_reminder_timestamp(due_ts) is None or due_ts <= now:
                return False
            cur = self._conn.execute(
                "UPDATE reminders SET text = ?, due_ts = ? "
                "WHERE id = ? AND profile = ? AND done = 0 AND text = ? AND due_ts = ? AND due_ts > ?",
                (text, due_ts, int(reminder_id), profile, expected_text, expected_due_ts, now),
            )
            return bool(cur.rowcount)

    def mark_done(self, reminder_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE reminders SET done = 1 WHERE id = ? AND profile = ?",
                               (int(reminder_id), self.profile))

    def delete(self, reminder_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM reminders WHERE id = ? AND profile = ?", (int(reminder_id), self.profile))
            self._conn.commit()
            return (cur.rowcount or 0) > 0

    def get(self, reminder_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, text, due_ts, done FROM reminders WHERE id = ? AND profile = ?",
                (int(reminder_id), self.profile)
            ).fetchone()
        if not row:
            return None
        return {"id": row[0], "text": row[1], "due_ts": row[2], "done": row[3]}

    # ------------------------------------------------ архив уведомлений
    def notify(self, title: str, text: str, profile: str = "") -> int:
        """Save a notification for the given or active profile."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO notifications (ts, title, text, profile) VALUES (?, ?, ?, ?)",
                (datetime.now().timestamp(), str(title), str(text), str(profile or self.profile)),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def notifications(self, limit: int = 60) -> list[dict]:
        """Archive for the active profile; unassigned legacy rows stay hidden."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, title, text, profile FROM notifications "
                "WHERE profile = ? ORDER BY id DESC LIMIT ?",
                (self.profile, int(limit)),
            ).fetchall()
        return [{"id": r[0], "ts": r[1], "title": r[2], "text": r[3], "profile": r[4]}
                for r in rows]

    def clear_notifications(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM notifications WHERE profile = ?", (self.profile,))
            self._conn.commit()
        return cur.rowcount or 0

    # --------------------------------------------- переезд/удаление профиля
    def rename_profile(self, old: str, new: str) -> None:
        """v0.9.0: при переименовании профиля его напоминания переезжают."""
        with self._lock, self._conn:
            self._conn.execute("UPDATE reminders SET profile = ? WHERE profile = ?", (new, old))
            self._conn.execute("UPDATE notifications SET profile = ? WHERE profile = ?", (new, old))

    def delete_profile(self, name: str) -> int:
        """Remove pending reminders and notification history together."""
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM reminders WHERE profile = ?", (name,))
            self._conn.execute("DELETE FROM notifications WHERE profile = ?", (name,))
            return cur.rowcount or 0

    def close(self) -> None:
        try:
            with self._lock:
                self._conn.close()
        except Exception:
            pass
