"""Native Core hashing, UTF-8 fuzzy filtering, and filesystem counting."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

from .registry import _IGNORED_DIRS, _NAT

def fast_fnv1a(data: bytes | str) -> int:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    if _NAT.index is not None:
        return int(_NAT.index.noah_index_fast_fnv1a(raw, len(raw)))
    h = 14695981039346656037
    for b in raw:
        h ^= b
        h = (h * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return h

def fuzzy_upper_bound_mask(
    query: str,
    candidates: list[str] | tuple[str, ...],
    *,
    min_length_ratio: float = 0.62,
    min_ratio: float = 0.72,
) -> list[bool] | None:
    """Optionally prefilter fuzzy candidates via Native Core.

    The returned booleans are the length and multiset upper-bound checks used
    by ``SequenceMatcher``. ``None`` means the optional ABI operation is absent
    or could not safely process the input; callers should use their Python
    fallback. This deliberately does not replace the exact ratio calculation.
    """
    native_fn = _NAT.index_fuzzy_prefilter
    if native_fn is None:
        return None
    if not candidates:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        output = (ctypes.c_uint8 * len(candidates))()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.POINTER(ctypes.c_uint8)),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.POINTER(ctypes.c_uint8)),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            float(min_length_ratio),
            float(min_ratio),
            output,
            len(candidates),
        ))
        if written != len(candidates):
            return None
        return [bool(value) for value in output]
    except Exception:
        # Any encoding/ctypes/native issue should leave the Python path intact.
        return None

def fuzzy_ratio(a: str, b: str) -> float | None:
    """Ratcliff-Obershelp similarity ratio via native core, or None.

    Equivalent to ``difflib.SequenceMatcher(None, a, b).ratio()`` when
    autojunk has no effect (short strings, < 200 chars). Returns None when the
    optional native symbol is unavailable or inputs cannot be processed.
    """
    native_fn = getattr(_NAT, "index_fuzzy_ratio", None)
    if native_fn is None:
        return None
    try:
        a_bytes = str(a).encode("utf-8")
        b_bytes = str(b).encode("utf-8")
        res = float(native_fn(a_bytes, len(a_bytes), b_bytes, len(b_bytes)))
        if res < 0.0:
            return None
        return res
    except Exception:
        return None


def fuzzy_ratio_batch(query: str, candidates: list[str] | tuple[str, ...]) -> list[float] | None:
    """Batch Ratcliff-Obershelp ratios via native core, or None.

    Returns one ratio per candidate (or -1.0 for an invalid candidate slot).
    Returns None when the optional native symbol is unavailable or inputs
    cannot be processed safely; callers should fall back to Python.
    """
    native_fn = getattr(_NAT, "index_fuzzy_ratio_batch", None)
    if native_fn is None:
        return None
    if not candidates:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        output = (ctypes.c_double * len(candidates))()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.c_char_p),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            output,
            len(candidates),
        ))
        if written != len(candidates):
            return None
        return [float(v) for v in output]
    except Exception:
        return None


def fuzzy_score_batch(
    query: str,
    candidates: list[str] | tuple[str, ...],
    *,
    min_length_ratio: float = 0.62,
    min_ratio: float = 0.72,
) -> list[float] | None:
    """Combined prefilter+ratio batch via native core, or None.

    For each candidate returns:
      -2.0  filtered out by upper bound (no exact ratio computed)
      -1.0  invalid candidate/input
      >=0.0 exact Ratcliff-Obershelp ratio (passed upper bound)

    Returns None when the optional native symbol is unavailable or inputs
    cannot be processed safely; callers should fall back to Python.
    """
    native_fn = getattr(_NAT, "index_fuzzy_score_batch", None)
    if native_fn is None:
        return None
    if not candidates:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        output = (ctypes.c_double * len(candidates))()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.c_char_p),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            float(min_length_ratio),
            float(min_ratio),
            output,
            len(candidates),
        ))
        if written != len(candidates):
            return None
        return [float(v) for v in output]
    except Exception:
        return None


def fuzzy_score_rows(
    query: str,
    name_lowers: list[str] | tuple[str, ...],
    exts: list[str] | tuple[str, ...],
    *,
    min_length_ratio: float = 0.62,
    min_ratio: float = 0.72,
) -> list[float] | None:
    """Per-row fuzzy score via native core, or None.

    For each row (name_lower, ext_lower) computes the best ratio between the
    base name (name_lower without ext suffix) and name_lower itself.

    Returns:
      -2.0  filtered out by upper bound (both candidates)
      -1.0  invalid row/input
      >=0.0 exact Ratcliff-Obershelp ratio
    """
    native_fn = getattr(_NAT, "index_fuzzy_score_rows", None)
    if native_fn is None:
        return None
    n = len(name_lowers)
    if n != len(exts):
        return None
    if n == 0:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or n > 0x7FFFFFFF:
            return None

        def _pack(values):
            encoded = [str(v).encode("utf-8") for v in values]
            offsets: list[int] = []
            lengths: list[int] = []
            total = 0
            for b in encoded:
                if total + len(b) > 0x7FFFFFFF:
                    return None
                offsets.append(total)
                lengths.append(len(b))
                total += len(b)
            blob = b"".join(encoded)
            buf = ctypes.create_string_buffer(blob, len(blob) + 1)
            off_arr = (ctypes.c_int32 * len(offsets))(*offsets)
            len_arr = (ctypes.c_int32 * len(lengths))(*lengths)
            return blob, buf, off_arr, len_arr

        names_pack = _pack(name_lowers)
        exts_pack = _pack(exts)
        if names_pack is None or exts_pack is None:
            return None
        names_blob, names_buf, name_off, name_len = names_pack
        exts_blob, exts_buf, ext_off, ext_len = exts_pack
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        output = (ctypes.c_double * n)()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(names_buf, ctypes.c_char_p),
            len(names_blob),
            name_off,
            name_len,
            ctypes.cast(exts_buf, ctypes.c_char_p),
            len(exts_blob),
            ext_off,
            ext_len,
            n,
            float(min_length_ratio),
            float(min_ratio),
            output,
            n,
        ))
        if written != n:
            return None
        return [float(v) for v in output]
    except Exception:
        return None


def fuzzy_match_rows(
    query: str,
    name_lowers: list[str] | tuple[str, ...],
    exts: list[str] | tuple[str, ...],
    *,
    min_length_ratio: float = 0.62,
    min_ratio: float = 0.72,
    limit: int = 100,
) -> dict[str, Any] | None:
    """Filter rows by fuzzy match via native core.

    Returns {"indices": [row_index, ...], "fallback_needed": bool} or None.
    """
    native_fn = getattr(_NAT, "index_fuzzy_match_rows", None)
    if native_fn is None:
        return None
    n = len(name_lowers)
    if n != len(exts):
        return None
    if n == 0 or limit <= 0:
        return {"indices": [], "fallback_needed": False}
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or n > 0x7FFFFFFF:
            return None

        def _pack(values):
            encoded = [str(v).encode("utf-8") for v in values]
            offsets: list[int] = []
            lengths: list[int] = []
            total = 0
            for b in encoded:
                if total + len(b) > 0x7FFFFFFF:
                    return None
                offsets.append(total)
                lengths.append(len(b))
                total += len(b)
            blob = b"".join(encoded)
            buf = ctypes.create_string_buffer(blob, len(blob) + 1)
            off_arr = (ctypes.c_int32 * len(offsets))(*offsets)
            len_arr = (ctypes.c_int32 * len(lengths))(*lengths)
            return blob, buf, off_arr, len_arr

        names_pack = _pack(name_lowers)
        exts_pack = _pack(exts)
        if names_pack is None or exts_pack is None:
            return None
        names_blob, names_buf, name_off, name_len_arr = names_pack
        exts_blob, exts_buf, ext_off, ext_len_arr = exts_pack
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        out_cap = min(int(limit), n)
        out_indices = (ctypes.c_int32 * out_cap)()
        fallback = ctypes.c_int32(0)
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(names_buf, ctypes.c_char_p),
            len(names_blob),
            name_off,
            name_len_arr,
            ctypes.cast(exts_buf, ctypes.c_char_p),
            len(exts_blob),
            ext_off,
            ext_len_arr,
            n,
            float(min_length_ratio),
            float(min_ratio),
            int(out_cap),
            out_indices,
            int(out_cap),
            ctypes.byref(fallback),
        ))
        if written < 0:
            return None
        return {
            "indices": [int(out_indices[i]) for i in range(min(written, out_cap))],
            "fallback_needed": bool(fallback.value),
        }
    except Exception:
        return None


def name_match_bonus_batch(query: str, candidates: list[str] | tuple[str, ...]) -> list[int] | None:
    """Batch filename match bonus via native core, or None.

    For each candidate returns: 40 exact, 25 prefix, 12 word-boundary, 0 none.
    """
    native_fn = getattr(_NAT, "index_name_match_bonus_batch", None)
    if native_fn is None:
        return None
    if not candidates:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        output = (ctypes.c_int32 * len(candidates))()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.c_char_p),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            output,
            len(candidates),
        ))
        if written != len(candidates):
            return None
        return [int(v) for v in output]
    except Exception:
        return None


def score_search_rows(query: str, candidates: list[str] | tuple[str, ...], *, base_score: int) -> list[int] | None:
    """Combined base_score + name_match_bonus batch via native core, or None."""
    native_fn = getattr(_NAT, "index_score_search_rows", None)
    if native_fn is None:
        return None
    if not candidates:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        output = (ctypes.c_int32 * len(candidates))()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.c_char_p),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            int(base_score),
            output,
            len(candidates),
        ))
        if written != len(candidates):
            return None
        return [int(v) for v in output]
    except Exception:
        return None


def score_search_rows_topk(query: str, candidates: list[str] | tuple[str, ...], *, base_score: int, top_k: int) -> list[tuple[int, int]] | None:
    """Return [(index, score), ...] top-k rows by score desc, or None."""
    native_fn = getattr(_NAT, "index_score_search_rows_topk", None)
    if native_fn is None:
        return None
    if not candidates or top_k <= 0:
        return []
    try:
        query_bytes = str(query).encode("utf-8")
        if len(query_bytes) > 0x7FFFFFFF or len(candidates) > 0x7FFFFFFF:
            return None
        encoded = [str(candidate).encode("utf-8") for candidate in candidates]
        offsets: list[int] = []
        lengths: list[int] = []
        total_bytes = 0
        for value in encoded:
            if total_bytes + len(value) > 0x7FFFFFFF:
                return None
            offsets.append(total_bytes)
            lengths.append(len(value))
            total_bytes += len(value)
        blob = b"".join(encoded)
        query_buffer = ctypes.create_string_buffer(query_bytes, len(query_bytes) + 1)
        candidates_buffer = ctypes.create_string_buffer(blob, len(blob) + 1)
        offset_array = (ctypes.c_int32 * len(offsets))(*offsets)
        length_array = (ctypes.c_int32 * len(lengths))(*lengths)
        cap = min(int(top_k), len(candidates))
        out_indices = (ctypes.c_int32 * cap)()
        out_scores = (ctypes.c_int32 * cap)()
        written = int(native_fn(
            ctypes.cast(query_buffer, ctypes.c_char_p),
            len(query_bytes),
            ctypes.cast(candidates_buffer, ctypes.c_char_p),
            len(blob),
            offset_array,
            length_array,
            len(candidates),
            int(base_score),
            int(cap),
            out_indices,
            out_scores,
            int(cap),
        ))
        if written < 0:
            return None
        return [(int(out_indices[i]), int(out_scores[i])) for i in range(min(written, cap))]
    except Exception:
        return None


def prepare_index_rows(
    names: list[str] | tuple[str, ...],
    dirs: list[str] | tuple[str, ...],
) -> tuple[list[str], list[str], list[str]] | None:
    """Batch fileindex row fields ``(name_low, ext, dir_low)`` via Native Core.

    Results match ``name.lower().replace("ё", "е")``,
    ``os.path.splitext(name)[1][:12]`` and ``dir.lower()``. Rows whose
    codepoints need Python's full Unicode casefold are computed in Python
    inside this wrapper. Returns None when the optional ABI operation is
    absent or the input cannot be processed safely; callers then use their
    Python fallback.
    """
    native_fn = getattr(_NAT, "index_prepare_rows", None)
    if native_fn is None:
        return None
    row_count = len(names)
    if row_count != len(dirs):
        return None
    if row_count == 0:
        return ([], [], [])
    try:
        # POSIX permits filenames that are not valid UTF-8; keep those rare
        # rows on the Python path while the rest of the batch runs native.
        py_rows: set[int] = set()
        encoded_names: list[bytes] = []
        for i, value in enumerate(names):
            try:
                encoded_names.append(str(value).encode("utf-8", errors="strict"))
            except UnicodeEncodeError:
                encoded_names.append(b"?")
                py_rows.add(i)
        encoded_dirs: list[bytes] = []
        for i, value in enumerate(dirs):
            try:
                encoded_dirs.append(str(value).encode("utf-8", errors="strict"))
            except UnicodeEncodeError:
                encoded_dirs.append(b"?")
                py_rows.add(i)
        names_blob = b"\0".join(encoded_names)
        dirs_blob = b"\0".join(encoded_dirs)
        if len(names_blob) > 0x7FFFFFFF or len(dirs_blob) > 0x7FFFFFFF:
            return None
        # Supported rows never grow during normalization, so input byte counts
        # bound every output buffer.
        names_cap = max(1, len(names_blob))
        dirs_cap = max(1, len(dirs_blob))
        out_names = ctypes.create_string_buffer(names_cap)
        out_exts = ctypes.create_string_buffer(names_cap)
        out_dirs = ctypes.create_string_buffer(dirs_cap)
        status = (ctypes.c_int32 * row_count)()
        written = int(native_fn(
            names_blob, len(names_blob),
            dirs_blob, len(dirs_blob),
            int(row_count),
            out_names, names_cap,
            out_exts, names_cap,
            out_dirs, dirs_cap,
            status, row_count,
        ))
        if written != row_count:
            return None
        # The native blobs are NUL-separated joins; zero padding beyond the
        # content only appends empty segments, so the first row_count match.
        name_lows = [
            seg.decode("utf-8", errors="strict")
            for seg in bytes(out_names).split(b"\0")[:row_count]
        ]
        exts = [
            seg.decode("utf-8", errors="strict")
            for seg in bytes(out_exts).split(b"\0")[:row_count]
        ]
        dir_lows = [
            seg.decode("utf-8", errors="strict")
            for seg in bytes(out_dirs).split(b"\0")[:row_count]
        ]
        if len(name_lows) != row_count or len(exts) != row_count or len(dir_lows) != row_count:
            return None
        for i in range(row_count):
            if status[i] or i in py_rows:
                name = str(names[i])
                dir_ = str(dirs[i])
                name_lows[i] = name.lower().replace("ё", "е")
                exts[i] = os.path.splitext(name)[1][:12]
                dir_lows[i] = dir_.lower()
        return name_lows, exts, dir_lows
    except Exception:
        # Any encoding/ctypes/native issue should leave the Python path intact.
        return None

def count_files_fast(root: str | Path, max_depth: int = 0) -> int:
    p = Path(root)
    if not p.is_dir():
        return -1
    if _NAT.index is not None:
        try:
            root_utf8 = str(p).encode("utf-8")
        except UnicodeEncodeError:
            # POSIX permits filenames that are not valid UTF-8; the Python
            # filesystem walker can still enumerate them via surrogateescape.
            root_utf8 = None
        if root_utf8 is not None:
            try:
                res = int(_NAT.index.noah_index_count_files(
                    root_utf8, int(max_depth),
                ))
                if res >= 0:
                    return res
            except (OverflowError, TypeError, ValueError):
                pass
    total = 0
    # os.walk appends each child directory to the supplied root. Count path
    # components without resolving/stat'ing every directory; unlimited walks
    # do not need depth calculation at all.
    base_depth = len(p.parts) if max_depth > 0 else 0
    for cur_root, dirs, files in os.walk(p):
        if max_depth > 0 and len(Path(cur_root).parts) - base_depth >= max_depth:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in _IGNORED_DIRS]
        total += len(files)
    return total
