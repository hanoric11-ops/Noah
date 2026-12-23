"""Память Ной (Фаза 1): история диалогов в SQLite.

Фаза 5 «Профили»: у каждого профиля — своя история. Колонка profile
добавляется к существующей базе автоматически (миграция), старые записи
становятся профилем «default".
"""
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path


_DWI_TOKEN_RE = re.compile(r"[a-zа-яё0-9]{2,}", re.IGNORECASE)
_DWI_STOP = frozenset({
    "как", "что", "это", "для", "или", "при", "про", "без", "над", "под",
    "так", "вот", "уже", "еще", "ещё", "там", "тут", "где", "кто", "чем",
    "все", "всё", "она", "они", "оно", "его", "её", "мой", "твой", "наш",
    "ваш", "быть", "был", "была", "были", "есть", "нет", "да", "не", "на",
    "по", "из", "от", "до", "за", "со", "во", "об", "но", "же", "ли", "бы",
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "you",
})


def _dialogue_tokens_py(text: str) -> list[str]:
    """Извлечь нормализованные слова и 4-буквенные стемы для быстрого индекса."""
    raw = str(text or "").lower().replace("ё", "е")
    seen: list[str] = []
    seen_set: set[str] = set()
    for m in _DWI_TOKEN_RE.finditer(raw):
        tok = m.group(0)
        if tok in _DWI_STOP:
            continue
        if tok not in seen_set:
            seen_set.add(tok)
            seen.append(tok)
        if len(tok) >= 5:
            stem = tok[:4]
            if stem not in seen_set and stem not in _DWI_STOP:
                seen_set.add(stem)
                seen.append(stem)
        if len(seen) >= 120:
            break
    return seen


