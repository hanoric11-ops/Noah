"""Долговременная память Ной.

Локальная база знаний переживает перезапуски, каждая заметка хранит
версии правок, а размышления сохраняются в датированную летопись.
Поиск — на Python (для корректной поддержки кириллицы без учёта регистра).

Хранилище: SQLite data/mind/memory.db. Таблицы:
  notes          — заметки-факты (тема, содержание, вид, важность, версия);
  note_versions  — история правок заметки (старые версии сохраняются);
  reflections    — размышления Ной: датированная летопись самоанализа.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

_KINDS = ("факт", "урок", "предпочтение", "привычка", "размышление")

# лёгкая догадка темы по словам (как prefs_category_guess в personal.py)
_TOPIC_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("вкусы", ("люблю", "нравится", "любим", "предпочит")),
    ("работа", ("работ", "проект", "код", "программ", "задач")),
    ("люди", ("жена", "супруг", "друг", "коллег", "мама", "папа", "сын", "дочь")),
    ("планы", ("план", "хочу", "собир", "намерен")),
    ("здоровье", ("здоров", "болит", "врач", "таблет")),
    ("дом", ("квартир", "дом", "свет", "розет", "интернет")),
)


def guess_topic(text: str) -> str:
    low = str(text or "").lower()
    for topic, keys in _TOPIC_HINTS:
        if any(k in low for k in keys):
            return topic
    return "факт"


def _words_py(text: str) -> list[str]:
    return re.findall(r"[а-яёa-z0-9]{2,}", str(text or "").lower())


def _words(text: str) -> list[str]:
    """Extract lowercased word tokens (duplicates preserved).

    Uses optional C++ Native Core (noah_native_text) when available, then falls
    back to the pure-Python implementation with identical semantics.
    """
    try:
        from noah.native_core import extract_words_native

        native = extract_words_native(text)
        if native is not None:
            return native
    except Exception:
        pass
    return _words_py(text)


class KnowledgeStore:
    """Долговременные знания Ной: заметки с версиями + летопись размышлений."""

    def __init__(self, db_path: str | Path, profile: str = "default"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.profile = str(profile or "default")
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), timeout=10,
                                     check_same_thread=False)
        c = self._conn
        c.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                topic TEXT NOT NULL DEFAULT 'факт',
                content TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'факт',
                importance INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL DEFAULT 'пользователь',
                version INTEGER NOT NULL DEFAULT 1,
                created REAL NOT NULL,
                updated REAL NOT NULL
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS note_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                note_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                ts REAL NOT NULL
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS reflections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                kind TEXT NOT NULL DEFAULT 'самоанализ',
                title TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT '',
                ts REAL NOT NULL
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS graph_nodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'сущность',
                created REAL NOT NULL,
                UNIQUE(profile, name)
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS graph_edges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                src INTEGER NOT NULL,
                dst INTEGER NOT NULL,
                relation TEXT NOT NULL,
                created REAL NOT NULL
            )""")
        c.commit()


    # ------------------------------------------------------------------ граф знаний
    def graph_add_node(self, name: str, kind: str = "сущность") -> int:
        """Добавить вершину графа знаний (сущность). Возвращает id."""
        name = str(name or "").strip()[:80]
        if not name:
            return 0
        kind = str(kind or "сущность")[:40]
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM graph_nodes WHERE profile = ? AND name = ?",
                (self.profile, name)).fetchone()
            if row:
                return int(row[0])
            cur = self._conn.execute(
                "INSERT INTO graph_nodes (profile, name, kind, created) "
                "VALUES (?, ?, ?, ?)",
                (self.profile, name, kind, time.time()))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def graph_link(self, src: str, dst: str, relation: str) -> bool:
        """Создать связь (edge) между двумя сущностями."""
        src_id = self.graph_add_node(src)
        dst_id = self.graph_add_node(dst)
        relation = str(relation or "связь").strip()[:60]
        if not src_id or not dst_id:
            return False
        with self._lock:
            self._conn.execute(
                "INSERT INTO graph_edges (profile, src, dst, relation, created) "
                "VALUES (?, ?, ?, ?, ?)",
                (self.profile, src_id, dst_id, relation, time.time()))
            self._conn.commit()
        return True

    def graph_node(self, name: str) -> dict | None:
        """Сущность + её связи (обоих направлений)."""
        name = str(name or "").strip()
        if not name:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT id, name, kind FROM graph_nodes "
                "WHERE profile = ? AND name = ?",
                (self.profile, name)).fetchone()
            if not row:
                return None
            node_id = int(row[0])
            edges = self._conn.execute(
                "SELECT e.relation, n.name FROM graph_edges e "
                "JOIN graph_nodes n ON n.id = e.dst "
                "WHERE e.profile = ? AND e.src = ?",
                (self.profile, node_id)).fetchall()
            back = self._conn.execute(
                "SELECT e.relation, n.name FROM graph_edges e "
                "JOIN graph_nodes n ON n.id = e.src "
                "WHERE e.profile = ? AND e.dst = ?",
                (self.profile, node_id)).fetchall()
        return {"id": node_id, "name": row[1], "kind": row[2],
                "links": [{"relation": r, "to": n} for r, n in edges],
                "inbound": [{"relation": r, "from": n} for r, n in back]}

    def graph_stats(self) -> dict:
        """Статистика графа знаний."""
        with self._lock:
            nodes = self._conn.execute(
                "SELECT COUNT(*) FROM graph_nodes WHERE profile = ?",
                (self.profile,)).fetchone()[0]
            edges = self._conn.execute(
                "SELECT COUNT(*) FROM graph_edges WHERE profile = ?",
                (self.profile,)).fetchone()[0]
        return {"nodes": int(nodes), "edges": int(edges)}

    def graph_export(self) -> dict:
        """Экспорт графа знаний (общая память — переносимый JSON)."""
        with self._lock:
            nodes = self._conn.execute(
                "SELECT id, name, kind FROM graph_nodes WHERE profile = ?",
                (self.profile,)).fetchall()
            edges = self._conn.execute(
                "SELECT src, dst, relation FROM graph_edges WHERE profile = ?",
                (self.profile,)).fetchall()
        by_id = {int(n[0]): n[1] for n in nodes}
        return {
            "nodes": [{"name": n[1], "kind": n[2]} for n in nodes],
            "edges": [{"src": by_id.get(int(e[0]), ""),
                       "dst": by_id.get(int(e[1]), ""),
                       "relation": e[2]} for e in edges],
        }

    def graph_import(self, data: dict) -> int:
        """Импорт графа знаний (объединение, без дубликатов)."""
        try:
            nodes = (data or {}).get("nodes") or []
            edges = (data or {}).get("edges") or []
        except AttributeError:
            return 0
        added = 0
        with self._lock:
            for n in nodes:
                name = str((n or {}).get("name", "")).strip()[:80]
                if not name:
                    continue
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO graph_nodes "
                    "(profile, name, kind, created) VALUES (?, ?, ?, ?)",
                    (self.profile, name,
                     str((n or {}).get("kind", "сущность"))[:40], time.time()))
                if cur.rowcount:
                    added += 1
            name_by_id = {n[1]: n[0] for n in
                          self._conn.execute(
                              "SELECT id, name FROM graph_nodes WHERE profile = ?",
                              (self.profile,)).fetchall()}
            for e in edges:
                src = str((e or {}).get("src", "")).strip()[:80]
                dst = str((e or {}).get("dst", "")).strip()[:80]
                relation = str((e or {}).get("relation", "связь")).strip()[:60]
                s_id = name_by_id.get(src)
                d_id = name_by_id.get(dst)
                if not s_id or not d_id:
                    continue
                self._conn.execute(
                    "INSERT INTO graph_edges "
                    "(profile, src, dst, relation, created) VALUES (?, ?, ?, ?, ?)",
                    (self.profile, s_id, d_id, relation, time.time()))
            self._conn.commit()
        return added

    def graph_context(self, query: str, max_chars: int = 400) -> str | None:
        """Граф знаний, релевантный запросу (сущности + их связи)."""
        query = str(query or "").strip()
        if not query:
            return None
        low = query.lower()
        found = []
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, name, kind FROM graph_nodes WHERE profile = ?",
                (self.profile,)).fetchall()
            for node_id, name, kind in rows:
                if str(name).lower() not in low:
                    continue
                edges = self._conn.execute(
                    "SELECT e.relation, n.name FROM graph_edges e "
                    "JOIN graph_nodes n ON n.id = e.dst "
                    "WHERE e.profile = ? AND e.src = ?",
                    (self.profile, node_id)).fetchall()
                back = self._conn.execute(
                    "SELECT e.relation, n.name FROM graph_edges e "
                    "JOIN graph_nodes n ON n.id = e.src "
                    "WHERE e.profile = ? AND e.dst = ?",
                    (self.profile, node_id)).fetchall()
                found.append({"name": name, "kind": kind,
                              "links": [{"relation": r, "to": n} for r, n in edges],
                              "inbound": [{"relation": r, "from": n} for r, n in back]})
        if not found:
            return None
        lines = ["Граф знаний Ной (связи между сущностями):"]
        total = len(lines[0])
        for node in found:
            links = ([f"→ {l['to']} ({l['relation']})" for l in node["links"]]
                     + [f"← {l['from']} ({l['relation']})" for l in node["inbound"]])
            line = f"- {node['name']}: " + ", ".join(links) if links else \
                   f"- {node['name']} (связей нет)"
            if total + len(line) > max_chars:
                break
            lines.append(line)
            total += len(line)
        return "\n".join(lines) if len(lines) > 1 else None

    # ------------------------------------------------------------------ заметки
    def remember(self, content: str, topic: str | None = None,
                 kind: str = "факт", importance: int = 1,
                 source: str = "пользователь", profile: str | None = None) -> int:
        """Запомнить факт. Дубликат по содержанию не плодится."""
        content = str(content or "").strip()[:2000]
        if not content:
            return 0
        prof = profile or self.profile
        topic = str(topic or guess_topic(content))[:40]
        kind = kind if kind in _KINDS else "факт"
        importance = max(0, min(3, int(importance or 1)))
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content FROM notes WHERE profile = ?", (prof,)).fetchall()
            low = content.lower()
            dup = next((r for r in rows if str(r[1]).lower() == low), None)
            if dup:
                return int(dup[0])
            cur = self._conn.execute(
                "INSERT INTO notes (profile, topic, content, kind, importance, "
                "source, version, created, updated) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (prof, topic, content, kind, importance, str(source)[:40], now, now))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def edit(self, note_id: int, new_content: str) -> bool:
        """Правка заметки: старая версия уходит в note_versions (история целá)."""
        new_content = str(new_content or "").strip()[:2000]
        if not new_content:
            return False
        with self._lock:
            row = self._conn.execute(
                "SELECT content, version FROM notes WHERE id = ? AND profile = ?",
                (int(note_id), self.profile)).fetchone()
            if not row:
                return False
            self._conn.execute(
                "INSERT INTO note_versions (note_id, content, ts) VALUES (?, ?, ?)",
                (int(note_id), row[0], time.time()))
            self._conn.execute(
                "UPDATE notes SET content = ?, version = ?, updated = ? "
                "WHERE id = ?",
                (new_content, int(row[1]) + 1, time.time(), int(note_id)))
            has_sem = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic_chunks'"
            ).fetchone()
            if has_sem:
                self._conn.execute(
                    "DELETE FROM semantic_chunks WHERE note_id = ? AND profile = ?",
                    (int(note_id), self.profile))
            self._conn.commit()
        return True

    def forget(self, note_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM notes WHERE id = ? AND profile = ?",
                (int(note_id), self.profile))
            if cur.rowcount:
                self._conn.execute(
                    "DELETE FROM note_versions WHERE note_id = ?", (int(note_id),))
                has_sem = self._conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic_chunks'"
                ).fetchone()
                if has_sem:
                    self._conn.execute(
                        "DELETE FROM semantic_chunks WHERE note_id = ? AND profile = ?",
                        (int(note_id), self.profile))
            self._conn.commit()
        return bool(cur.rowcount)

    def find(self, note_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, topic, content, kind, importance, source, version, "
                "created, updated FROM notes WHERE id = ? AND profile = ?",
                (int(note_id), self.profile)).fetchone()
        if not row:
            return None
        return {"id": row[0], "topic": row[1], "content": row[2], "kind": row[3],
                "importance": row[4], "source": row[5], "version": row[6],
                "created": row[7], "updated": row[8]}

    def notes(self, kind: str | None = None, limit: int = 200) -> list[dict]:
        prof = self.profile
        q = ("SELECT id, topic, content, kind, importance, source, version, "
             "created, updated FROM notes WHERE profile = ?")
        args: list = [prof]
        if kind:
            q += " AND kind = ?"
            args.append(str(kind))
        q += " ORDER BY updated DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [{"id": r[0], "topic": r[1], "content": r[2], "kind": r[3],
                 "importance": r[4], "source": r[5], "version": r[6],
                 "created": r[7], "updated": r[8]} for r in rows]

    def history(self, note_id: int) -> list[dict]:
        """Прежние версии заметки (правки не стирают историю изменений)."""
        with self._lock:
            own = self._conn.execute(
                "SELECT 1 FROM notes WHERE id = ? AND profile = ?",
                (int(note_id), self.profile)).fetchone()
            if not own:
                return []
            rows = self._conn.execute(
                "SELECT content, ts FROM note_versions WHERE note_id = ? "
                "ORDER BY ts DESC", (int(note_id),)).fetchall()
        return [{"content": r[0], "ts": r[1]} for r in rows]

    # ------------------------------------------------------------------ поиск
    def search(self, query: str, top_k: int = 6) -> list[dict]:
        """Поиск заметок по словам. Кириллица через Python (SQLite не умеет).

        Русская морфология: «пицца» должна находить «пиццу». Берём обрубок
        корня (первые 4 буквы длинных слов) — грубо, но для блока контекста
        надёжнее точного совпадения форм.
        """
        raw = _words(query)
        roots: list[str] = []
        for w in raw:
            root = w[:4] if len(w) >= 5 else w
            if root not in roots:
                roots.append(root)
        if not roots:
            return []
        scored: list[tuple[float, float, dict]] = []
        for n in self.notes(limit=500):
            hay = f"{n['topic']} {n['content']}".lower()
            score = sum(1 for r in roots if r in hay)
            if score:
                scored.append((score + n["importance"] * 0.1, n["updated"], n))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return [n for _, _, n in scored[:max(1, int(top_k))]]

    def context_block(self, query: str, top_k: int = 6,
                      max_chars: int = 700) -> str | None:
        """Блок «Память Ной» для контекста мозга (коротко, только релевантное)."""
        hits = self.search(query, top_k=top_k)
        if not hits:
            return None
        lines = ["Память Ноя (долговременные факты о пользователе и доме, не выдумывай):"]
        total = len(lines[0])
        used = 0
        for n in hits:
            line = f"- [{n['topic']}] {n['content']}"
            if total + len(line) > max_chars or used >= top_k:
                break
            lines.append(line)
            total += len(line)
            used += 1
        return "\n".join(lines) if used else None

    def digest(self, limit: int = 12) -> str:
        """«Что ты помнишь» — человеческий дайджест долговременной памяти."""
        items = self.notes(limit=int(limit))
        if not items:
            return "Постоянная память пока пуста: скажите «запомни …» — и я сохраню."
        lines = [f"В постоянной памяти {len(items)} записей, самые свежие:"]
        for n in items:
            mark = {0: "·", 1: "•", 2: "◆", 3: "★"}.get(int(n["importance"]), "•")
            lines.append(f"{mark} [{n['topic']}] {n['content'][:110]}")
        return "\n".join(lines)

    # ------------------------------------------------------------------ летопись
    def add_reflection(self, kind: str, title: str, body: str,
                       profile: str | None = None) -> int:
        """Добавить запись размышления в датированную летопись."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO reflections (profile, kind, title, body, ts) "
                "VALUES (?, ?, ?, ?, ?)",
                (profile or self.profile, str(kind or "самоанализ")[:30],
                 str(title or "")[:120], str(body or "")[:8000], time.time()))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def reflections(self, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, kind, title, body, ts FROM reflections "
                "WHERE profile = ? ORDER BY ts DESC LIMIT ?",
                (self.profile, int(limit))).fetchall()
        return [{"id": r[0], "kind": r[1], "title": r[2], "body": r[3], "ts": r[4]}
                for r in rows]

    def prune_usage_reflections(self, retention_days: int = 90) -> int:
        """Удалить истёкшие выводы, полученные из desktop usage-агрегатов."""
        try:
            days = max(7, min(365, int(retention_days)))
        except (TypeError, ValueError, OverflowError):
            days = 90
        cutoff = time.time() - days * 24 * 60 * 60
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM reflections WHERE kind = 'usage_selfdev' AND ts < ?",
                (cutoff,),
            )
            self._conn.commit()
        return int(cur.rowcount or 0)

    def clear_usage_reflections(self, profile: str | None = None) -> int:
        """Delete all usage-derived insights for one profile only."""
        target = str(profile or self.profile)
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM reflections WHERE profile = ? AND kind = 'usage_selfdev'",
                (target,),
            )
            self._conn.commit()
        return int(cur.rowcount or 0)

    # ------------------------------------------------------------------ служебное
    def rename_profile(self, old: str, new: str) -> None:
        with self._lock:
            tables = ["notes", "reflections", "graph_nodes", "graph_edges"]
            has_sem = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic_chunks'"
            ).fetchone()
            if has_sem:
                tables.append("semantic_chunks")
            for table in tables:
                self._conn.execute(
                    f"UPDATE {table} SET profile = ? WHERE profile = ?", (new, old))
            self._conn.commit()

    def delete_profile(self, name: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM note_versions WHERE note_id IN "
                "(SELECT id FROM notes WHERE profile = ?)", (name,))
            tables = ["notes", "reflections", "graph_edges", "graph_nodes"]
            has_sem = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic_chunks'"
            ).fetchone()
            if has_sem:
                tables.append("semantic_chunks")
            for table in tables:
                self._conn.execute(f"DELETE FROM {table} WHERE profile = ?", (name,))
            self._conn.commit()

    def stats(self) -> dict:
        with self._lock:
            notes = self._conn.execute(
                "SELECT COUNT(*) FROM notes WHERE profile = ?",
                (self.profile,)).fetchone()[0]
            refl = self._conn.execute(
                "SELECT COUNT(*) FROM reflections WHERE profile = ?",
                (self.profile,)).fetchone()[0]
        return {"notes": notes, "reflections": refl}

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass


class MemoryConsolidator:
    """Консолидатор памяти Ноя.

    Выполняет безопасную фоновую или ручную уборку долговременной памяти:
      1) объединяет близкие/дублирующиеся заметки (сохраняя прежние версии
         в `note_versions`, повышая `importance` и удаляя избыточные копии);
      2) дистиллирует явные предпочтения/факты из последних диалогов (если
         передан `dialogue_memory`) через `selfdev`-мозг или локальный разбор;
      3) фиксирует итог в летописи (`reflections`, kind='консолидация').
    """

    def __init__(self, similarity_threshold: float = 0.72) -> None:
        self.similarity_threshold = max(0.5, min(0.95, float(similarity_threshold)))

    @staticmethod
    def _jaccard(a: str, b: str) -> float:
        wa = set(_words(a))
        wb = set(_words(b))
        if not wa or not wb:
            return 0.0
        inter = len(wa & wb)
        union = len(wa | wb)
        return inter / float(max(1, union))

    def consolidate(
        self,
        knowledge: KnowledgeStore,
        *,
        dialogue_memory=None,
        brain=None,
        max_notes: int = 300,
    ) -> dict:
        """Консолидировать заметки + недавние диалоги в KnowledgeStore."""
        items = knowledge.notes(limit=max(20, int(max_notes)))
        merged = 0
        removed = 0
        distilled = 0
        removed_ids: set[int] = set()

        # 1) Слияние близких/повторяющихся фактов в пределах одного topic (или без topic)
        for i, base in enumerate(items):
            bid = int(base["id"])
            if bid in removed_ids:
                continue
            b_txt = str(base.get("content") or "").strip()
            if not b_txt:
                continue
            b_low = b_txt.lower()
            for dup in items[i + 1:]:
                did = int(dup["id"])
                if did in removed_ids:
                    continue
                if str(base.get("topic") or "") != str(dup.get("topic") or ""):
                    continue
                d_txt = str(dup.get("content") or "").strip()
                if not d_txt:
                    continue
                d_low = d_txt.lower()
                sim = self._jaccard(b_txt, d_txt)
                is_sub = (len(d_low) >= 8 and d_low in b_low) or (len(b_low) >= 8 and b_low in d_low)
                if sim < self.similarity_threshold and not is_sub:
                    continue
                # Выбираем более полный текст как основу и сохраняем объединение
                if len(d_txt) > len(b_txt) and b_low not in d_low:
                    combined = f"{d_txt} ({b_txt})"[:600]
                elif len(d_txt) > len(b_txt):
                    combined = d_txt[:600]
                elif d_low not in b_low and sim < 0.92:
                    combined = f"{b_txt}; {d_txt}"[:600]
                else:
                    combined = b_txt[:600]
                if combined != b_txt:
                    knowledge.edit(bid, combined)
                    base["content"] = combined
                    b_txt = combined
                    b_low = combined.lower()
                knowledge.forget(did)
                removed_ids.add(did)
                merged += 1
                removed += 1

        # 2) Дистилляция новых фактов из недавних реплик диалога
        if dialogue_memory is not None:
            recent_lines: list[str] = []
            try:
                sess = dialogue_memory.list_sessions(limit=3)
                for s in sess:
                    for m in dialogue_memory.get_history(s["session"], limit=20):
                        if m.get("role") == "user":
                            recent_lines.append(str(m.get("content") or ""))
            except Exception:
                recent_lines = []

            if brain is not None and recent_lines:
                try:
                    joined = "\n".join(ln[:200] for ln in recent_lines[:15])
                    ans = brain.chat(
                        messages=[
                            {"role": "system", "content": (
                                "Выдели до 3 коротких долговременных фактов о пользователе "
                                "или его проектах (каждый с новой строки). Без выдумок."
                            )},
                            {"role": "user", "content": joined},
                        ],
                        role="selfdev",
                    )
                    reply = str(ans[0] if isinstance(ans, tuple) else ans or "")
                    for ln in reply.splitlines():
                        fact = ln.strip("•-* \t")
                        if 8 <= len(fact) <= 220:
                            if knowledge.remember(fact, topic="итог-диалога",
                                                  kind="факт", importance=1,
                                                  source="консолидатор"):
                                distilled += 1
                except Exception:
                    pass
            elif recent_lines:
                try:
                    from noah.mind.lexicon import extract_knowledge_triplets
                    for ln in recent_lines[:25]:
                        for src_e, rel, dst_e in extract_knowledge_triplets(ln):
                            fact = f"{src_e} — {rel} — {dst_e}"
                            if knowledge.remember(fact, topic="факт-диалога",
                                                  kind="факт", importance=1,
                                                  source="консолидатор"):
                                distilled += 1
                except Exception:
                    pass

        remaining = len(knowledge.notes(limit=max_notes))
        summary = (
            f"Консолидация памяти: объединено дублей {merged}, "
            f"извлечено новых фактов {distilled}, осталось заметок {remaining}."
        )
        try:
            knowledge.add_reflection("консолидация", "Консолидация памяти", summary)
        except Exception:
            pass
        return {
            "status": "ok",
            "merged": merged,
            "removed": removed,
            "distilled": distilled,
            "total_notes": remaining,
            "summary": summary,
        }

    def build_daily_digest(
        self,
        knowledge: KnowledgeStore,
        *,
        parked_tasks: list[dict] | None = None,
        reminders: list[dict] | None = None,
        hours: int = 24,
        now_ts: float | None = None,
    ) -> dict:
        """Собрать структурированный дневной/ночной дайджест без галлюцинаций."""
        cur = float(now_ts if now_ts is not None else time.time())
        cutoff = cur - max(1, int(hours)) * 3600.0
        notes = knowledge.notes(limit=250) or []
        recent_notes = [
            n for n in notes
            if float(n.get("updated") or n.get("created") or 0.0) >= cutoff
        ]
        important_notes = [
            n for n in notes if int(n.get("importance") or 1) >= 2
        ][:6]
        refs = (knowledge.reflections(limit=8) or [])[:4]
        parked_open = [
            p for p in (parked_tasks or [])
            if isinstance(p, dict) and p.get("status", "parked") == "parked"
        ]
        rems_open = [r for r in (reminders or []) if isinstance(r, dict)]

        lines: list[str] = [
            f"Дайджест за последние {int(hours)} ч:",
            f"• Заметок в памяти: {len(notes)} (обновлено за выбранный период: {len(recent_notes)})",
        ]
        if recent_notes:
            lines.append("\nНовые и обновлённые факты:")
            for n in recent_notes[:6]:
                topic = f"[{n['topic']}] " if n.get("topic") else ""
                lines.append(f"  - {topic}{str(n.get('content') or '')[:140]}")
        elif important_notes:
            lines.append("\nКлючевые опорные факты:")
            for n in important_notes[:5]:
                lines.append(f"  - {str(n.get('content') or '')[:140]}")

        if parked_open:
            lines.append(f"\nОтложенные задачи (Park & Resume, {len(parked_open)}):")
            for p in parked_open[:5]:
                lines.append(f"  - 🅿 {p.get('title')}")

        if rems_open:
            lines.append(f"\nБлижайшие напоминания ({len(rems_open)}):")
            for r in rems_open[:5]:
                lines.append(f"  - ⏰ {str(r.get('text') or '')[:120]}")

        if refs:
            lines.append("\nПоследние записи летописи:")
            for rf in refs[:3]:
                lines.append(f"  - {rf.get('title')}: {str(rf.get('body') or '')[:110]}")

        md = "\n".join(lines)
        return {
            "status": "ok",
            "title": "Итоги дня и памяти Ноя",
            "markdown": md,
            "stats": {
                "total_notes": len(notes),
                "recent_notes": len(recent_notes),
                "parked_open": len(parked_open),
                "pending_reminders": len(rems_open),
                "reflections": len(refs),
            },
        }


