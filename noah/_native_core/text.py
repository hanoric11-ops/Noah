"""Native text helpers for Noah's C++ text core."""
from __future__ import annotations

import ctypes

from .registry import _NAT


def dialogue_tokens_native(text: str) -> list[str] | None:
    """Return dialogue tokens via the native C++ core, or None on fallback.

    The result matches ``noah.memory._dialogue_tokens`` semantics:
    normalized lowercase tokens + 4-char stems (unique, order-preserving,
    max 120 items). Returns None when the native library is unavailable or
    the input cannot be processed natively so callers can use the Python path.
    """
    lib = _NAT.text
    if lib is None:
        return None
    try:
        raw = str(text or "")
        if not raw:
            return []
        data = raw.encode("utf-8", errors="strict")
        # Tokens are capped at 120; reserve generously within a safe bound.
        cap = max(256, min(len(data) * 4 + 128, 65536))
        for _ in range(2):
            buf = ctypes.create_string_buffer(cap)
            n = int(lib.noah_text_dialogue_tokens_utf8(data, len(data), buf, cap))
            if n > 0:
                out: list[str] = []
                start = 0
                raw_bytes = buf.raw
                for i in range(cap):
                    if raw_bytes[i] == 0:
                        chunk = raw_bytes[start:i]
                        if not chunk:
                            # Empty token should not happen; treat as native failure.
                            return None
                        out.append(chunk.decode("utf-8", errors="strict"))
                        start = i + 1
                        if len(out) >= n:
                            return out
                return None
            if n == 0:
                return []
            # n < 0: buffer too small or invalid input. Retry once bigger.
            if cap >= 65536:
                return None
            cap = min(cap * 4, 65536)
        return None
    except Exception:
        return None


def normalize_lower_native(text: str) -> str | None:
    """Lowercase + ё->е for ASCII/Russian-Cyrillic text, or None on fallback.

    Returns a normalized string when the native library can safely handle the
    input. Returns None when the native library is unavailable or the input
    contains non-Russian non-ASCII codepoints that require full Unicode
    casefold (caller should fall back to Python).
    """
    lib = _NAT.text
    fn = getattr(_NAT, "text_normalize_lower", None)
    if lib is None or fn is None:
        return None
    try:
        raw = str(text or "")
        if not raw:
            return ""
        data = raw.encode("utf-8", errors="strict")
        cap = max(32, len(data) * 2)
        buf = ctypes.create_string_buffer(cap)
        n = int(fn(data, len(data), buf, cap))
        if n == -2:
            return None  # needs full unicode fallback
        if n < 0:
            return None
        return buf.raw[:n].decode("utf-8", errors="strict")
    except Exception:
        return None


def _text_transform_native(fn_name: str, text: str) -> str | None:
    lib = _NAT.text
    fn = getattr(_NAT, fn_name, None)
    if lib is None or fn is None:
        return None
    try:
        raw = str(text or "")
        if not raw:
            return ""
        data = raw.encode("utf-8", errors="strict")
        cap = max(32, len(data) * 4)
        for _ in range(2):
            buf = ctypes.create_string_buffer(cap)
            n = int(fn(data, len(data), buf, cap))
            if n == -2:
                return None  # needs Python fallback
            if n >= 0:
                return buf.raw[:n].decode("utf-8", errors="strict")
            if cap >= 1024 * 1024:
                return None
            cap = min(cap * 4, 1024 * 1024)
        return None
    except Exception:
        return None


def swap_layout_native(text: str) -> str | None:
    """Swap RU/EN keyboard layout via native C++ core, or None on fallback."""
    return _text_transform_native("text_swap_layout", text)


def ru_to_lat_native(text: str) -> str | None:
    """Transliterate Russian to Latin via native C++ core, or None on fallback."""
    return _text_transform_native("text_ru_to_lat", text)


def lat_to_ru_native(text: str) -> str | None:
    """Transliterate Latin to Russian via native C++ core, or None on fallback."""
    return _text_transform_native("text_lat_to_ru", text)


def expand_file_query_native(text: str) -> list[str] | None:
    """Expand file-search query variants via native C++ core, or None on fallback."""
    lib = _NAT.text
    fn = getattr(_NAT, "text_expand_file_query", None)
    if lib is None or fn is None:
        return None
    try:
        raw = str(text or "")
        if not raw:
            return []
        data = raw.encode("utf-8", errors="strict")
        cap = max(256, min(len(data) * 8 + 256, 65536))
        for _ in range(2):
            buf = ctypes.create_string_buffer(cap)
            n = int(fn(data, len(data), buf, cap))
            if n == -2:
                return None  # needs Python fallback
            if n > 0:
                out: list[str] = []
                start = 0
                raw_bytes = buf.raw
                for i in range(cap):
                    if raw_bytes[i] == 0:
                        chunk = raw_bytes[start:i]
                        if not chunk:
                            return None
                        out.append(chunk.decode("utf-8", errors="strict"))
                        start = i + 1
                        if len(out) >= n:
                            return out
                return None
            if n == 0:
                return []
            if cap >= 65536:
                return None
            cap = min(cap * 4, 65536)
        return None
    except Exception:
        return None


def extract_words_native(text: str) -> list[str] | None:
    """Return lowercased word tokens via C++ native core, or None on fallback.

    Matches ``noah.mind.memory._words`` semantics:
    - lowercase
    - tokens matching [a-zа-яё0-9]{2,}
    - duplicates preserved, order preserved
    - no stemming / no stopword filtering
    """
    lib = _NAT.text
    fn = getattr(_NAT, "text_extract_words", None)
    if lib is None or fn is None:
        return None
    try:
        raw = str(text or "")
        if not raw:
            return []
        data = raw.encode("utf-8", errors="strict")
        cap = max(256, min(len(data) * 4 + 128, 4 * 1024 * 1024))
        for _ in range(3):
            buf = ctypes.create_string_buffer(cap)
            n = int(fn(data, len(data), buf, cap))
            if n > 0:
                out: list[str] = []
                start = 0
                raw_bytes = buf.raw
                for i in range(cap):
                    if raw_bytes[i] == 0:
                        chunk = raw_bytes[start:i]
                        if not chunk:
                            return None
                        out.append(chunk.decode("utf-8", errors="strict"))
                        start = i + 1
                        if len(out) >= n:
                            return out
                return None
            if n == 0:
                return []
            if cap >= 4 * 1024 * 1024:
                return None
            cap = min(cap * 4, 4 * 1024 * 1024)
        return None
    except Exception:
        return None