def _dialogue_tokens(text: str) -> list[str]:
    """Извлечь нормализованные слова и 4-буквенные стемы для быстрого индекса.

    Uses the optional C++ Native Core (noah_native_text) when available, then
    falls back to the pure-Python implementation with identical semantics.
    """
    try:
        from noah.native_core import dialogue_tokens_native

        native = dialogue_tokens_native(text)
        if native is not None:
            return native
    except Exception:
        pass
    return _dialogue_tokens_py(text)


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
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS dialogue_word_index (
                profile TEXT NOT NULL,
                word TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                session TEXT NOT NULL,
                ts REAL NOT NULL
            )
        """)
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_dwi_profile_word "
            "ON dialogue_word_index (profile, word)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_dwi_msg "
            "ON dialogue_word_index (message_id)"
        )
        self._conn.commit()
        # миграция старых баз: добавляем колонку профиля, если её нет
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(messages)").fetchall()]
        if "profile" not in cols:
            self._conn.execute(
                "ALTER TABLE messages ADD COLUMN profile TEXT NOT NULL DEFAULT 'default'")
            self._conn.commit()
        # Первичное заполнение word-индекса для уже существующей БД
        try:
            has_msgs = self._conn.execute("SELECT 1 FROM messages LIMIT 1").fetchone()
            has_idx = self._conn.execute("SELECT 1 FROM dialogue_word_index LIMIT 1").fetchone()
            if has_msgs and not has_idx:
                self.rebuild_word_index()
        except Exception:
            pass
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
        with self._lock, self._conn:
            self._insert_message(role, content, brain, session or self._pinned or self.session, self.profile)

    def add_exchange(self, question: str, answer: str, *, brain: str, session: str | None = None) -> None:
        """Commit both messages and their search index entries together."""
        with self._lock, self._conn:
            sid = session or self._pinned or self.session
            profile = self.profile
            self._insert_message("user", question, None, sid, profile)
            self._insert_message("assistant", answer, brain, sid, profile)

    def _insert_message(self, role, content, brain, sid, profile):
        if content is None:
            norm_content = ""
        elif isinstance(content, list):
            parts = []
            for blk in content:
                if isinstance(blk, dict):
                    t = blk.get("text") or blk.get("content") or ""
                    if t:
                        parts.append(str(t))
                elif isinstance(blk, str) and blk:
                    parts.append(blk)
            norm_content = "\n".join(parts)
        else:
            norm_content = str(content)
        ts_now = time.time()
        cur = self._conn.execute(
            "INSERT INTO messages (session, ts, role, content, brain, profile) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (sid, ts_now, role, norm_content, brain, profile),
        )
        mid = int(cur.lastrowid or 0)
        if mid and role in ("user", "assistant"):
            toks = _dialogue_tokens(norm_content)
            if toks:
                self._conn.executemany(
                    "INSERT INTO dialogue_word_index (profile, word, message_id, session, ts) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(profile, w, mid, sid, ts_now) for w in toks],
                )

    def rebuild_word_index(self, profile: str | None = None) -> int:
        """Перестроить инвертированный индекс слов по сообщениям (dialogue_word_index)."""
        indexed = 0
        with self._lock:
            if profile is None:
                self._conn.execute("DELETE FROM dialogue_word_index")
                rows = self._conn.execute(
                    "SELECT id, session, ts, content, profile FROM messages "
                    "WHERE role IN ('user','assistant')"
                ).fetchall()
            else:
                self._conn.execute("DELETE FROM dialogue_word_index WHERE profile = ?", (str(profile),))
                rows = self._conn.execute(
                    "SELECT id, session, ts, content, profile FROM messages "
                    "WHERE profile = ? AND role IN ('user','assistant')",
                    (str(profile),),
                ).fetchall()
            batch: list[tuple[str, str, int, str, float]] = []
            for mid, sid, ts_v, content, prof in rows:
                toks = _dialogue_tokens(content)
                for w in toks:
                    batch.append((prof, w, int(mid), str(sid), float(ts_v)))
                if toks:
                    indexed += 1
            if batch:
                self._conn.executemany(
                    "INSERT INTO dialogue_word_index (profile, word, message_id, session, ts) "
                    "VALUES (?, ?, ?, ?, ?)",
                    batch,
                )
            self._conn.commit()
        return indexed

    def search_dialogues(self, query: str, limit: int = 12,
                         session: str | None = None) -> list[dict]:
        """Быстрый поиск по прошлым диалогам активного профиля через dialogue_word_index."""
        toks = _dialogue_tokens(query)
        if not toks:
            return []
        placeholders = ",".join("?" for _ in toks)
        args: list = [self.profile, *toks]
        sess_sql = ""
        if session:
            sess_sql = " AND d.session = ?"
            args.append(str(session))
        args.append(max(1, min(int(limit or 12), 50)))
        sql = (
            "SELECT m.id, m.session, m.ts, m.role, m.content, "
            "COUNT(DISTINCT d.word) AS score "
            "FROM dialogue_word_index d "
            "JOIN messages m ON m.id = d.message_id "
            f"WHERE d.profile = ? AND m.profile = d.profile AND d.word IN ({placeholders})"
            f"{sess_sql} "
            "GROUP BY m.id "
            "ORDER BY score DESC, m.ts DESC LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [
            {
                "id": int(r[0]),
                "session": str(r[1]),
                "ts": float(r[2]),
                "role": str(r[3]),
                "content": str(r[4]),
                "score": int(r[5]),
            }
            for r in rows
        ]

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
                    "SELECT content FROM messages WHERE session = ? AND profile = ? AND role = 'user' "
                    "ORDER BY id ASC LIMIT 1",
                    (sid, self.profile),
                ).fetchone()
                out.append({
                    "session": sid,
                    "started": started,
                    "messages": n,
                    "title": (r[0][:70] if r else "Диалог"),
                })
        return out

    def session_belongs_to_other_profile(self, session: str) -> bool:
        """Проверить, что сессия уже занята сообщениями другого профиля."""
        sid = str(session or "").strip()
        if not sid:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM messages WHERE session = ? AND profile != ? LIMIT 1",
                (sid, self.profile),
            ).fetchone()
        return row is not None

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
            self._conn.execute("DELETE FROM dialogue_word_index WHERE profile = ?", (self.profile,))
            cur = self._conn.execute("DELETE FROM messages WHERE profile = ?", (self.profile,))
            self._conn.commit()
        return cur.rowcount or 0

    def delete_session(self, session: str) -> int:
        """v0.19.0: удалить ОДИН диалог целиком (кнопка в списке диалогов)."""
        with self._lock:
            self._conn.execute(
                "DELETE FROM dialogue_word_index WHERE session = ? AND profile = ?",
                (str(session), self.profile),
            )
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
            indexed = self._conn.execute(
                "SELECT COUNT(DISTINCT message_id) FROM dialogue_word_index WHERE profile = ?",
                (self.profile,)).fetchone()[0]
        return {"messages": total, "sessions": sessions, "indexed_messages": indexed}

    def rename_profile(self, old: str, new: str) -> int:
        """v0.9.0: переименование профиля — диалоги следуют за человеком."""
        with self._lock:
            self._conn.execute(
                "UPDATE dialogue_word_index SET profile = ? WHERE profile = ?", (new, old))
            cur = self._conn.execute(
                "UPDATE messages SET profile = ? WHERE profile = ?", (new, old))
            self._conn.commit()
        return cur.rowcount or 0

    def delete_profile(self, name: str) -> int:
        """v0.9.0: диалоги удалённого профиля стираются полностью."""
        with self._lock:
            self._conn.execute("DELETE FROM dialogue_word_index WHERE profile = ?", (name,))
            cur = self._conn.execute("DELETE FROM messages WHERE profile = ?", (name,))
            self._conn.commit()
        return cur.rowcount or 0

    def close(self) -> None:
        try:
            with self._lock:
                self._conn.close()
        except Exception:
            pass
