"""Семантическая память и граф знаний.

Надстройка поверх ``noah/mind/memory.py::KnowledgeStore`` без обязательных
тяжёлых зависимостей (работает 100% локально на stdlib + SQLite, при наличии
эмбеддингов может учитывать векторное сходство):

  1. ``cognify(text, source, topic)`` — извлекает факты и триплеты связей
     ``(src, relation, dst)`` на русском/английском и индексирует чанки.
  2. ``retrieve(query, top_k, hops)`` — гибридный поиск (морфология/основы +
     char 3-gram косинусное сходство + синонимы + опц. вектор) + multi-hop
     обход графа знаний до ``hops`` шагов.
  3. Строгая изоляция по ``profile`` (tenant namespace).
"""
from __future__ import annotations

import functools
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
    (re.compile(r"(?:моя\s+привычка|у\s+меня\s+(?:есть\s+)?привычка|я\s+привык(?:ла)?|я\s+обычно|я\s+всегда|по\s+утрам\s+я|по\s+вечерам\s+я|каждый\s+день\s+я)\s*(?:—|-|:|это)?\s*([а-яёa-zA-Z0-9\s,.:-]{3,75})", re.IGNORECASE),
     "Пользователь", "привычка"),
    (re.compile(r"(?:я\s+знаю|я\s+использую|владею|изучаю)\s+([а-яёa-zA-Z0-9+#.,/\s-]{2,60})", re.IGNORECASE),
     "Пользователь", "использует"),
)

_ENTITY_LINK_RE = re.compile(
    r"([А-ЯЁA-Z][а-яёa-zA-Z0-9_.-]{1,40})\s+"
    r"(использует|работает\s+на|содержит|управляет|связан\s+с|зависит\s+от|включает|uses|runs\s+on|depends\s+on)\s+"
    r"([А-ЯЁA-Zа-яёa-z0-9_.-]{2,45})",
    re.IGNORECASE,
)


# The note side of retrieve() is query-independent but used to be recomputed
# for every note on every dialogue turn (measured: 92 ms/call at 500 notes,
# ~70% of it in roots+trigram rebuilds). Cache the pure per-text work; the
# public wrappers below hand out fresh containers so callers may mutate them.


@functools.lru_cache(maxsize=8192)
def _roots_cached(text: str) -> tuple[str, ...]:
    out: list[str] = []
    for w in _words(text):
        if w in _STOP:
            continue
        r = w[:4] if len(w) >= 5 else w
        if r not in out:
            out.append(r)
    return tuple(out)


def _roots(text: str) -> list[str]:
    """Корни слов для поиска (чистая функция, результат кэшируется по тексту).

    Каждый вызов возвращает новый список — вызывающий код может мутировать.
    """
    return list(_roots_cached(str(text or "")))


@functools.lru_cache(maxsize=4096)
def _char_trigrams_cached(text: str) -> tuple[tuple[str, float], ...]:
    norm = re.sub(r"\s+", " ", str(text or "").lower()).strip()
    if len(norm) < 3:
        return ((norm, 1.0),) if norm else ()
    counts: Counter[str] = Counter()
    padded = f" {norm} "
    for i in range(len(padded) - 2):
        g = padded[i:i + 3]
        if g.strip():
            counts[g] += 1
    total = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    return tuple((k, round(v / total, 4)) for k, v in counts.most_common(64))


def _char_trigrams(text: str) -> dict[str, float]:
    """Нормированные char 3-граммы (чистая функция, кэш по тексту).

    Каждый вызов возвращает новый dict — мутировать результат безопасно.
    """
    return dict(_char_trigrams_cached(str(text or "")))


@functools.lru_cache(maxsize=2048)
def _loads_cached(raw: str):
    """json.loads с кэшем по сырому тексту для чанков retrieve().

    Исключения не кэшируются (lru_cache перезапускает функцию), поэтому
    поведение при битом JSON не меняется. Результат делится между вызовами
    и используется в retrieve() только для чтения.
    """
    return json.loads(raw)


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


