"""Файловый индекс Ной (v0.9.0 «Проводник») — мгновенный поиск файлов.

Зачем: раньше «найди файл отчёт» уходил локальному мозгу, который перебирал
диск или выдумывал пути. Теперь Ной строит ИНДЕКС папок в фоне (полностью
локально) и отвечает за миллисекунды — локальный мозг не тратит ни секунды
и не нагружает систему (хозяин просил «не нагружая»).

Как строится без нагрузки:
  • фоновый поток-демон, os.scandir и небольшие паузы между каталогами;
  • известные «тяжёлые» папки пропускаем (Windows, AppData, node_modules…);
  • index_max_files ограничивает число сохранённых записей (0 по умолчанию — без потолка);
  • повторное сканирование — только новые/изменившиеся пути (mtime);
  • при запуске индекс читается из data/fileindex.db — мгновенный старт.

v0.9.2 «Внимательный Ной» — поиск понимает хозяина с полуслова:
  • транслитерация: «кира» найдёт Kira.exe и наоборот;
  • неправильная раскладка: «ribf» → «кира», «кира» → «ribf»;
  • хвосты слов: «договоры», «договора» → «договор»;
  • опечатки: нечёткое сравнение (difflib) по всему индексу;
  • если совсем ничего — ядро может подключить мозг (files.smart_search).
"""
from collections import Counter
from dataclasses import dataclass
import difflib
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

def _windows_local_drives() -> list[Path]:
    """Все локальные/съёмные логические диски Windows (C:\\, D:\\, E:\\…)."""
    drives: list[Path] = []
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        mask = int(k32.GetLogicalDrives())
        for idx in range(26):
            if not (mask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            root = f"{letter}:\\"
            dtype = int(k32.GetDriveTypeW(root))
            # 2 = DRIVE_REMOVABLE, 3 = DRIVE_FIXED (пропускаем CD-ROM/сетевые)
            if dtype in (2, 3):
                drives.append(Path(root))
        if drives:
            return drives
    except Exception:
        pass
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        p = Path(f"{letter}:\\")
        try:
            if p.exists():
                drives.append(p)
        except OSError:
            continue
    return drives


# Папки, которые сканируем по умолчанию (если не заданы index_roots)
def default_roots() -> list[Path]:
    if sys.platform != "win32":
        home = Path(os.environ.get("HOME") or str(Path.home()))
        roots = [
            home / "Desktop", home / "Downloads", home / "Documents",
            home / "Pictures", home / "Videos", home / "Music",
            home / "Projects",
            home,
            home / ".local" / "share" / "applications",
            Path("/usr/share/applications"),
        ]
        # На случай русских XDG-директорий в Ubuntu/Debian добавим их, если существуют
        for ru_dir in ("Рабочий стол", "Загрузки", "Документы", "Изображения", "Видео", "Музыка"):
            p = home / ru_dir
            if p.exists():
                roots.append(p)
        uniq: list[Path] = []
        for r in roots:
            if str(r) and r != Path(".") and r not in uniq:
                uniq.append(r)
        return uniq
    home = Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or ".")
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    la = os.environ.get("LOCALAPPDATA", "")
    roots = [
        home / "Desktop", home / "Downloads", home / "Documents",
        home / "Pictures", home / "Videos", home / "Music",
        home,
    ]
    if la:
        roots.append(Path(la) / "Programs")
    roots.extend([
        Path(pf) / "Steam" / "steamapps" / "common",
        Path(pf86) / "Steam" / "steamapps" / "common",
    ])
    roots.extend(_windows_local_drives())
    uniq_w: list[Path] = []
    for r in roots:
        if str(r) and r != Path(".") and r not in uniq_w:
            uniq_w.append(r)
    return uniq_w

# глубина рекурсии по умолчанию — не уходить в бесконечные деревья
DEFAULT_DEPTH = 16
MAX_DEPTH = 32
SCAN_PAUSE_S = 0.08
# Amortize SQLite/FTS commits while bounding per-flush memory and lock time.
_INDEX_WRITE_BATCH_ROWS = 1_000
RESCHEDULE_S = 1800.0        # полная «перепроверка» раз в 30 минут
DEFAULT_MAX_FILES = 0        # 0 = без искусственного ограничения (полный индекс ПК)
_FUZZY_NATIVE_BATCH_ROWS = 2048  # Bound temporary UTF-8 and ctypes buffers.
_FUZZY_NATIVE_INITIAL_BATCH_MAX_ROWS = 64  # Preserve early exit for dense matches.


_normalize_lower_native = None
_normalize_lower_loaded = False
_swap_layout_native = None
_swap_layout_loaded = False
_ru_to_lat_native = None
_ru_to_lat_loaded = False
_lat_to_ru_native = None
_lat_to_ru_loaded = False
_expand_file_query_native = None
_expand_file_query_loaded = False


def _lower_e(text: str) -> str:
    """Lowercase + ё->е with optional native fast path (safe fallback)."""
    global _normalize_lower_native, _normalize_lower_loaded
    s = str(text or "")
    if not _normalize_lower_loaded:
        _normalize_lower_loaded = True
        try:
            from noah.native_core import normalize_lower_native as _fn
            _normalize_lower_native = _fn
        except Exception:
            _normalize_lower_native = None
    fn = _normalize_lower_native
    if fn is not None:
        try:
            out = fn(s)
            if out is not None:
                return out
        except Exception:
            _normalize_lower_native = None
    return s.lower().replace("ё", "е")


def _prepare_index_rows(
    names: list[str], dirs: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """Batch (name_low, ext, dir_low) for index writes — the parity contract.

    ``name_low == name.lower().replace("ё", "е")``,
    ``ext == os.path.splitext(name)[1][:12]``, ``dir_low == dir.lower()``.
    Batched at flush time so the scandir loop stays I/O-focused.

    Deliberately pure Python: a ctypes batch transfer of this operation was
    built and measured (2026-12, 50k rows) and lost to the builtins —
    native 1.95 us/row vs Python 1.09 us/row, first scan 332 ms vs 320 ms
    on 8448 files. The C-boundary tax (join+encode of the input blob and
    decode+split of three result blobs, ~150k string allocations) exceeds
    the compute saved by C++. Do not re-transfer without a new measurement
    that accounts for that marshalling floor.
    """
    if len(names) != len(dirs):
        raise ValueError("prepare_index_rows: names/dirs length mismatch")
    return (
        [name.lower().replace("ё", "е") for name in names],
        [os.path.splitext(name)[1][:12] for name in names],
        [d.lower() for d in dirs],
    )


def _path_is_within(path: str | Path, root: str | Path) -> bool:
    """Return whether path is lexically beneath root, without touching the filesystem."""
    try:
        root_abs = os.path.normcase(os.path.abspath(os.fspath(root)))
        path_abs = os.path.normcase(os.path.abspath(os.fspath(path)))
        return os.path.commonpath((root_abs, path_abs)) == root_abs
    except (OSError, ValueError):
        return False


# ================================================================ v0.9.2: умный запрос
# Транслитерация (кириллица ↔ латиница) — «кира» найдёт Kira.exe
_RU2LAT = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
           "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
           "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
           "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
           "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"}
