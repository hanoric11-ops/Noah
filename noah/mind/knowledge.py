"""Семантическая память и граф знаний в стиле Cognee (Этап 1).

Надстройка поверх ``noah/mind/memory.py::KnowledgeStore`` без обязательных
тяжёлых зависимостей (работает 100% локально на stdlib + SQLite, при наличии
Ollama-эмбеддингов может учитывать векторное сходство):

  1. ``cognify(text, source, topic)`` — извлекает факты и триплеты связей
     ``(src, relation, dst)`` на русском/английском и индексирует чанки.
  2. ``retrieve(query, top_k, hops)`` — гибридный поиск (морфология/основы +
     char 3-gram косинусное сходство + синонимы + опц. вектор) + multi-hop
     обход графа знаний до ``hops`` шагов.
  3. Строгая изоляция по ``profile`` (tenant namespace).
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from typing import Callable

from noah.mind.memory import KnowledgeStore, _words, guess_topic

# Компактный двуязычный словарь смысловых групп для семантического поиска
# без внешних моделей (пересечения помогают находить родственные темы).
_CONCEPT_GROUPS: tuple[tuple[str, ...], ...] = (
    ("работа", "вакансия", "карьера", "резюме", "собеседование", "оффер", "job", "career", "cv", "resume"),
    ("программирование", "код", "разработка", "скрипт", "питон", "python", "code", "dev"),
    ("память", "запомни", "граф", "знания", "факт", "memory", "knowledge", "graph"),
    ("контейнер", "докер", "docker", "kubernetes", "кубер", "виртуализация"),
    ("база", "бд", "sql", "sqlite", "postgres", "postgresql", "database"),
    ("голос", "речь", "озвучка", "tts", "микрофон", "stt", "уши", "рот"),
    ("безопасность", "надзиратель", "песочница", "вирус", "пароль", "security", "sandbox"),
    ("город", "адрес", "живу", "место", "city", "location"),
    ("еда", "пицца", "кофе", "чай", "рецепт", "блюдо", "food"),
    ("здоровье", "сон", "спорт", "тренировка", "врач", "health"),
)

_SYNONYM_MAP: dict[str, set[str]] = {}
for _grp in _CONCEPT_GROUPS:
    _stems = {w[:4] if len(w) >= 5 else w for w in _grp}
    for _w in _grp:
        _st = _w[:4] if len(_w) >= 5 else _w
        _SYNONYM_MAP.setdefault(_st, set()).update(_stems)

_STOP = {
    "что", "как", "где", "кто", "это", "или", "для", "при", "про", "без",
    "над", "под", "меня", "мне", "мой", "моя", "моё", "мои", "ваш", "его",
    "просто", "привет", "пока", "да", "нет", "очень", "тут", "там", "если",
    "the", "and", "for", "with", "that", "this", "what", "how",
}

# Паттерны извлечения фактов и связей (src, relation, dst)
_TRIPLET_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"(?:меня\s+зовут|моё\s+имя|мое\s+имя)\s+([А-ЯЁA-Z][а-яёa-zA-Z0-9_-]{1,30})", re.IGNORECASE),
     "Пользователь", "зовут"),
    (re.compile(r"(?:я\s+живу\s+в|мой\s+город(?:\s*[—:-])?)\s+([А-ЯЁA-Z][а-яёa-zA-Z0-9\s-]{2,35})", re.IGNORECASE),
     "Пользователь", "живёт_в"),
    (re.compile(r"(?:я\s+ищу\s+работу|ищу\s+позицию|целевая\s+роль|хочу\s+работать)\s+(?:как\s+|на\s+позицию\s+)?([а-яёa-zA-Z0-9+#./\s-]{2,60})", re.IGNORECASE),
     "Пользователь", "ищет_работу"),
    (re.compile(r"(?:я\s+работаю|моя\s+профессия|я\s+по\s+специальности)\s+([а-яёa-zA-Z0-9+#./\s-]{2,50})", re.IGNORECASE),
     "Пользователь", "работает"),
    (re.compile(r"(?:я\s+люблю|мне\s+нравится|я\s+предпочитаю)\s+([а-яёa-zA-Z0-9\s,.-]{2,60})", re.IGNORECASE),
     "Пользователь", "предпочитает"),
    (re.compile(r"(?:я\s+знаю|я\s+использую|владею|изучаю)\s+([а-яёa-zA-Z0-9+#.,/\s-]{2,60})", re.IGNORECASE),
     "Пользователь", "использует"),
)

_ENTITY_LINK_RE = re.compile(
    r"([А-ЯЁA-Z][а-яёa-zA-Z0-9_.-]{1,40})\s+"
    r"(использует|работает\s+на|содержит|управляет|связан\s+с|зависит\s+от|включает|uses|runs\s+on|depends\s+on)\s+"
    r"([А-ЯЁA-Zа-яёa-z0-9_.-]{2,45})",
    re.IGNORECASE,
)


def _roots(text: str) -> list[str]:
    out: list[str] = []
    for w in _words(text):
        if w in _STOP:
            continue
        r = w[:4] if len(w) >= 5 else w
        if r not in out:
            out.append(r)
    return out


def _char_trigrams(text: str) -> dict[str, float]:
    norm = re.sub(r"\s+", " ", str(text or "").lower()).strip()
    if len(norm) < 3:
        return {norm: 1.0} if norm else {}
    counts: Counter[str] = Counter()
    padded = f" {norm} "
    for i in range(len(padded) - 2):
        g = padded[i:i + 3]
        if g.strip():
            counts[g] += 1
    total = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return {k: round(v / total, 4) for k, v in counts.most_common(64)}


def _cosine_dict(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(val * b.get(k, 0.0) for k, val in a.items())
    na = math.sqrt(sum(v * v for v in a.values())) or 1.0
    nb = math.sqrt(sum(v * v for v in b.values())) or 1.0
    return dot / (na * nb)


def _cosine_vec(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def extract_knowledge_triplets(text: str) -> list[tuple[str, str, str]]:
    """Извлечь семантические триплеты (src, relation, dst) из текста."""
    triplets: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    clean = str(text or "").strip()
    if not clean:
        return triplets

    for sent in re.split(r"[.!?\n;]+", clean):
        s = sent.strip()
        if len(s) < 4:
            continue
        for pat, src, rel in _TRIPLET_PATTERNS:
            m = pat.search(s)
            if m:
                dst = m.group(1).strip(" .,:;\"'«»")[:60]
                if dst and dst.lower() not in _STOP:
                    key = (src, rel, dst)
                    if key not in seen:
                        seen.add(key)
                        triplets.append(key)
        for m in _ENTITY_LINK_RE.finditer(s):
            src = m.group(1).strip(" .,:;\"'«»")[:50]
            rel = re.sub(r"\s+", "_", m.group(2).strip().lower())[:40]
            dst = m.group(3).strip(" .,:;\"'«»")[:50]
            if src and dst and src.lower() != dst.lower():
                key = (src, rel, dst)
                if key not in seen:
                    seen.add(key)
                    triplets.append(key)
    return triplets


class SemanticLayer:
    """Cognee-слой семантической памяти и Graph RAG поверх KnowledgeStore."""

    def __init__(self, store: KnowledgeStore, profile: str | None = None,
                 embed_fn: Callable[[str], list[float] | None] | None = None):
        self.store = store
        self.profile = str(profile or store.profile or "default")
        self._embed_fn = embed_fn
        self._init_tables()

    def _init_tables(self) -> None:
        with self.store._lock:
            self.store._conn.execute("""
                CREATE TABLE IF NOT EXISTS semantic_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    profile TEXT NOT NULL DEFAULT 'default',
                    note_id INTEGER NOT NULL DEFAULT 0,
                    text TEXT NOT NULL,
                    roots_json TEXT NOT NULL DEFAULT '[]',
                    trigrams_json TEXT NOT NULL DEFAULT '{}',
                    embedding_json TEXT NOT NULL DEFAULT '[]',
                    source TEXT NOT NULL DEFAULT 'диалог',
                    created REAL NOT NULL
                )
            """)
            self.store._conn.commit()

    def _compute_embedding(self, text: str) -> list[float]:
        if self._embed_fn is None:
            return []
        try:
            vec = self._embed_fn(text)
            if isinstance(vec, list) and vec:
                return [float(x) for x in vec[:512]]
        except Exception:
            pass
        return []

    def index_note(self, note_id: int, text: str, source: str = "заметка") -> int:
        """Индексировать заметку/чанк в семантический индекс."""
        clean = str(text or "").strip()[:2000]
        if not clean:
            return 0
        roots = _roots(clean)
        trigrams = _char_trigrams(clean)
        emb = self._compute_embedding(clean)
        with self.store._lock:
            row = self.store._conn.execute(
                "SELECT id FROM semantic_chunks WHERE profile = ? AND note_id = ? AND text = ?",
                (self.profile, int(note_id), clean),
            ).fetchone()
            if row:
                return int(row[0])
            cur = self.store._conn.execute(
                "INSERT INTO semantic_chunks "
                "(profile, note_id, text, roots_json, trigrams_json, embedding_json, source, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    self.profile,
                    int(note_id),
                    clean,
                    json.dumps(roots, ensure_ascii=False),
                    json.dumps(trigrams, ensure_ascii=False),
                    json.dumps(emb),
                    str(source)[:40],
                    time.time(),
                ),
            )
            self.store._conn.commit()
            return int(cur.lastrowid or 0)

    def cognify(self, text: str, source: str = "диалог",
                topic: str | None = None, importance: int = 1,
                store_note: bool = True, note_id: int | None = None) -> dict:
        """Cognee-пайплайн: текст → заметка + граф-триплеты + семантический индекс."""
        clean = str(text or "").strip()[:4000]
        if not clean:
            return {"status": "ignored", "note_id": 0, "triplets": 0, "chunks": 0}

        triplets = extract_knowledge_triplets(clean)
        linked = 0
        for src, rel, dst in triplets:
            if self.store.graph_link(src, dst, rel):
                linked += 1

        nid = int(note_id or 0)
        if store_note:
            nid = self.store.remember(
                clean[:2000],
                topic=topic or guess_topic(clean),
                kind="факт",
                importance=importance,
                source=source,
                profile=self.profile,
            )

        chunks_added = 0
        for part in [p.strip() for p in re.split(r"\n{2,}|(?<=[.!?])\s+", clean) if len(p.strip()) >= 8]:
            if self.index_note(nid, part, source=source):
                chunks_added += 1
        if not chunks_added and clean:
            if self.index_note(nid, clean[:2000], source=source):
                chunks_added += 1

        return {
            "status": "ok",
            "note_id": nid,
            "triplets": linked,
            "chunks": chunks_added,
        }

    def traverse_graph(self, seed_names: list[str], hops: int = 2,
                       max_paths: int = 12) -> list[dict]:
        """Multi-hop обход графа знаний от начальных сущностей (до ``hops`` шагов)."""
        if not seed_names or hops < 1:
            return []
        visited_nodes: set[int] = set()
        queue: list[tuple[int, str, int]] = []
        results: list[dict] = []
        seen_edges: set[tuple[int, int, str]] = set()

        with self.store._lock:
            all_nodes = self.store._conn.execute(
                "SELECT id, name, kind FROM graph_nodes WHERE profile = ?",
                (self.profile,),
            ).fetchall()
            id_to_name = {int(nid): str(nm) for nid, nm, _ in all_nodes}

            for seed in seed_names:
                s_low = str(seed or "").strip().lower()
                if len(s_low) < 2:
                    continue
                s_roots = _roots(s_low)
                for nid, nm, _kind in all_nodes:
                    nm_low = str(nm).lower()
                    matched = (s_low in nm_low or nm_low in s_low)
                    if not matched and s_roots:
                        nm_roots = _roots(nm_low)
                        matched = bool(nm_roots and set(s_roots) & set(nm_roots))
                    if matched and int(nid) not in visited_nodes:
                        visited_nodes.add(int(nid))
                        queue.append((int(nid), str(nm), 0))

            idx = 0
            while idx < len(queue) and len(results) < max_paths:
                cur_id, cur_name, depth = queue[idx]
                idx += 1
                if depth >= hops:
                    continue

                out_rows = self.store._conn.execute(
                    "SELECT dst, relation FROM graph_edges WHERE profile = ? AND src = ?",
                    (self.profile, cur_id),
                ).fetchall()
                for dst_id, rel in out_rows:
                    dst_id = int(dst_id)
                    ekey = (cur_id, dst_id, str(rel))
                    if ekey not in seen_edges:
                        seen_edges.add(ekey)
                        results.append({
                            "src": cur_name,
                            "relation": str(rel),
                            "dst": id_to_name.get(dst_id, str(dst_id)),
                            "hop": depth + 1,
                        })
                    if dst_id not in visited_nodes and depth + 1 < hops:
                        visited_nodes.add(dst_id)
                        queue.append((dst_id, id_to_name.get(dst_id, ""), depth + 1))

                in_rows = self.store._conn.execute(
                    "SELECT src, relation FROM graph_edges WHERE profile = ? AND dst = ?",
                    (self.profile, cur_id),
                ).fetchall()
                for src_id, rel in in_rows:
                    src_id = int(src_id)
                    ekey = (src_id, cur_id, str(rel))
                    if ekey not in seen_edges:
                        seen_edges.add(ekey)
                        results.append({
                            "src": id_to_name.get(src_id, str(src_id)),
                            "relation": str(rel),
                            "dst": cur_name,
                            "hop": depth + 1,
                        })
                    if src_id not in visited_nodes and depth + 1 < hops:
                        visited_nodes.add(src_id)
                        queue.append((src_id, id_to_name.get(src_id, ""), depth + 1))

        return results[:max_paths]

    def retrieve(self, query: str, top_k: int = 6, hops: int = 2) -> dict:
        """Гибридный семантический поиск заметок + multi-hop граф связей."""
        q = str(query or "").strip()
        if not q:
            return {"notes": [], "graph": []}

        q_roots = _roots(q)
        q_expanded: set[str] = set(q_roots)
        for r in q_roots:
            q_expanded.update(_SYNONYM_MAP.get(r, ()))
        q_tri = _char_trigrams(q)
        q_emb = self._compute_embedding(q)

        # Получаем сохранённые чанки и все заметки профиля
        notes = self.store.notes(limit=500)
        chunk_by_note: dict[int, list[tuple[str, list[str], dict[str, float], list[float]]]] = {}
        orphan_chunks: list[dict] = []
        with self.store._lock:
            c_rows = self.store._conn.execute(
                "SELECT note_id, text, roots_json, trigrams_json, embedding_json "
                "FROM semantic_chunks WHERE profile = ? ORDER BY id DESC LIMIT 1000",
                (self.profile,),
            ).fetchall()
        for nid, ctext, rj, tj, ej in c_rows:
            try:
                c_roots = json.loads(rj or "[]")
            except Exception:
                c_roots = []
            try:
                c_tri = json.loads(tj or "{}")
            except Exception:
                c_tri = {}
            try:
                c_emb = json.loads(ej or "[]")
            except Exception:
                c_emb = []
            nid_int = int(nid or 0)
            if nid_int > 0:
                chunk_by_note.setdefault(nid_int, []).append((ctext, c_roots, c_tri, c_emb))
            else:
                orphan_chunks.append({"text": ctext, "roots": c_roots, "tri": c_tri, "emb": c_emb})

        scored_notes: list[tuple[float, float, dict]] = []
        for n in notes:
            nid = int(n["id"])
            hay = f"{n['topic']} {n['content']}"
            n_roots = set(_roots(hay))
            exact_hits = len(set(q_roots) & n_roots) if q_roots else 0
            syn_hits = len((q_expanded - set(q_roots)) & n_roots) if q_roots else 0
            tri_sim = _cosine_dict(q_tri, _char_trigrams(hay))

            vec_sim = 0.0
            for _ct, c_roots, c_tri, c_emb in chunk_by_note.get(nid, []):
                tri_sim = max(tri_sim, _cosine_dict(q_tri, c_tri))
                if q_emb and c_emb:
                    vec_sim = max(vec_sim, _cosine_vec(q_emb, c_emb))

            score = exact_hits * 1.4 + syn_hits * 0.7 + tri_sim * 1.2 + vec_sim * 2.0
            # Отсекаем чистый шум: нужен либо корневой/синонимный хит, либо сильное сходство
            if exact_hits > 0 or syn_hits > 0 or tri_sim >= 0.24 or vec_sim >= 0.45:
                score += float(n.get("importance", 1)) * 0.1
                scored_notes.append((score, float(n.get("updated", 0.0)), n))

        # Добавляем орфанные семантические чанки (например от cognify(..., store_note=False))
        for oc in orphan_chunks:
            oc_roots = set(oc["roots"])
            exact_hits = len(set(q_roots) & oc_roots) if q_roots else 0
            syn_hits = len((q_expanded - set(q_roots)) & oc_roots) if q_roots else 0
            tri_sim = _cosine_dict(q_tri, oc["tri"])
            vec_sim = _cosine_vec(q_emb, oc["emb"]) if (q_emb and oc["emb"]) else 0.0
            score = exact_hits * 1.4 + syn_hits * 0.7 + tri_sim * 1.2 + vec_sim * 2.0
            if exact_hits > 0 or syn_hits > 0 or tri_sim >= 0.24 or vec_sim >= 0.45:
                scored_notes.append((score, 0.0, {
                    "id": 0, "topic": guess_topic(oc["text"]),
                    "content": oc["text"], "kind": "факт", "importance": 1,
                }))

        scored_notes.sort(key=lambda t: (t[0], t[1]), reverse=True)
        top_notes = [n for _, _, n in scored_notes[:max(1, int(top_k))]]

        # Сбор начальных сущностей для multi-hop графа: из запроса + из топ-заметок
        seeds = list(_words(q))
        for n in top_notes[:3]:
            for w in _words(n.get("content", ""))[:6]:
                if w not in _STOP and w not in seeds:
                    seeds.append(w)
        graph_paths = self.traverse_graph(seeds, hops=hops, max_paths=10)
        return {"notes": top_notes, "graph": graph_paths}

    def context_block(self, query: str, top_k: int = 6, max_chars: int = 750) -> str | None:
        """Сформировать компактный блок «Память и граф знаний» для диалога."""
        res = self.retrieve(query, top_k=top_k, hops=2)
        notes = res["notes"]
        graph = res["graph"]
        if not notes and not graph:
            return None

        sections: list[str] = []
        used_chars = 0

        if notes:
            n_lines = ["Память Ной (семантический поиск по фактам, не выдумывай):"]
            used_chars += len(n_lines[0])
            for n in notes[:top_k]:
                line = f"- [{n['topic']}] {n['content']}"
                if used_chars + len(line) > max_chars:
                    break
                n_lines.append(line)
                used_chars += len(line)
            if len(n_lines) > 1:
                sections.append("\n".join(n_lines))

        if graph and used_chars < max_chars:
            g_lines = ["Граф знаний Ной (связи между сущностями):"]
            used_chars += len(g_lines[0])
            for edge in graph:
                line = f"- {edge['src']} —[{edge['relation']}]→ {edge['dst']}"
                if used_chars + len(line) > max_chars:
                    break
                g_lines.append(line)
                used_chars += len(line)
            if len(g_lines) > 1:
                sections.append("\n".join(g_lines))

        return "\n\n".join(sections) if sections else None

    def delete_profile_index(self, name: str) -> None:
        with self.store._lock:
            self.store._conn.execute(
                "DELETE FROM semantic_chunks WHERE profile = ?", (name,))
            self.store._conn.commit()