def _bm25_scores(query_roots: list[str], docs_roots: list[list[str]],
                 k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Локальный BM25 по леммам/основам корпуса без внешних библиотек."""
    n = len(docs_roots)
    if n == 0 or not query_roots:
        return [0.0] * n
    avgdl = sum(len(d) for d in docs_roots) / max(1, n)
    if avgdl <= 0:
        return [0.0] * n
    df: Counter[str] = Counter()
    for d in docs_roots:
        for term in set(d):
            df[term] += 1
    scores = [0.0] * n
    q_terms = list(dict.fromkeys(query_roots))
    for i, doc in enumerate(docs_roots):
        if not doc:
            continue
        tf = Counter(doc)
        dl = len(doc)
        s = 0.0
        for t in q_terms:
            freq = tf.get(t, 0)
            if freq <= 0:
                continue
            df_t = df.get(t, 0)
            idf = math.log((n - df_t + 0.5) / (df_t + 0.5) + 1.0)
            denom = freq + k1 * (1.0 - b + b * dl / avgdl)
            s += idf * (freq * (k1 + 1.0)) / max(1e-9, denom)
        scores[i] = s
    return scores


def _rrf_fuse(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion (RRF) для объединения нескольких ранжирований (индексов)."""
    fused: dict[int, float] = {}
    for rank_list in rankings:
        for pos, idx in enumerate(rank_list):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (k + pos + 1)
    return fused


def _chunk_markdown_with_headers(text: str, max_chunk_chars: int = 1200) -> list[tuple[str, str]]:
    """Иерархическое разбиение Markdown/текста по заголовкам с сохранением таблиц."""
    lines = str(text or "").splitlines()
    stack: list[tuple[int, str]] = []
    sections: list[tuple[str, list[str]]] = []
    cur_buf: list[str] = []
    cur_sec = ""

    def _flush():
        nonlocal cur_buf
        if cur_buf:
            sections.append((cur_sec, cur_buf))
            cur_buf = []

    for ln in lines:
        hm = re.match(r"^(#{1,4})\s+(.+?)\s*$", ln)
        if hm:
            _flush()
            lvl = len(hm.group(1))
            title = hm.group(2).strip()
            stack = [(lv, t) for lv, t in stack if lv < lvl]
            stack.append((lvl, title))
            cur_sec = " > ".join(t for _, t in stack)
            cur_buf.append(ln)
        else:
            cur_buf.append(ln)
    _flush()

    chunks: list[tuple[str, str]] = []
    for sec, sec_lines in sections:
        block = ""
        in_table = False
        for ln in sec_lines:
            is_tbl = ln.lstrip().startswith("|")
            if is_tbl:
                in_table = True
            elif in_table and not ln.strip():
                in_table = False
            cand = (block + "\n" + ln) if block else ln
            if len(cand) > max_chunk_chars and not in_table and block.strip():
                chunks.append((sec, block.strip()))
                block = ln
            else:
                block = cand
        if block.strip():
            chunks.append((sec, block.strip()))
    return chunks


def _extract_document_blocks(file_path: str) -> list[tuple[str, str]]:
    """Извлечь чанки [(section_path, text)] из .md, .txt, .docx, .pdf (включая таблицы)."""
    from pathlib import Path
    p = Path(file_path)
    if not p.is_file():
        return []
    ext = p.suffix.lower()

    if ext in (".txt", ".md", ".markdown", ".rst", ".csv", ".json", ".py", ".log"):
        raw = p.read_text(encoding="utf-8", errors="replace")
        return _chunk_markdown_with_headers(raw)

    if ext == ".docx":
        try:
            import docx  # type: ignore
            doc = docx.Document(str(p))
            md_lines: list[str] = []
            # Обход параграфов и таблиц в порядке документа через body XML
            para_map = {id(par._element): par for par in doc.paragraphs}
            tbl_map = {id(tbl._element): tbl for tbl in doc.tables}
            for child in doc.element.body:
                cid = id(child)
                if cid in para_map:
                    par = para_map[cid]
                    txt = (par.text or "").strip()
                    if not txt:
                        continue
                    sname = str(getattr(par.style, "name", "") or "")
                    if sname.lower().startswith("heading"):
                        m = re.search(r"(\d+)", sname)
                        lvl = min(4, int(m.group(1))) if m else 1
                        md_lines.append("#" * lvl + " " + txt)
                    else:
                        md_lines.append(txt)
                elif cid in tbl_map:
                    tbl = tbl_map[cid]
                    rows_md: list[str] = []
                    for r_i, row in enumerate(tbl.rows):
                        cells = [re.sub(r"\s+", " ", (c.text or "").strip()).replace("|", "/") for c in row.cells]
                        rows_md.append("| " + " | ".join(cells) + " |")
                        if r_i == 0 and cells:
                            rows_md.append("| " + " | ".join("---" for _ in cells) + " |")
                    if rows_md:
                        md_lines.append("")
                        md_lines.extend(rows_md)
                        md_lines.append("")
            return _chunk_markdown_with_headers("\n".join(md_lines))
        except Exception:
            # Фолбэк без python-docx: XML-текст word/document.xml
            try:
                import xml.etree.ElementTree as ET
                import zipfile
                with zipfile.ZipFile(str(p), "r") as zf:
                    xml_bytes = zf.read("word/document.xml")
                root = ET.fromstring(xml_bytes)
                texts = [el.text for el in root.iter() if el.text and el.tag.endswith("}t")]
                return _chunk_markdown_with_headers(" ".join(texts))
            except Exception:
                return []

    if ext == ".pdf":
        md_pages: list[str] = []
        # 1. pdfplumber умеет и текст, и таблицы
        try:
            import pdfplumber  # type: ignore
            with pdfplumber.open(str(p)) as pdf:
                for idx, page in enumerate(pdf.pages[:80], 1):
                    md_pages.append(f"## Страница {idx}")
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        md_pages.append(txt)
                    for tbl in page.extract_tables() or []:
                        for r_i, row in enumerate(tbl):
                            cells = [re.sub(r"\s+", " ", str(c or "").strip()).replace("|", "/") for c in row]
                            md_pages.append("| " + " | ".join(cells) + " |")
                            if r_i == 0 and cells:
                                md_pages.append("| " + " | ".join("---" for _ in cells) + " |")
            return _chunk_markdown_with_headers("\n".join(md_pages))
        except Exception:
            pass
        # 2. pypdf / fitz
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(p))
                for idx, page in enumerate(reader.pages[:80], 1):
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        md_pages.append(f"## Страница {idx}\n{txt}")
                if md_pages:
                    return _chunk_markdown_with_headers("\n".join(md_pages))
            except Exception:
                pass
        try:
            import fitz  # type: ignore
            doc = fitz.open(str(p))
            for idx, page in enumerate(doc[:80]):
                txt = (page.get_text() or "").strip()
                if txt:
                    md_pages.append(f"## Страница {idx + 1}\n{txt}")
            if md_pages:
                return _chunk_markdown_with_headers("\n".join(md_pages))
        except Exception:
            pass
    return []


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
    """Слой семантической памяти и Graph RAG поверх KnowledgeStore."""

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
                    doc_section TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'диалог',
                    created REAL NOT NULL
                )
            """)
            # Безопасная миграция для старых баз без doc_section
            cols = {
                r[1] for r in self.store._conn.execute("PRAGMA table_info(semantic_chunks)").fetchall()
            }
            if "doc_section" not in cols:
                self.store._conn.execute(
                    "ALTER TABLE semantic_chunks ADD COLUMN doc_section TEXT NOT NULL DEFAULT ''"
                )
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

    def index_note(self, note_id: int, text: str, source: str = "заметка",
                   doc_section: str = "") -> int:
        """Индексировать заметку/чанк в семантический индекс."""
        clean = str(text or "").strip()[:2000]
        if not clean:
            return 0
        roots = _roots(clean)
        trigrams = _char_trigrams(clean)
        emb = self._compute_embedding(clean)
        sec = str(doc_section or "").strip()[:240]
        with self.store._lock:
            row = self.store._conn.execute(
                "SELECT id FROM semantic_chunks WHERE profile = ? AND note_id = ? AND text = ?",
                (self.profile, int(note_id), clean),
            ).fetchone()
            if row:
                return int(row[0])
            cur = self.store._conn.execute(
                "INSERT INTO semantic_chunks "
                "(profile, note_id, text, roots_json, trigrams_json, embedding_json, doc_section, source, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    self.profile,
                    int(note_id),
                    clean,
                    json.dumps(roots, ensure_ascii=False),
                    json.dumps(trigrams, ensure_ascii=False),
                    json.dumps(emb),
                    sec,
                    str(source)[:64],
                    time.time(),
                ),
            )
            self.store._conn.commit()
            return int(cur.lastrowid or 0)

    def ingest_document(self, path: str, source: str = "", topic: str | None = None) -> dict:
        """DeepDoc / RAGFlow: разбор документа (.md/.txt/.docx/.pdf с таблицами и заголовками)."""
        from pathlib import Path
        p = Path(path)
        blocks = _extract_document_blocks(str(p))
        if not blocks:
            return {"status": "empty", "chunks": 0, "triplets": 0, "file": p.name}
        src_name = str(source or f"doc:{p.name}")[:64]
        top_name = topic or guess_topic(blocks[0][1])
        chunks_added = 0
        triplets_added = 0
        for sec, body in blocks:
            prefix = f"[{p.name}" + (f" · {sec}" if sec else "") + "] "
            chunk_txt = (prefix + body)[:2000]
            nid = self.store.remember(
                chunk_txt,
                topic=top_name,
                kind="факт",
                importance=1,
                source=src_name,
                profile=self.profile,
            )
            if self.index_note(nid, chunk_txt, source=src_name, doc_section=sec):
                chunks_added += 1
            for s, rel, d in extract_knowledge_triplets(body):
                if self.store.graph_link(s, d, rel):
                    triplets_added += 1
        return {
            "status": "ok",
            "file": p.name,
            "chunks": chunks_added,
            "triplets": triplets_added,
        }

    def cognify(self, text: str, source: str = "диалог",
                topic: str | None = None, importance: int = 1,
                store_note: bool = True, note_id: int | None = None) -> dict:
        """Пайплайн индексации: текст → заметка + граф-триплеты + семантический индекс."""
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
        chunk_by_note: dict[int, list[tuple[str, list[str], dict[str, float], list[float], str]]] = {}
        orphan_chunks: list[dict] = []
        with self.store._lock:
            c_rows = self.store._conn.execute(
                "SELECT note_id, text, roots_json, trigrams_json, embedding_json, doc_section "
                "FROM semantic_chunks WHERE profile = ? ORDER BY id DESC LIMIT 1000",
                (self.profile,),
            ).fetchall()
        for nid, ctext, rj, tj, ej, sec in c_rows:
            try:
                c_roots = _loads_cached(rj or "[]")
            except Exception:
                c_roots = []
            try:
                c_tri = _loads_cached(tj or "{}")
            except Exception:
                c_tri = {}
            try:
                c_emb = _loads_cached(ej or "[]")
            except Exception:
                c_emb = []
            nid_int = int(nid or 0)
            if nid_int > 0:
                chunk_by_note.setdefault(nid_int, []).append((ctext, c_roots, c_tri, c_emb, str(sec or "")))
            else:
                orphan_chunks.append({"text": ctext, "roots": c_roots, "tri": c_tri, "emb": c_emb, "section": str(sec or "")})

        # Строим единый список кандидатов и считаем BM25 + RRF (BM25 ⊕ trigram ⊕ vector)
        candidates: list[dict] = []
        docs_roots: list[list[str]] = []
        for n in notes:
            nid = int(n["id"])
            hay = f"{n['topic']} {n['content']}"
            n_roots_list = _roots(hay)
            n_roots = set(n_roots_list)
            exact_hits = len(set(q_roots) & n_roots) if q_roots else 0
            syn_hits = len((q_expanded - set(q_roots)) & n_roots) if q_roots else 0
            tri_sim = _cosine_dict(q_tri, _char_trigrams(hay))
            vec_sim = 0.0
            for _ct, _cr, c_tri, c_emb, _sec in chunk_by_note.get(nid, []):
                tri_sim = max(tri_sim, _cosine_dict(q_tri, c_tri))
                if q_emb and c_emb:
                    vec_sim = max(vec_sim, _cosine_vec(q_emb, c_emb))
            docs_roots.append(n_roots_list)
            candidates.append({
                "note": n, "exact": exact_hits, "syn": syn_hits,
                "tri": tri_sim, "vec": vec_sim, "ts": float(n.get("updated", 0.0)),
                "imp": float(n.get("importance", 1)),
            })

        for oc in orphan_chunks:
            oc_roots = set(oc["roots"])
            exact_hits = len(set(q_roots) & oc_roots) if q_roots else 0
            syn_hits = len((q_expanded - set(q_roots)) & oc_roots) if q_roots else 0
            tri_sim = _cosine_dict(q_tri, oc["tri"])
            vec_sim = _cosine_vec(q_emb, oc["emb"]) if (q_emb and oc["emb"]) else 0.0
            docs_roots.append(list(oc["roots"]))
            candidates.append({
                "note": {
                    "id": 0, "topic": guess_topic(oc["text"]),
                    "content": oc["text"], "kind": "факт", "importance": 1,
                    "doc_section": oc.get("section", ""),
                },
                "exact": exact_hits, "syn": syn_hits,
                "tri": tri_sim, "vec": vec_sim, "ts": 0.0, "imp": 1.0,
            })

        bm25 = _bm25_scores(list(q_expanded) or q_roots, docs_roots)
        bm25_rank = sorted([i for i, b in enumerate(bm25) if b > 0], key=lambda i: bm25[i], reverse=True)
        tri_rank = sorted([i for i, c in enumerate(candidates) if c["tri"] > 0.05], key=lambda i: candidates[i]["tri"], reverse=True)
        vec_rank = sorted([i for i, c in enumerate(candidates) if c["vec"] > 0.1], key=lambda i: candidates[i]["vec"], reverse=True)
        rrf_scores = _rrf_fuse([r for r in (bm25_rank, tri_rank, vec_rank) if r])

        scored_notes: list[tuple[float, float, dict]] = []
        for idx, c in enumerate(candidates):
            b_sc = bm25[idx] if idx < len(bm25) else 0.0
            rrf_sc = rrf_scores.get(idx, 0.0)
            score = (
                c["exact"] * 1.4
                + c["syn"] * 0.7
                + c["tri"] * 1.2
                + c["vec"] * 2.0
                + min(1.5, b_sc * 0.45)
                + rrf_sc * 20.0
            )
            if c["exact"] > 0 or c["syn"] > 0 or c["tri"] >= 0.24 or c["vec"] >= 0.45 or b_sc >= 0.8:
                score += c["imp"] * 0.1
                scored_notes.append((score, c["ts"], c["note"]))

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