_LAT2RU = {}
for _ru, _lat in _RU2LAT.items():
    if len(_lat) == 1 and _lat not in _LAT2RU:
        _LAT2RU[_lat] = _ru
_LAT2RU.update({"w": "в", "x": "кс", "q": "к", "j": "й", "c": "с", "h": "х"})
# обратные сочетания: sh→ш, ch→ч, zh→ж, sch→щ, ts→ц, ya→я, yu→ю, y→ы/й
_LAT_DIGRAPHS = [("sch", "щ"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"),
                 ("ts", "ц"), ("ya", "я"), ("yu", "ю"), ("yo", "ё"), ("kh", "х"),
                 ("ja", "я"), ("ju", "ю")]

# Раскладка ЙЦУКЕН ↔ QWERTY — «ribf» → «кира», «кира» → «ribf»
_LAYOUT_RU = "йцукенгшщзхъфывапролджэячсмитьбюё"
_LAYOUT_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`"
_LAYOUT_EN2RU = dict(zip(_LAYOUT_EN, _LAYOUT_RU))
_LAYOUT_RU2EN = {v: k for k, v in _LAYOUT_EN2RU.items()}

# русские окончания, которые можно отрезать: «договоры» → «договор»
_RU_TAILS = ("ами", "ями", "ов", "ев", "ей", "ам", "ям", "ах", "ях", "ую", "юю",
             "ого", "его", "ому", "ему", "ые", "ие", "ая", "яя", "ой", "ий",
             "ым", "им", "ом", "ем", "у", "ю", "а", "я", "ы", "и", "е", "ь")


def _swap_layout_py(s: str) -> str:
    out = []
    for ch in s.lower():
        if ch in _LAYOUT_RU2EN:
            out.append(_LAYOUT_RU2EN[ch])
        elif ch in _LAYOUT_EN2RU:
            out.append(_LAYOUT_EN2RU[ch])
        else:
            out.append(ch)
    return "".join(out)


def _ru_to_lat_py(s: str) -> str:
    return "".join(_RU2LAT.get(ch, ch) for ch in s.lower())


def _lat_to_ru_py(s: str) -> str:
    out, i = [], 0
    low = s.lower()
    while i < len(low):
        for dig, ru in _LAT_DIGRAPHS:
            if low.startswith(dig, i):
                out.append(ru)
                i += len(dig)
                break
        else:
            out.append(_LAT2RU.get(low[i], low[i]))
            i += 1
    return "".join(out)


def _swap_layout(s: str) -> str:
    global _swap_layout_native, _swap_layout_loaded
    raw = str(s or "")
    if not _swap_layout_loaded:
        _swap_layout_loaded = True
        try:
            from noah.native_core import swap_layout_native as _fn
            _swap_layout_native = _fn
        except Exception:
            _swap_layout_native = None
    fn = _swap_layout_native
    if fn is not None:
        try:
            out = fn(raw)
            if out is not None:
                return out
        except Exception:
            _swap_layout_native = None
    return _swap_layout_py(raw)


def _ru_to_lat(s: str) -> str:
    global _ru_to_lat_native, _ru_to_lat_loaded
    raw = str(s or "")
    if not _ru_to_lat_loaded:
        _ru_to_lat_loaded = True
        try:
            from noah.native_core import ru_to_lat_native as _fn
            _ru_to_lat_native = _fn
        except Exception:
            _ru_to_lat_native = None
    fn = _ru_to_lat_native
    if fn is not None:
        try:
            out = fn(raw)
            if out is not None:
                return out
        except Exception:
            _ru_to_lat_native = None
    return _ru_to_lat_py(raw)


def _lat_to_ru(s: str) -> str:
    global _lat_to_ru_native, _lat_to_ru_loaded
    raw = str(s or "")
    if not _lat_to_ru_loaded:
        _lat_to_ru_loaded = True
        try:
            from noah.native_core import lat_to_ru_native as _fn
            _lat_to_ru_native = _fn
        except Exception:
            _lat_to_ru_native = None
    fn = _lat_to_ru_native
    if fn is not None:
        try:
            out = fn(raw)
            if out is not None:
                return out
        except Exception:
            _lat_to_ru_native = None
    return _lat_to_ru_py(raw)


def _stems(word: str) -> list[str]:
    """Хвосты русских слов: «договоры», «договора» → «договор»."""
    w = word.lower()
    out = []
    if len(w) >= 5 and re.search(r"[а-яё]$", w):
        for tail in _RU_TAILS:
            if w.endswith(tail) and len(w) - len(tail) >= 4:
                stem = w[: len(w) - len(tail)]
                if stem not in out:
                    out.append(stem)
    return out


def expand_query_py(query: str) -> list[str]:
    """Все разумные варианты поискового запроса (без дублей, порядок важен).

    Сюда входят: сам запрос, транслит туда-обратно («кира» ↔ «kira»),
    смена раскладки («ribf» → «кира»), обрезанные русские хвосты слов.
    """
    raw = str(query or "").strip().lower().replace("%", "").replace("_", "")
    raw = re.sub(r"\s+", " ", raw)
    if not raw:
        return []
    words = raw.split(" ")
    out: list[str] = [raw.replace("ё", "е")]   # ё→е сразу: «отчёт» = «отчет»

    def add(v: str) -> None:
        v = v.strip().replace("ё", "е")
        if len(v) >= 2 and v not in out and not v.startswith("."):
            out.append(v)

    # 1) транслитерация всего запроса и отдельных слов
    add(_ru_to_lat(raw))
    add(_lat_to_ru(raw))
    if len(words) > 1:
        for w in words:
            add(_ru_to_lat(w))
            add(_lat_to_ru(w))
    # 2) неправильная раскладка (вся строка и по словам)
    sw = _swap_layout(raw)
    if sw != raw:
        add(sw)
        add(_ru_to_lat(sw))     # раскладка + транслит вместе
    for w in words:
        sw_w = _swap_layout(w)
        if sw_w != w:
            add(sw_w)
    # 3) обрезаем русские окончания у последнего слова («договоры» → «договор»)
    for w in list(words):
        for stem in _stems(w):
            add(stem)
            add(_ru_to_lat(stem))
    # 4) множественное число латиницей: kira → kiras редко, зато s-хвост ищем
    first = out[0]
    if len(first) >= 4 and first.isascii() and first.isalpha():
        add(first + "s")
    return [v for v in out if v][:9]


def expand_query(query: str) -> list[str]:
    """Expand file-search query to variants (native fast path with Python fallback)."""
    global _expand_file_query_native, _expand_file_query_loaded
    raw = str(query or "")
    if not _expand_file_query_loaded:
        _expand_file_query_loaded = True
        try:
            from noah.native_core import expand_file_query_native as _fn
            _expand_file_query_native = _fn
        except Exception:
            _expand_file_query_native = None
    fn = _expand_file_query_native
    if fn is not None:
        try:
            out = fn(raw)
            if out is not None:
                return out
        except Exception:
            _expand_file_query_native = None
    return expand_query_py(raw)


def _directory_prefix(normalized_root: str) -> str:
    # Windows treats a bare UNC share as a drive; join(root, "") leaves
    # it unchanged, which would also match sibling shares with that prefix.
    return normalized_root if normalized_root.endswith(os.path.sep) else normalized_root + os.path.sep


@dataclass(frozen=True, slots=True)
class _SearchScope:
    explicit: bool
    roots: tuple[str, ...]
    exact: frozenset[str]
    prefixes: tuple[str, ...]

    @classmethod
    def build(cls, explicit: bool, roots: tuple[str, ...], current: str | None = None):
        allowed = (*roots, current) if current else roots
        return cls(explicit, roots, frozenset(allowed), tuple(_directory_prefix(root) for root in allowed))

    def contains(self, normalized_path: str) -> bool:
        return normalized_path in self.exact or normalized_path.startswith(self.prefixes)


class FileIndex:
    def __init__(self, db_path: str | Path, cfg: dict | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg or {}
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=5.0)
        self._search_scope = self._configured_search_scope()
        self._conn.create_function("in_search_roots", 1, self._in_search_roots)
        self._conn.create_function("in_search_folder", 2, self._in_search_folder)
        try:
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        except Exception:
            pass
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_low TEXT NOT NULL DEFAULT '',
                ext TEXT DEFAULT '',
                dir TEXT DEFAULT '',
                dir_low TEXT NOT NULL DEFAULT '',
                size INTEGER DEFAULT 0,
                mtime REAL DEFAULT 0
            )""")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_files_name ON files(name_low)")
        self._has_fts5 = False
        try:
            self._conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5("
                "path UNINDEXED, name, body, tokenize='unicode61')"
            )
            self._has_fts5 = True
        except Exception:
            self._has_fts5 = False
        self._conn.commit()
        # миграция старых баз (v0.9.0): колонка name_low — SQLite lower()/LIKE
        # не работает с кириллицей, поэтому нижний регистр держим сами
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(files)").fetchall()]
        if "name_low" not in cols:
            self._conn.execute("ALTER TABLE files ADD COLUMN name_low TEXT NOT NULL DEFAULT ''")
            self._conn.commit()
            rows = self._conn.execute("SELECT path, name FROM files").fetchall()
            self._conn.executemany(
                "UPDATE files SET name_low = ? WHERE path = ?",
                [(str(n).lower(), p) for p, n in rows])
            self._conn.commit()
        # миграция v0.9.2: dir_low — поиск по имени ПАПКИ («кира» → всё в Kira/)
        # + нормализация ё→е в name_low: «отчеты» должно находить «Отчёт»
        cols = [r[1] for r in self._conn.execute("PRAGMA table_info(files)").fetchall()]
        if "dir_low" not in cols:
            self._conn.execute("ALTER TABLE files ADD COLUMN dir_low TEXT NOT NULL DEFAULT ''")
            self._conn.commit()
            rows = self._conn.execute("SELECT path, dir FROM files").fetchall()
            self._conn.executemany(
                "UPDATE files SET dir_low = ? WHERE path = ?",
                [(str(d).lower(), p) for p, d in rows])
            self._conn.commit()
            self._conn.execute("UPDATE files SET name_low = REPLACE(name_low, 'ё', 'е')")
            self._conn.commit()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._rescan = threading.Event()
        self._thread: threading.Thread | None = None
        self._scanning_now = False
        self._rebuild_pending = False
        self.scanned = 0
        self.last_scan = 0.0
        self._count = 0                      # живой счётчик — без COUNT(*) на каждый файл
        self._roots_cache: list[Path] = []
        self._exclude = {str(e).strip().lower() for e in
                         (self.cfg.get("index_exclude") or []) if str(e).strip()}
        cfg_max = int(self.cfg.get("index_max_files") or 0)
        # Старые дефолтные лимиты 40000 / 80000 считаем «без потолка» (0)
        self._max_files = 0 if cfg_max in (0, 40000, 80000) else max(0, cfg_max)
        self._depth = max(3, min(32, int(self.cfg.get("index_depth") or DEFAULT_DEPTH)))

    # ------------------------------------------------------------------ API
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if not bool(self.cfg.get("index_enabled", True)):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="noah-fileindex")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._rescan.set()

    def rescan(self, rebuild: bool = False) -> None:
        """Запросить пересканирование (кнопка «Обновить индекс»).

        При rebuild не обнуляем таблицу до окончания прохода — поиск
        продолжает отвечать мгновенно, а пропавшие с диска пути удаляются
        после полного обхода. При ошибке или остановке удаление пропускается;
        для временно недоступного корня его прежние записи сохраняются.
        """
        if rebuild:
            self._rebuild_pending = True
        self._scanning_now = True
        self._rescan.set()
        if not (self._thread and self._thread.is_alive()):
            try:
                self._scan_all(prune=bool(rebuild))
                self.last_scan = time.time()
            except Exception:
                pass
            finally:
                self._scanning_now = False
                self._rebuild_pending = False

    def rebuild(self) -> None:
        """Совместимость: полное перестроение индекса."""
        self.rescan(rebuild=True)

    def status(self) -> dict:
        n = int(getattr(self, "_count", 0) or 0)
        acquired = self._lock.acquire(timeout=0.05)
        if acquired:
            try:
                n = int(self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
                self._count = n
            except Exception:
                pass
            finally:
                self._lock.release()
        idle = getattr(self, "_idle", None)
        scanning = bool(self._scanning_now
                        or (self._thread and self._thread.is_alive()
                            and idle is not None and not idle.is_set()))
        return {
            "name": "index",
            "kind": "index",
            "running": True,  # in-process index object is alive/ready
            "ready": True,
            "files": int(n),
            "scanned_total": self.scanned,
            "last_scan": self.last_scan,
            "roots": [str(r) for r in self._roots_cache],
            "roots_count": len(getattr(self, "_roots_cache", []) or []),
            "fts5": self._has_fts5,
            "scanning": scanning,
            "background_enabled": bool(self.cfg.get("index_enabled", True)),
        }

    def scan_folder(self, folder: str | Path, max_depth: int = 5, limit_files: int = 5000) -> int:
        """Быстро доиндексировать одну открытую в проводнике папку."""
        p = Path(str(folder or "")).expanduser()
        if not str(folder or "").strip() or not p.is_dir():
            return 0
        with self._lock:
            scope = self._search_scope
            if scope.explicit and not self._in_search_roots(str(p)):
                return 0
            if not scope.explicit:
                # In default mode, permit the current folder on demand, but
                # don't silently expose every directory ever scanned.
                self._search_scope = _SearchScope.build(False, scope.roots, self._normalize_search_path(p))
        added = 0
        saved_depth = self._depth
        try:
            def _walk(cur: Path, d: int) -> None:
                nonlocal added
                if added >= limit_files or d > max_depth or self._stop.is_set():
                    return
                try:
                    with os.scandir(cur) as it:
                        for entry in it:
                            if added >= limit_files or self._stop.is_set():
                                return
                            try:
                                is_d = entry.is_dir(follow_symlinks=False)
                                if self._excluded(entry.name, is_dir=is_d):
                                    continue
                                if not is_d and entry.is_file(follow_symlinks=False):
                                    st = entry.stat(follow_symlinks=False)
                                    self._upsert(entry.path, entry.name, st)
                                    added += 1
                                elif is_d and d < max_depth:
                                    _walk(Path(entry.path), d + 1)
                            except OSError:
                                continue
                except OSError:
                    return
            _walk(p, 0)
        finally:
            self._depth = saved_depth
        return added

    def roots(self) -> list[Path]:
        """Папки для индекса: заданные хозяином (Настройки → «Свои папки»)
        заменяют набор по умолчанию — так предсказуемо, что именно в индексе."""
        extra = [Path(str(p)).expanduser() for p in (self.cfg.get("index_roots") or [])]
        if extra:
            uniq: list[Path] = []
            for p in extra:
                if p not in uniq:
                    uniq.append(p)
            return uniq
        return default_roots()

    @staticmethod
    def _normalize_search_path(path: str | Path) -> str:
        raw = str(path)
        return os.path.normcase(os.path.abspath(os.path.expanduser(raw) if raw.startswith("~") else raw))

    def _configured_search_scope(self) -> _SearchScope:
        return _SearchScope.build(bool(self.cfg.get("index_roots")),
                                  tuple(self._normalize_search_path(p) for p in self.roots()))

    def _in_search_roots(self, path: str) -> bool:
        scope = self._search_scope
        return scope.contains(self._normalize_search_path(path))

    def _in_search_folder(self, path: str, root: str) -> bool:
        return self._normalize_search_path(path).startswith(_directory_prefix(root))

    def folder_overlaps_search_roots(self, folder: str | Path) -> bool:
        """Whether explicit configuration can yield any results in this subtree."""
        scope = self._search_scope
        if not scope.explicit:
            return True  # default mode permits on-demand indexing of the current folder
        base = self._normalize_search_path(folder)
        prefix = _directory_prefix(base)
        return scope.contains(base) or any(root.startswith(prefix) for root in scope.roots)

    def reconfigure(self, cfg: dict) -> None:
        """После config.updated — новые корни/исключения; индекс перезапускаем."""
        self.cfg = cfg or {}
        with self._lock:
            self._search_scope = self._configured_search_scope()
        self._exclude = {str(e).strip().lower() for e in (self.cfg.get("index_exclude") or []) if str(e).strip()}
        cfg_max = int(self.cfg.get("index_max_files") or 0)
        self._max_files = 0 if cfg_max in (0, 40000, 80000) else max(0, cfg_max)
        self._depth = max(3, min(32, int(self.cfg.get("index_depth") or DEFAULT_DEPTH)))
        if bool(self.cfg.get("index_enabled", True)):
            self._rescan.set()
            self.start()

    def search(self, query: str, limit: int = 20, *, folder: str | Path | None = None) -> list[dict]:
        """Умный поиск по имени файла (v0.9.2).

        Порядок: точное → начало имени → подстрока → имя папки → нечёткое
        совпадение (опечатки). Понимает транслитерацию («кира» ↔ «kira»),
        неправильную раскладку («ribf» → «кира») и хвосты слов
        («договоры» → «договор»). Ищем по name_low (нижний регистр хранится
        в базе — SQLite LIKE не умеет кириллицу).
        """
        # Apply the optional folder constraint before candidate limits and
        # ranking. It intersects, never replaces, the configured roots.
        if folder is not None and (not str(folder).strip() or not Path(folder).is_absolute()):
            return []
        base = self._normalize_search_path(folder) if folder is not None else None
        folder_filter = " AND in_search_folder(path, ?) " if base is not None else " "
        folder_params = (base,) if base is not None else ()
        variants = expand_query(query)
        if not variants:
            return []
        q_low = variants[0]
        best: dict[str, tuple[int, dict]] = {}

        # Optional native batch scorer (lowercased name_low vs q_low).
        native_name_bonus = None
        native_score_rows = None
        native_score_rows_topk = None
        try:
            from noah import native_core as _nc
            _st = _nc.native_status()
            if _st.get("index_score_search_rows_topk_loaded"):
                native_score_rows_topk = _nc.score_search_rows_topk
            if _st.get("index_score_search_rows_loaded"):
                native_score_rows = _nc.score_search_rows
            if _st.get("index_name_match_bonus_batch_loaded"):
                native_name_bonus = _nc.name_match_bonus_batch
        except Exception:
            native_name_bonus = None
            native_score_rows = None
            native_score_rows_topk = None

        def _row_name_low(row: tuple) -> str:
            # New SQL rows include name_low as 7th column; fuzzy rows may be 6.
            if len(row) >= 7 and isinstance(row[6], str):
                return row[6]
            return _lower_e(row[1])

        def put(rows: list[tuple], base_score: int) -> None:
            if not rows:
                return
            nls = [_row_name_low(r) for r in rows]

            # Fast path: native score+topk returns only best candidates for this batch.
            if native_score_rows_topk is not None and nls:
                try:
                    k = min(len(rows), max(int(limit) * 3, 20))
                    top = native_score_rows_topk(q_low, nls, base_score=base_score, top_k=k)
                    if top is not None:
                        for idx, score in top:
                            if idx < 0 or idx >= len(rows):
                                continue
                            row = rows[idx]
                            path, name, ext, dir_, size, mtime = row[:6]
                            item = {"path": path, "name": name, "ext": ext,
                                    "dir": dir_, "size": size, "mtime": mtime}
                            old = best.get(path)
                            if old is None or int(score) > old[0]:
                                best[path] = (int(score), item)
                        return
                except Exception:
                    pass

            scores: list[int] | None = None
            if native_score_rows is not None and nls:
                try:
                    scores = native_score_rows(q_low, nls, base_score=base_score)
                    if scores is None or len(scores) != len(rows):
                        scores = None
                except Exception:
                    scores = None
            bonuses: list[int] | None = None
            if scores is None and native_name_bonus is not None and nls:
                try:
                    bonuses = native_name_bonus(q_low, nls)
                    if bonuses is None or len(bonuses) != len(rows):
                        bonuses = None
                except Exception:
                    bonuses = None
            for idx, row in enumerate(rows):
                path, name, ext, dir_, size, mtime = row[:6]
                if scores is not None:
                    score = int(scores[idx])
                else:
                    score = base_score
                    bonus = bonuses[idx] if bonuses is not None else None
                    if bonus is None:
                        nl = nls[idx]
                        if nl == q_low:
                            bonus = 40                        # точное совпадение
                        elif nl.startswith(q_low):
                            bonus = 25                        # начало имени
                        elif f" {q_low}" in f" {nl}":
                            bonus = 12                        # начало слова внутри имени
                        else:
                            bonus = 0
                    score += int(bonus)
                item = {"path": path, "name": name, "ext": ext,
                        "dir": dir_, "size": size, "mtime": mtime}
                old = best.get(path)
                if old is None or score > old[0]:
                    best[path] = (score, item)

        with self._lock:
            for v in variants:
                like = f"%{v}%"
                rows = self._conn.execute(
                    "SELECT path, name, ext, dir, size, mtime, name_low FROM files "
                    "WHERE name_low LIKE ? AND in_search_roots(path)" + folder_filter +
                    "ORDER BY (name_low = ?) DESC, (name_low LIKE ?) DESC, size DESC "
                    "LIMIT ?", (like, *folder_params, v, v + "%", int(limit) * 3)).fetchall()
                put(rows, 60)
            if len(best) < int(limit):
                # совпадение по ИМЕНИ ПАПКИ: «кира» → всё, что лежит в Kira/
                for v in variants:
                    rows = self._conn.execute(
                        "SELECT path, name, ext, dir, size, mtime, name_low FROM files "
                        "WHERE dir_low LIKE ? AND in_search_roots(path)" + folder_filter +
                        "ORDER BY size DESC LIMIT ?", (f"%{v}%", *folder_params, int(limit) * 2)).fetchall()
                    put(rows, 35)

        # нечёткий поиск (опечатки): только если прямые варианты дали мало
        if len(best) < max(3, int(limit) // 2) and q_low.isalpha() and len(q_low) >= 3:
            fuzzy = self._fuzzy_scan(q_low, int(limit) * 2) if base is None else self._fuzzy_scan(
                q_low, int(limit) * 2, base=base)
            put(fuzzy, 20)

        ranked = sorted(best.values(), key=lambda p: -p[0])
        return [item for _score, item in ranked if self._in_search_roots(item["path"])
                and (base is None or self._in_search_folder(item["path"], base))][:int(limit)]

    def _fuzzy_scan(self, q_low: str, limit: int, *, base: str | None = None) -> list[tuple]:
        """Нечёткий проход по индексу (difflib). На очень больших индексах
        (>50 тыс. строк) фильтруем кандидатов по похожей длине имени, чтобы
        поиск по опечаткам продолжал работать без тормозов."""
        clause = "in_search_roots(path)"
        params: tuple = ()
        if base is not None:
            clause += " AND in_search_folder(path, ?)"
            params = (base,)
        try:
            with self._lock:
                total = int(self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
                if total > 50000:
                    q_len = max(3, len(q_low))
                    rows = self._conn.execute(
                        "SELECT path, name, ext, dir, size, mtime, name_low FROM files "
                        "WHERE LENGTH(name_low) BETWEEN ? AND ? AND " + clause + " LIMIT 50000",
                        (max(1, q_len - 3), q_len + 12, *params),
                    ).fetchall()
                else:
                    rows = self._conn.execute(
                        "SELECT path, name, ext, dir, size, mtime, name_low FROM files WHERE " + clause,
                        params,
                    ).fetchall()
        except Exception:
            return []
        sm = difflib.SequenceMatcher(None, q_low, "")
        query_counts = dict(Counter(q_low))
        query_length = len(q_low)
        native_module = None
        native_prefilter = False
        native_ratio_enabled = False
        native_ratio_batch_enabled = False
        native_score_batch_enabled = False
        native_score_rows_enabled = False
        native_match_rows_enabled = False
        try:
            from noah import native_core as native_core_module

            native_status = native_core_module.native_status()
            native_prefilter = bool(native_status.get("index_fuzzy_prefilter_loaded"))
            native_ratio_enabled = bool(native_status.get("index_fuzzy_ratio_loaded"))
            native_ratio_batch_enabled = bool(native_status.get("index_fuzzy_ratio_batch_loaded"))
            native_score_batch_enabled = bool(native_status.get("index_fuzzy_score_batch_loaded"))
            native_score_rows_enabled = bool(native_status.get("index_fuzzy_score_rows_loaded"))
            native_match_rows_enabled = bool(native_status.get("index_fuzzy_match_rows_loaded"))
            if (native_prefilter or native_ratio_enabled or native_ratio_batch_enabled
                    or native_score_batch_enabled or native_score_rows_enabled or native_match_rows_enabled):
                native_module = native_core_module
        except Exception:
            # Native Core is optional; the Python upper-bound path below is exact.
            native_module = None
            native_prefilter = False
            native_ratio_enabled = False
            native_ratio_batch_enabled = False
            native_score_batch_enabled = False
            native_score_rows_enabled = False
            native_match_rows_enabled = False

        if not native_prefilter:
            row_chunks = (rows,)
        else:
            first_batch_rows = min(
                _FUZZY_NATIVE_INITIAL_BATCH_MAX_ROWS, max(1, limit + 1),
            )

            def _native_row_chunks():
                yield rows[:first_batch_rows]
                for start in range(first_batch_rows, len(rows), _FUZZY_NATIVE_BATCH_ROWS):
                    yield rows[start:start + _FUZZY_NATIVE_BATCH_ROWS]

            row_chunks = _native_row_chunks()
        out: list[tuple] = []
        for chunk_index, chunk in enumerate(row_chunks):
            native_mask: list[bool] | None = None
            native_scores: list[float] | None = None
            native_bases: list[str] | None = None
            native_row_scores: list[float] | None = None

            # Fastest path: native filter returns matched row indices directly.
            if native_match_rows_enabled and native_module is not None:
                try:
                    name_lows = [(row[6] or "") for row in chunk]
                    ext_lows = [(row[2] or "") for row in chunk]
                    mr = native_module.fuzzy_match_rows(
                        q_low, name_lows, ext_lows,
                        min_length_ratio=0.62, min_ratio=0.72,
                        limit=max(1, limit),
                    )
                    if mr is not None and not mr.get("fallback_needed"):
                        for idx in mr.get("indices", []):
                            if 0 <= idx < len(chunk):
                                path, name, ext, dir_, size, mtime, nl = chunk[idx]
                                if nl:
                                    out.append((path, name, ext, dir_, size, mtime))
                        if len(out) > limit:
                            return out
                        continue
                    # fallback_needed or None -> fall through to existing paths
                    if mr is None:
                        native_match_rows_enabled = False
                except Exception:
                    native_match_rows_enabled = False

            if native_score_rows_enabled and native_module is not None:
                try:
                    name_lows = [(row[6] or "") for row in chunk]
                    ext_lows = [(row[2] or "") for row in chunk]
                    native_row_scores = native_module.fuzzy_score_rows(
                        q_low, name_lows, ext_lows,
                        min_length_ratio=0.62, min_ratio=0.72,
                    )
                    if native_row_scores is not None and len(native_row_scores) != len(chunk):
                        native_row_scores = None
                except Exception:
                    native_row_scores = None
                    native_score_rows_enabled = False
            if native_row_scores is None and (native_score_batch_enabled or native_prefilter) and native_module is not None:
                native_candidates: list[str] = []
                native_bases = []
                try:
                    for row in chunk:
                        nl = row[6]
                        if nl:
                            base = nl[: -len(row[2])] if row[2] and nl.endswith(row[2]) else nl
                            native_bases.append(base)
                            native_candidates.extend((base, nl))
                    if native_score_batch_enabled:
                        try:
                            native_scores = native_module.fuzzy_score_batch(
                                q_low, native_candidates,
                                min_length_ratio=0.62, min_ratio=0.72,
                            )
                            if native_scores is not None and len(native_scores) != len(native_candidates):
                                native_scores = None
                        except Exception:
                            native_scores = None
                            native_score_batch_enabled = False
                    if native_scores is None and native_prefilter:
                        native_mask = native_module.fuzzy_upper_bound_mask(
                            q_low, native_candidates,
                            min_length_ratio=0.62, min_ratio=0.72,
                        )
                        if native_mask is not None and len(native_mask) != len(native_candidates):
                            native_mask = None
                        if native_mask is None:
                            # Prefilter unavailable for this batch; keep ratio available.
                            native_prefilter = False
                    if native_scores is None and native_mask is None:
                        native_bases = None
                except Exception:
                    # A failed optional batch falls back exactly for this and later rows.
                    native_mask = None
                    native_scores = None
                    native_bases = None
                    native_prefilter = False
                    native_score_batch_enabled = False

            native_row_index = 0
            for row_pos, (path, name, ext, dir_, size, mtime, nl) in enumerate(chunk):
                if not nl:
                    continue

                # Fastest path: one native score per row (base+name handled in C++).
                row_scores = None
                native_passes = None
                if native_row_scores is not None:
                    ratio = native_row_scores[row_pos] if row_pos < len(native_row_scores) else -1.0
                    if ratio >= 0.72:
                        out.append((path, name, ext, dir_, size, mtime))
                        if len(out) > limit:
                            return out
                        continue
                    if ratio < -1.5:
                        # -2.0: filtered by upper bound.
                        continue
                    if ratio >= 0.0:
                        # valid ratio but below threshold
                        continue
                    # -1.0 invalid row: fall back to Python path below.
                    base = nl[: -len(ext)] if ext and nl.endswith(ext) else nl
                elif native_bases is not None:
                    base = native_bases[native_row_index]
                    if native_scores is not None:
                        score_offset = native_row_index * 2
                        row_scores = native_scores[score_offset:score_offset + 2]
                    elif native_mask is not None:
                        mask_offset = native_row_index * 2
                        native_passes = native_mask[mask_offset:mask_offset + 2]
                    native_row_index += 1
                else:
                    base = nl[: -len(ext)] if ext and nl.endswith(ext) else nl
                best = ""

                # Fast path: combined native prefilter+ratio score batch (2 candidates/row).
                if row_scores is not None:
                    for candidate_index, cand in enumerate((base, nl)):
                        ratio = row_scores[candidate_index] if candidate_index < len(row_scores) else -1.0
                        if ratio < -1.5:
                            # -2.0: filtered by upper bound.
                            continue
                        if ratio < 0:
                            # -1.0: invalid slot; fall back for this candidate only.
                            ratio = None
                            if native_ratio_enabled and query_length < 200 and len(cand) < 200 and native_module is not None:
                                try:
                                    ratio = native_module.fuzzy_ratio(q_low, cand)
                                except Exception:
                                    ratio = None
                                    native_ratio_enabled = False
                            if ratio is None:
                                sm.set_seq2(cand)
                                ratio = sm.ratio()
                        if ratio >= 0.72:
                            best = cand
                            break
                    if best:
                        out.append((path, name, ext, dir_, size, mtime))
                    if len(out) > limit:
                        return out
                    continue

                passed: list[str] = []
                for candidate_index, cand in enumerate((base, nl)):
                    if native_passes is not None:
                        if not native_passes[candidate_index]:
                            continue
                    else:
                        candidate_length = len(cand)
                        denominator = query_length + candidate_length
                        if not denominator:
                            continue
                        # Length ratio is a cheap upper bound; reject strings that
                        # cannot reach the original quick-ratio threshold first.
                        if 2 * min(query_length, candidate_length) / denominator < 0.62:
                            continue
                        remaining_counts = query_counts.copy()
                        common = 0
                        for char in cand:
                            available = remaining_counts.get(char, 0)
                            if available:
                                common += 1
                                remaining_counts[char] = available - 1
                        # The multiset overlap is SequenceMatcher.quick_ratio's exact
                        # upper bound, computed without building its per-char index.
                        if 2 * common / denominator < 0.72:
                            continue
                    passed.append(cand)

                ratios: list[float] | None = None
                if passed and native_ratio_batch_enabled and query_length < 200 and native_module is not None:
                    if all(len(c) < 200 for c in passed):
                        try:
                            ratios = native_module.fuzzy_ratio_batch(q_low, passed)
                            if ratios is None or len(ratios) != len(passed):
                                ratios = None
                        except Exception:
                            ratios = None
                            native_ratio_batch_enabled = False

                for idx_cand, cand in enumerate(passed):
                    ratio = None
                    if ratios is not None:
                        ratio = ratios[idx_cand]
                        if ratio < 0:
                            ratio = None
                    # Native single-ratio fallback (or when batch unavailable).
                    if ratio is None and native_ratio_enabled and query_length < 200 and len(cand) < 200 and native_module is not None:
                        try:
                            ratio = native_module.fuzzy_ratio(q_low, cand)
                        except Exception:
                            ratio = None
                            native_ratio_enabled = False
                    if ratio is None:
                        sm.set_seq2(cand)
                        ratio = sm.ratio()
                    if ratio >= 0.72:
                        best = cand
                        break
                if best:
                    out.append((path, name, ext, dir_, size, mtime))
                if len(out) > limit:
                    return out
        return out

    _TEXT_CONTENT_EXTS = frozenset({
        ".txt", ".md", ".py", ".csv", ".ini", ".cfg",
        ".yaml", ".yml", ".toml",
    })

    @staticmethod
    def _read_snippet_for_fts(path: str, ext: str, size: int) -> str:
        if ext.lower() not in FileIndex._TEXT_CONTENT_EXTS or size <= 0 or size > 65536:
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as stream:
                snippet = stream.read(8000)
            return snippet.replace("ё", "е").replace("Ё", "Е")
        except Exception:
            return ""

    def search_content(self, query: str, limit: int = 20) -> list[dict]:
        """Полнотекстовый поиск по содержимому и именам (SQLite FTS5 + фолбэк)."""
        q = str(query or "").strip().replace("ё", "е").replace("Ё", "Е")
        if not q:
            return []
        if not self._has_fts5:
            return self.search(q, limit=limit)
        tokens = [re.sub(r'["\'*]', "", w) for w in re.findall(r"[а-яёa-z0-9_.-]{2,}", q.lower())]
        if not tokens:
            return self.search(q, limit=limit)
        fts_query = " ".join(f'"{t}"*' for t in tokens[:6])
        results: list[dict] = []
        seen: set[str] = set()
        try:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT f.path, f.name, f.ext, f.dir, f.size, f.mtime, "
                    "snippet(files_fts, 2, '[', ']', '…', 12) "
                    "FROM files_fts JOIN files f ON f.path = files_fts.path "
                    "WHERE files_fts MATCH ? AND in_search_roots(f.path) LIMIT ?",
                    (fts_query, int(limit)),
                ).fetchall()
            for path, name, ext, dir_, size, mtime, snip in rows:
                seen.add(path)
                results.append({
                    "path": path, "name": name, "ext": ext,
                    "dir": dir_, "size": size, "mtime": mtime,
                    "snippet": snip or "",
                })
        except Exception:
            pass
        if len(results) < int(limit):
            for item in self.search(query, limit=limit):
                if item["path"] not in seen:
                    results.append(item)
                    if len(results) >= int(limit):
                        break
        return [item for item in results if self._in_search_roots(item["path"])][:int(limit)]

    def open_result(self, item: dict) -> str:
        """Открыть найденное: папка → проводник, файл — системный обработчик."""
        from noah.opener import open_path
        return open_path(str(item.get("path", "")))

    # ------------------------------------------------------------------ поток
    def _loop(self) -> None:
        self._idle = threading.Event()
        self._idle.set()
        if not os.environ.get("PYTEST_CURRENT_TEST") and not self._rebuild_pending:
            self._rescan.wait(25.0)
            self._rescan.clear()
        while not self._stop.is_set():
            self._idle.clear()
            self._scanning_now = True
            do_prune = bool(self._rebuild_pending)
            self._rebuild_pending = False
            try:
                self._scan_all(prune=do_prune)
            except Exception:
                pass
            self.last_scan = time.time()
            self._scanning_now = False
            self._idle.set()
            # ждём запрос на пересканирование или плановую перепроверку
            self._rescan.wait(RESCHEDULE_S)
            self._rescan.clear()

    def _excluded(self, name: str, is_dir: bool = False) -> bool:
        low = name.lower()
        if low in self._exclude:
            return True
        if is_dir and low in (
            "system volume information", "$recycle.bin", "$windows.~bt", "$windows.~ws",
            "winsxs", "recovery", "perflogs", "msocache", "config.msi",
            "windows", "programdata", "appdata", "windowsapps", "onedrivetemp",
            "program files", "program files (x86)",
            "temp", "tmp", "cache", "caches", "crashdumps",
            "node_modules", "__pycache__", ".git", ".venv", "venv",
            ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
            ".nuget", ".gradle", ".cargo", ".rustup", ".vscode",
            "site-packages", "dist-packages", "steamapps", "epic games",
        ):
            return True
        return False

    def _flush_batch(self, batch: list[tuple], existing_mtimes: dict[str, float]) -> None:
        if not batch:
            return
        raw_rows = list(batch)
        batch.clear()
        # Raw rows carry (path, name, parent, size, mtime); normalize the
        # whole batch in one call instead of per-row inside the scan loop.
        name_lows, exts, dir_lows = _prepare_index_rows(
            [row[1] for row in raw_rows],
            [row[2] for row in raw_rows],
        )
        rows_snapshot = [
            (path, name, name_low, ext, parent, dir_low, size, mtime)
            for (path, name, parent, size, mtime), name_low, ext, dir_low in zip(
                raw_rows, name_lows, exts, dir_lows,
            )
        ]
        fts_rows = []
        if self._has_fts5:
            for path, name, _nl, ext, _dir, _dl, size, _mt in rows_snapshot:
                body = self._read_snippet_for_fts(path, ext, int(size or 0))
                fts_rows.append((path, name, body))
        with self._lock:
            untracked_paths = [
                row[0] for row in rows_snapshot
                if row[0] not in existing_mtimes
            ]
            preexisting_db_paths: set[str] = set()
            if untracked_paths:
                placeholders = ",".join("?" for _ in untracked_paths)
                preexisting_db_paths.update(
                    row[0] for row in self._conn.execute(
                        f"SELECT path FROM files WHERE path IN ({placeholders})",
                        untracked_paths,
                    ).fetchall()
                )
            preexisting_paths = {
                row[0] for row in fts_rows
                if row[0] in existing_mtimes or row[0] in preexisting_db_paths
            }
            self._conn.executemany(
                "INSERT INTO files (path, name, name_low, ext, dir, dir_low, size, mtime) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET name = excluded.name, "
                "name_low = excluded.name_low, ext = excluded.ext, "
                "dir = excluded.dir, dir_low = excluded.dir_low, "
                "size = excluded.size, mtime = excluded.mtime",
                rows_snapshot,
            )
            if self._has_fts5 and fts_rows:
                # New files have no FTS row to replace; only delete for paths
                # already present in the index before inserting their refresh.
                paths_to_refresh = [
                    (r[0],) for r in fts_rows if r[0] in preexisting_paths
                ]
                if paths_to_refresh:
                    self._conn.executemany(
                        "DELETE FROM files_fts WHERE path = ?", paths_to_refresh,
                    )
                self._conn.executemany(
                    "INSERT INTO files_fts (path, name, body) VALUES (?, ?, ?)",
                    fts_rows,
                )
            self._conn.commit()
            for row in rows_snapshot:
                p = row[0]
                if p not in existing_mtimes and p not in preexisting_db_paths:
                    self._count += 1
                existing_mtimes[p] = float(row[7])

    def _scan_all(self, prune: bool = False) -> None:
        self._roots_cache = self.roots()
        with self._lock:
            rows_mt = self._conn.execute("SELECT path, mtime FROM files").fetchall()
            existing_mtimes: dict[str, float] = {
                r[0]: float(r[1] or 0.0) for r in rows_mt
            }
            self._count = len(existing_mtimes)
        count = 0
        seen: set[str] | None = set() if prune else None
        done_roots: set[str] = set()
        batch: list[tuple] = []
        pending_new_paths: set[str] = set()
        scanned_any_root = False
        scan_complete = [True] if prune else None
        for root in self._roots_cache:
            if self._stop.is_set():
                if scan_complete is not None:
                    scan_complete[0] = False
                return
            try:
                if not root.exists():
                    # A temporarily unavailable drive/root must not make its
                    # previously indexed files look stale during a rebuild.
                    if seen is not None:
                        seen.update(
                            indexed_path for indexed_path in existing_mtimes
                            if _path_is_within(indexed_path, root)
                        )
                    continue
            except OSError:
                if scan_complete is not None:
                    scan_complete[0] = False
                continue
            scanned_any_root = True
            count += self._scan_dir(
                root, depth=0, seen=seen,
                done_roots=done_roots, existing_mtimes=existing_mtimes, batch=batch,
                scan_complete=scan_complete, pending_new_paths=pending_new_paths,
            )
            try:
                done_roots.add(os.path.normcase(os.path.abspath(str(root))))
            except Exception:
                pass
            self._flush_batch(batch, existing_mtimes)
            pending_new_paths.clear()
            time.sleep(SCAN_PAUSE_S)
        self._flush_batch(batch, existing_mtimes)
        pending_new_paths.clear()
        if (prune and scanned_any_root and seen is not None
                and scan_complete is not None and scan_complete[0]
                and not self._stop.is_set()):
            with self._lock:
                rows = self._conn.execute("SELECT path FROM files").fetchall()
                stale = [(r[0],) for r in rows if r[0] not in seen]
                if stale:
                    self._conn.executemany("DELETE FROM files WHERE path = ?", stale)
                    if self._has_fts5:
                        self._conn.executemany("DELETE FROM files_fts WHERE path = ?", stale)
                    self._conn.commit()
                self._count = int(self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])
        self.scanned = count

    def _scan_dir(self, d: str | Path, depth: int, seen: set[str] | None = None,
                  done_roots: set[str] | None = None,
                  existing_mtimes: dict[str, float] | None = None,
                  batch: list[tuple] | None = None,
                  scan_complete: list[bool] | None = None,
                  pending_new_paths: set[str] | None = None) -> int:
        if self._stop.is_set():
            if scan_complete is not None:
                scan_complete[0] = False
            return 0
        if depth > self._depth:
            return 0
        n = 0
        mt_map = existing_mtimes if existing_mtimes is not None else {}
        pending_paths = pending_new_paths if pending_new_paths is not None else set()
        try:
            with os.scandir(d) as it:
                for entry in it:
                    if self._stop.is_set():
                        return n
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                        if self._excluded(entry.name, is_dir=is_dir):
                            continue
                        if not is_dir and entry.is_file(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            if seen is not None:
                                seen.add(entry.path)
                            prev_mt = mt_map.get(entry.path)
                            is_new = prev_mt is None
                            within_file_limit = not (
                                is_new
                                and entry.path not in pending_paths
                                and self._max_files > 0
                                and self._count + len(pending_paths) >= self._max_files
                            )
                            if (is_new and entry.path in pending_paths):
                                # The same path can be reached through overlapping roots.
                                within_file_limit = False
                            if within_file_limit and (
                                is_new or abs(prev_mt - st.st_mtime) >= 1.0
                            ):
                                if batch is not None:
                                    parent = os.path.dirname(entry.path)
                                    batch.append((
                                        entry.path, entry.name, parent,
                                        int(st.st_size), st.st_mtime,
                                    ))
                                    if is_new:
                                        pending_paths.add(entry.path)
                                    if len(batch) >= _INDEX_WRITE_BATCH_ROWS:
                                        self._flush_batch(batch, mt_map)
                                        pending_paths.clear()
                                else:
                                    self._upsert(entry.path, entry.name, st)
                            n += 1
                            if n % 250 == 0:
                                time.sleep(SCAN_PAUSE_S)
                        elif is_dir:
                            if done_roots:
                                norm_d = os.path.normcase(os.path.abspath(entry.path))
                                if norm_d in done_roots:
                                    continue
                            n += self._scan_dir(
                                entry.path, depth + 1, seen=seen,
                                done_roots=done_roots, existing_mtimes=mt_map,
                                batch=batch, scan_complete=scan_complete,
                                pending_new_paths=pending_paths,
                            )
                    except OSError:
                        if scan_complete is not None:
                            scan_complete[0] = False
                        continue
        except OSError:
            if scan_complete is not None:
                scan_complete[0] = False
            return n
        return n

    def _total(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])

    def _upsert(self, path: str, name: str, st: os.stat_result) -> None:
        parent = os.path.dirname(path)
        with self._lock:
            row = self._conn.execute(
                "SELECT mtime FROM files WHERE path = ?", (path,)).fetchone()
            if row and abs((row[0] or 0) - st.st_mtime) < 1.0:
                return
            name_lows, exts, dir_lows = _prepare_index_rows([name], [parent])
            name_low, ext, dir_low = name_lows[0], exts[0], dir_lows[0]
            self._conn.execute(
                "INSERT INTO files (path, name, name_low, ext, dir, dir_low, size, mtime) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET name = excluded.name, "
                "name_low = excluded.name_low, ext = excluded.ext, "
                "dir = excluded.dir, dir_low = excluded.dir_low, "
                "size = excluded.size, mtime = excluded.mtime",
                (path, name, name_low, ext, parent, dir_low,
                 int(st.st_size), st.st_mtime))
            if self._has_fts5:
                body = self._read_snippet_for_fts(path, ext, int(st.st_size))
                self._conn.execute("DELETE FROM files_fts WHERE path = ?", (path,))
                self._conn.execute(
                    "INSERT INTO files_fts (path, name, body) VALUES (?, ?, ?)",
                    (path, name, body),
                )
            self._conn.commit()
            if not row:
                self._count += 1

    def close(self) -> None:
        self.stop()
        try:
            self._conn.close()
        except Exception:
            pass
