"""История буфера обмена Ной (Фаза 4): «помнит буфер».

Как работает: панель слушает буфер ОС событийно (QClipboard.dataChanged —
это НЕ опрос, событий нет → нагрузки нет). Каждый новый текст уходит в шину
и сохраняется в локальную базу data/cliplog.db (только на вашем ПК).

  • одинаковые подряд записи не дублируются;
  • храним последние 500 записей (старые стираются автоматически);
  • большие тексты (>10 000 знаков) не запоминаем.

Действия для мозга: `clipboard` с под-действием history (показать
недавние) и restore («вставь предыдущее» — вернуть прошлый фрагмент
в буфер, дальше Ctrl+V).
"""
import sqlite3
import threading
import time
from pathlib import Path

MAX_ENTRIES = 500
MAX_TEXT = 10_000


class ClipStore:
    """Локальный журнал копирований (SQLite). Потокобезопасен."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS clips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                text TEXT NOT NULL
            )
        """)
        self._conn.commit()

    def add(self, text: str) -> bool:
        """Добавить копирование. True, если записано (не дубль и не пусто)."""
        text = str(text or "").strip()
        if not text or len(text) > MAX_TEXT:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT text FROM clips ORDER BY id DESC LIMIT 1").fetchone()
            if row and row[0] == text:
                return False  # то же самое подряд — не дублируем
            self._conn.execute(
                "INSERT INTO clips (ts, text) VALUES (?, ?)", (time.time(), text))
            # подрезаем хвост, держим лимит
            self._conn.execute(
                "DELETE FROM clips WHERE id NOT IN "
                "(SELECT id FROM clips ORDER BY id DESC LIMIT ?)", (MAX_ENTRIES,))
            self._conn.commit()
            return True

    def recent(self, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, text FROM clips ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),)).fetchall()
        return [{"id": r[0], "ts": r[1], "text": r[2]} for r in rows]

    def get(self, clip_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, ts, text FROM clips WHERE id = ?", (int(clip_id),)).fetchone()
        if not row:
            return None
        return {"id": row[0], "ts": row[1], "text": row[2]}

    def previous(self, before_text: str = "") -> dict | None:
        """Предыдущий отличающийся фрагмент (для «вставь предыдущее»)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, text FROM clips ORDER BY id DESC LIMIT 30").fetchall()
        for r in rows:
            if before_text and r[2] == before_text:
                continue
            return {"id": r[0], "ts": r[1], "text": r[2]}
        return None

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM clips").fetchone()[0])

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
