"""Версионированный узкий контракт между основным и selfdev ядрами."""
from __future__ import annotations

import re
import unicodedata

PROTOCOL = "noah.selfdev"
PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 16_384
MAX_REQUEST_ID = (1 << 63) - 1
ALLOWED_SOURCES = frozenset({"noah_function", "os_app"})


def normalise_identifier(value: object, *, source: str) -> str:
    """Проверить ID без приёма путей, URL, аккаунтов или свободного текста."""
    if not isinstance(value, str):
        raise ValueError("identifier must be a string")
    raw = unicodedata.normalize("NFKC", value).strip()
    if (not raw or len(raw) > 96
            or any(unicodedata.category(char).startswith("C") for char in raw)):
        raise ValueError("identifier is empty, too long, or contains control characters")
    if any(char in raw for char in ("/", "\\", ":", "@")) or "://" in raw:
        raise ValueError("paths, URLs, and account identifiers are not accepted")

    if source == "noah_function":
        normalised = raw.casefold()
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", normalised):
            raise ValueError("function identifier is invalid")
    elif source == "os_app":
        normalised = re.sub(r"\s+", "_", raw.casefold())
        if not re.fullmatch(r"[\w.-]{1,96}", normalised, flags=re.UNICODE):
            raise ValueError("application identifier is invalid")
    else:
        raise ValueError("usage source is not allowed")

    if len(normalised.encode("utf-8")) > 96:
        raise ValueError("identifier is too long when encoded")
    return normalised
