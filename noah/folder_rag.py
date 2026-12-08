"""Локальный RAG по папкам и документам (PDF, DOCX, MD, TXT, код) — clean-room.

Индексирует целые папки локально в SQLite (``data/folder_rag.db``):
  • инкрементальное обновление: пропускает файлы с неизменным mtime/size
    и удаляет исчезнувшие с диска;
  • чанки с точными номерами строк (``line_start..line_end``) и путём к файлу;
  • поддержка кода (Python/JS/TS/JSON/YAML/C++), Markdown, TXT, DOCX и PDF;
  • гибридный поиск (BM25 + char 3-gram + токенные совпадения кода) с готовыми
    цитатами для ответов Ноя.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

DEFAULT_RAG_EXTENSIONS = frozenset({
    ".md", ".txt", ".rst", ".log", ".csv", ".json", ".yaml", ".yml", ".toml",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".sql",
    ".c", ".cpp", ".h", ".hpp", ".rs", ".go", ".java",
    ".docx", ".pdf",
})

_SKIP_DIRS = frozenset({
    ".git", ".svn", ".hg", "node_modules", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", "target",
    ".next", ".nuxt", "coverage", ".idea", ".vs",
})

_TOKEN_RE = re.compile(r"[a-zа-яё0-9_]{2,}", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    raw = _TOKEN_RE.findall(str(text or ""))
    out: list[str] = []
    for tok in raw:
        t_low = tok.lower()
        out.append(t_low)
        if "_" in t_low:
            for part in t_low.split("_"):
                if len(part) >= 2:
                    out.append(part)
    return out


def _trigrams(text: str) -> dict[str, float]:
    s = re.sub(r"\s+", " ", str(text or "").lower()).strip()
    if len(s) < 3:
        return {s: 1.0} if s else {}
    cnt: Counter[str] = Counter()
    pad = f" {s} "
    for i in range(len(pad) - 2):
        g = pad[i:i + 3]
        if g.strip():
            cnt[g] += 1
    norm = math.sqrt(sum(v * v for v in cnt.values())) or 1.0
    return {k: round(v / norm, 4) for k, v in cnt.most_common(64)}


def _cos_dict(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def extract_file_chunks(
    file_path: str | Path,
    *,
    max_chunk_chars: int = 1000,
    max_lines_per_chunk: int = 38,
) -> list[dict[str, Any]]:
    """Извлечь текстовые чанки с номерами строк из файла поддерживаемого формата."""
    p = Path(file_path)
    if not p.is_file():
        return []
    ext = p.suffix.lower()

    lines_with_nums: list[tuple[int, str]] = []

    if ext == ".docx":
        try:
            import docx  # type: ignore
            doc = docx.Document(str(p))
            for idx, para in enumerate(doc.paragraphs, start=1):
                t = (para.text or "").strip()
                if t:
                    lines_with_nums.append((idx, t))
            for tbl in doc.tables:
                for row in tbl.rows:
                    cells = [re.sub(r"\s+", " ", (c.text or "").strip()) for c in row.cells]
                    row_txt = " | ".join(c for c in cells if c)
                    if row_txt:
                        lines_with_nums.append((len(lines_with_nums) + 1, row_txt))
        except Exception:
            return []
    elif ext == ".pdf":
        text_pages: list[str] = []
        try:
            import fitz  # type: ignore
            doc = fitz.open(str(p))
            for pg in doc:
                text_pages.append(pg.get_text("text") or "")
        except Exception:
            try:
                from pypdf import PdfReader  # type: ignore
                reader = PdfReader(str(p))
                for pg in reader.pages:
                    text_pages.append(pg.extract_text() or "")
            except Exception:
                return []
        line_no = 1
        for page_txt in text_pages:
            for ln in page_txt.splitlines():
                lines_with_nums.append((line_no, ln))
                line_no += 1
    else:
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return []
        for idx, ln in enumerate(raw.splitlines(), start=1):
            lines_with_nums.append((idx, ln))

    if not lines_with_nums:
        return []

    chunks: list[dict[str, Any]] = []
    buf: list[str] = []
    start_line = lines_with_nums[0][0]
    end_line = start_line
    cur_chars = 0

    def _flush() -> None:
        nonlocal buf, cur_chars
        body = "\n".join(buf).strip()
        if len(body) >= 12:
            chunks.append({
                "line_start": start_line,
                "line_end": end_line,
                "text": body[:max_chunk_chars * 2],
            })
        buf = []
        cur_chars = 0

    for lnum, ln in lines_with_nums:
        if not buf:
            start_line = lnum
        buf.append(ln)
        end_line = lnum
        cur_chars += len(ln) + 1
        if cur_chars >= max_chunk_chars or len(buf) >= max_lines_per_chunk:
            _flush()
    _flush()
    return chunks


class FolderRAGStore:
    """Локальный инкрементальный RAG по папкам на базе SQLite."""

    def __init__(self, db_path: str | Path) -> None:
        self._path = Path(db_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_folders (
                    folder TEXT PRIMARY KEY,
                    added_ts REAL NOT NULL,
                    last_sync_ts REAL NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_files (
                    path TEXT PRIMARY KEY,
                    folder TEXT NOT NULL,
                    mtime REAL NOT NULL,
                    size INTEGER NOT NULL,
                    updated_ts REAL NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    folder TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    line_start INTEGER NOT NULL,
                    line_end INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    tokens_json TEXT NOT NULL,
                    trigrams_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_rag_chunks_folder ON rag_chunks(folder)"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def list_folders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT f.folder, f.added_ts, f.last_sync_ts, "
                "(SELECT COUNT(*) FROM rag_files rf WHERE rf.folder = f.folder), "
                "(SELECT COUNT(*) FROM rag_chunks rc WHERE rc.folder = f.folder) "
                "FROM rag_folders f ORDER BY f.added_ts DESC"
            ).fetchall()
        return [
            {
                "folder": r[0],
                "added_ts": float(r[1]),
                "last_sync_ts": float(r[2]),
                "files": int(r[3] or 0),
                "chunks": int(r[4] or 0),
            }
            for r in rows
        ]

    def stats(self) -> dict[str, int]:
        with self._lock:
            f_cnt = self._conn.execute("SELECT COUNT(*) FROM rag_folders").fetchone()[0]
            file_cnt = self._conn.execute("SELECT COUNT(*) FROM rag_files").fetchone()[0]
            ch_cnt = self._conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0]
        return {"folders": int(f_cnt), "files": int(file_cnt), "chunks": int(ch_cnt)}

    def remove_folder(self, folder_path: str | Path) -> bool:
        norm = str(Path(folder_path).resolve())
        with self._lock:
            self._conn.execute("DELETE FROM rag_chunks WHERE folder = ?", (norm,))
            self._conn.execute("DELETE FROM rag_files WHERE folder = ?", (norm,))
            cur = self._conn.execute("DELETE FROM rag_folders WHERE folder = ?", (norm,))
            self._conn.commit()
            return (cur.rowcount or 0) > 0

    def index_folder(
        self,
        folder_path: str | Path,
        *,
        extensions: set[str] | frozenset[str] = DEFAULT_RAG_EXTENSIONS,
        max_files: int = 1200,
        max_file_bytes: int = 2_500_000,
    ) -> dict[str, Any]:
        """Индексировать или инкрементально обновить папку в локальном RAG."""
        root = Path(folder_path).resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"Папка не найдена: {folder_path}"}

        norm_folder = str(root)
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO rag_folders (folder, added_ts, last_sync_ts) VALUES (?, ?, ?)",
                (norm_folder, now, now),
            )
            existing_rows = self._conn.execute(
                "SELECT path, mtime, size FROM rag_files WHERE folder = ?",
                (norm_folder,),
            ).fetchall()
            self._conn.commit()

        existing = {str(r[0]): (float(r[1]), int(r[2])) for r in existing_rows}
        disk_files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(norm_folder):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".git")]
            for fname in filenames:
                fp = Path(dirpath) / fname
                if fp.suffix.lower() not in extensions:
                    continue
                disk_files.append(fp)
                if len(disk_files) >= max_files:
                    break
            if len(disk_files) >= max_files:
                break

        disk_paths = {str(fp) for fp in disk_files}
        removed_paths = [p for p in existing if p not in disk_paths]
        indexed = 0
        skipped = 0
        chunks_added = 0

        if removed_paths:
            with self._lock:
                for rp in removed_paths:
                    self._conn.execute("DELETE FROM rag_chunks WHERE file_path = ?", (rp,))
                    self._conn.execute("DELETE FROM rag_files WHERE path = ?", (rp,))
                self._conn.commit()

        for fp in disk_files:
            sp = str(fp)
            try:
                st = fp.stat()
            except OSError:
                continue
            if st.st_size <= 0 or st.st_size > max_file_bytes:
                skipped += 1
                continue
            prev = existing.get(sp)
            if prev and abs(prev[0] - float(st.st_mtime)) < 1e-4 and prev[1] == int(st.st_size):
                skipped += 1
                continue

            chunks = extract_file_chunks(fp)
            with self._lock:
                self._conn.execute("DELETE FROM rag_chunks WHERE file_path = ?", (sp,))
                self._conn.execute(
                    "INSERT OR REPLACE INTO rag_files (path, folder, mtime, size, updated_ts) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (sp, norm_folder, float(st.st_mtime), int(st.st_size), now),
                )
                for ch in chunks:
                    toks = _tokenize(f"{fp.name} {ch['text']}")
                    tri = _trigrams(ch["text"])
                    self._conn.execute(
                        "INSERT INTO rag_chunks "
                        "(folder, file_path, line_start, line_end, text, tokens_json, trigrams_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            norm_folder,
                            sp,
                            int(ch["line_start"]),
                            int(ch["line_end"]),
                            ch["text"],
                            json.dumps(toks, ensure_ascii=False),
                            json.dumps(tri, ensure_ascii=False),
                        ),
                    )
                    chunks_added += 1
                self._conn.commit()
            indexed += 1

        with self._lock:
            self._conn.execute(
                "UPDATE rag_folders SET last_sync_ts = ? WHERE folder = ?",
                (now, norm_folder),
            )
            self._conn.commit()

        return {
            "ok": True,
            "folder": norm_folder,
            "indexed_files": indexed,
            "skipped_unchanged": skipped,
            "removed_files": len(removed_paths),
            "chunks_added": chunks_added,
            "stats": self.stats(),
        }

    def sync_all(self) -> list[dict[str, Any]]:
        results = []
        for f in self.list_folders():
            results.append(self.index_folder(f["folder"]))
        return results

    def query(
        self,
        q: str,
        *,
        top_k: int = 6,
        folder_filter: str = "",
    ) -> dict[str, Any]:
        """Гибридный поиск по чанкам (BM25 + 3-gram) с цитированием пути и номеров строк."""
        query_str = str(q or "").strip()
        if not query_str:
            return {"query": "", "hits": [], "context": ""}

        q_toks = _tokenize(query_str)
        q_tri = _trigrams(query_str)

        with self._lock:
            if folder_filter.strip():
                ff = str(Path(folder_filter.strip()).resolve())
                rows = self._conn.execute(
                    "SELECT folder, file_path, line_start, line_end, text, tokens_json, trigrams_json "
                    "FROM rag_chunks WHERE folder = ? LIMIT 6000",
                    (ff,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT folder, file_path, line_start, line_end, text, tokens_json, trigrams_json "
                    "FROM rag_chunks LIMIT 6000"
                ).fetchall()

        if not rows:
            return {"query": query_str, "hits": [], "context": ""}

        docs_toks: list[list[str]] = []
        parsed: list[tuple[str, str, int, int, str, Counter[str], dict[str, float]]] = []
        df: Counter[str] = Counter()
        total_len = 0

        for folder, fp, ls, le, txt, tj, trij in rows:
            try:
                toks = json.loads(tj or "[]")
            except Exception:
                toks = []
            try:
                tri = json.loads(trij or "{}")
            except Exception:
                tri = {}
            tf = Counter(toks)
            for t in tf:
                df[t] += 1
            docs_toks.append(toks)
            total_len += len(toks)
            parsed.append((folder, fp, int(ls), int(le), txt, tf, tri))

        n_docs = len(parsed)
        avgdl = max(1.0, total_len / max(1, n_docs))
        k1, b = 1.4, 0.72
        q_low = query_str.lower()
        scored: list[tuple[float, dict[str, Any]]] = []

        for idx, (folder, fp, ls, le, txt, tf, tri) in enumerate(parsed):
            dl = max(1, len(docs_toks[idx]))
            bm25 = 0.0
            for qt in q_toks:
                freq = tf.get(qt, 0)
                if freq <= 0:
                    continue
                df_t = df.get(qt, 0)
                idf = math.log((n_docs - df_t + 0.5) / (df_t + 0.5) + 1.0)
                bm25 += idf * (freq * (k1 + 1.0)) / max(1e-9, freq + k1 * (1.0 - b + b * dl / avgdl))
            tri_sim = _cos_dict(q_tri, tri)
            exact_phrase = 2.0 if (len(q_low) >= 4 and q_low in txt.lower()) else 0.0
            score = bm25 + tri_sim * 1.6 + exact_phrase
            if score >= 0.42:
                excerpt = txt if len(txt) <= 420 else txt[:420].rstrip() + "…"
                scored.append((
                    score,
                    {
                        "score": round(score, 3),
                        "folder": folder,
                        "file_path": fp,
                        "file_name": Path(fp).name,
                        "line_start": ls,
                        "line_end": le,
                        "citation": f"{Path(fp).name}:{ls}-{le}",
                        "excerpt": excerpt,
                    },
                ))

        scored.sort(key=lambda item: item[0], reverse=True)
        hits = [item[1] for item in scored[:max(1, int(top_k))]]
        ctx_lines = [
            f"[{h['citation']} · {h['file_path']}]\n{h['excerpt']}"
            for h in hits
        ]
        return {
            "query": query_str,
            "hits": hits,
            "context": "\n\n".join(ctx_lines),
        }
