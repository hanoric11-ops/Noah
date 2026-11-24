"""Память Ной (Фаза 1): история диалогов в SQLite.

Фаза 5 «Профили»: у каждого профиля — своя история. Колонка profile
добавляется к существующей базе автоматически (миграция), старые записи
становятся профилем «default".
"""
import sqlite3
import threading
import time
import uuid
from pathlib import Path


class Memory:
    def __init__(self, db_path: str | Path, profile: str = "default"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.profile = str(profile or "default")
        # v0.20.0 «Дыхание»: закреплённая сессия обрабатываемого запроса.
        # Пока мозг думает (десятки секунд), хозяин может открыть другой
        # диалог или начать новый — раньше ответ записывался в ЧУЖОЙ диалог
        # (реплики «терялись между диалогами»). Пин делает каждый запрос
        # атомарным: вопрос и все ответы шага попадают в ОДИН диалог.
        self._pinned: str | None = None
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session TEXT NOT NULL,
                ts REAL NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                brain TEXT,
                profile TEXT NOT NULL DEFAULT 'default'
            )
        """)
        self._conn.commit()
        # миграция старых баз: добавляем колонку профиля, если её нет
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(messages)").fetchall()]
        if "profile" not in cols:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN profile TEXT NOT NULL DEFAULT 'default'")
            self._conn.commit()
        self.session = self.new_session()

    def new_session(self) -> str:
        self.session = uuid.uuid4().hex[:12]
        return self.session

    def pin(self, session: str | None = None) -> str:
        """v0.20.0: закрепить сессию на время обработки одного запроса.

        Без аргумента — закрепляется текущая. Возвращает закреплённый id.
        Все add() без явного session пишут в закреплённую, даже если
        self.session сменился посреди обработки (открыли другой диалог).
        """
        self._pinned = str(session or self.session)
        return self._pinned

    def unpin(self) -> None:
        self._pinned = None

    @property
    def pinned(self) -> str | None:
        return self._pinned

    def add(self, role: str, content: str, brain: str | None = None, session: str | None = None) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (session, ts, role, content, brain, profile) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session or self._pinned or self.session,
                 time.time(), role, content, brain, self.profile),
            )
            self._conn.commit()

    def context(self, limit: int = 14, session: str | None = None) -> list[dict]:
        """Последние сообщения текущего диалога активного профиля."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, content FROM messages "
                "WHERE session = ? AND profile = ? AND role IN ('user','assistant') "
                "ORDER BY id DESC LIMIT ?",
                (session or self.session, self.profile, int(limit)),
            ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def list_sessions(self, limit: int = 40) -> list[dict]:
        """Список диалогов активного профиля (первое сообщение — заголовок)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT session, MIN(ts) AS started, COUNT(*) AS n "
                "FROM messages WHERE profile = ? GROUP BY session ORDER BY started DESC LIMIT ?",
                (self.profile, int(limit)),
            ).fetchall()
            out = []
            for sid, started, n in rows:
                r = self._conn.execute(
                    "SELECT content FROM messages WHERE session = ? AND role = 'user' "
                    "ORDER BY id ASC LIMIT 1",
                    (sid,),
                ).fetchone()
                out.append({
                    "session": sid,
                    "started": started,
                    "messages": n,
                    "title": (r[0][:70] if r else "Диалог"),
                })
        return out

    def get_history(self, session: str, limit: int = 200) -> list[dict]:
        """Полная история диалога (для отображения при открытии).

        v0.8.0 «конфиденциальность»: чужой диалог другого профиля НЕ
        открывается — проверяем, что сессия принадлежит активному профилю.
        """
        with self._lock:
            own = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE session = ? AND profile = ?",
                (str(session), self.profile),
            ).fetchone()[0]
            if not own:
                return []
            rows = self._conn.execute(
                "SELECT ts, role, content, brain FROM messages "
                "WHERE session = ? AND profile = ? AND role IN ('user','assistant') "
                "ORDER BY id DESC LIMIT ?",
                (str(session), self.profile, int(limit)),
            ).fetchall()
        return [
            {"ts": r[0], "role": r[1], "content": r[2], "brain": r[3]}
            for r in reversed(rows)
        ]

    def clear_all(self) -> int:
        """Чистит память АКТИВНОГО профиля (диалоги других людей не трогаем)."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM messages WHERE profile = ?", (self.profile,))
            self._conn.commit()
        return cur.rowcount or 0

    def delete_session(self, session: str) -> int:
        """v0.19.0: удалить ОДИН диалог целиком (кнопка в списке диалогов)."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM messages WHERE session = ? AND profile = ?",
                                     (str(session), self.profile))
            self._conn.commit()
        return cur.rowcount or 0

    def stats(self) -> dict:
        with self._lock:
            total = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE profile = ?", (self.profile,)).fetchone()[0]
            sessions = self._conn.execute(
                "SELECT COUNT(DISTINCT session) FROM messages WHERE profile = ?",
                (self.profile,)).fetchone()[0]
        return {"messages": total, "sessions": sessions}

    def rename_profile(self, old: str, new: str) -> int:
        """v0.9.0: переименование профиля — диалоги следуют за человеком."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE messages SET profile = ? WHERE profile = ?", (new, old))
            self._conn.commit()
        return cur.rowcount or 0

    def delete_profile(self, name: str) -> int:
        """v0.9.0: диалоги удалённого профиля стираются полностью."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM messages WHERE profile = ?", (name,))
            self._conn.commit()
        return cur.rowcount or 0

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
