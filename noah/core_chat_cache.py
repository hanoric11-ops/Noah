"""Small bounded response cache used by the chat preparation/runtime stages."""
from __future__ import annotations

from typing import Any


def answer_cache_get(core: Any, key: str, *, ttl: int, time_module: Any) -> str | None:
    """Return a cached response while its time-to-live has not elapsed."""
    cache = getattr(core, "_answer_cache", None)
    if not cache:
        return None
    entry = cache.get(key)
    if not entry:
        return None
    ts, text = entry
    if time_module.time() - ts > ttl:
        cache.pop(key, None)
        return None
    return text


def answer_cache_put(
    core: Any,
    key: str,
    text: str,
    *,
    cache_max: int,
    time_module: Any,
) -> None:
    """Store a response and evict the oldest entries when the cache is full."""
    if not key or not text:
        return
    cache = getattr(core, "_answer_cache", None)
    if cache is None:
        cache = {}
        core._answer_cache = cache
    cache[key] = (time_module.time(), text)
    if len(cache) > cache_max:
        sorted_keys = sorted(cache.keys(), key=lambda item: cache[item][0])
        for old_key in sorted_keys[:len(cache) - cache_max]:
            cache.pop(old_key, None)


def clear_answer_cache(core: Any) -> None:
    """Clear the active in-memory response cache if initialized."""
    cache = getattr(core, "_answer_cache", None)
    if isinstance(cache, dict):
        cache.clear()
