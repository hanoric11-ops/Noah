"""Перенесено verbatim из noah.voice (разрыв импортного цикла)."""
from __future__ import annotations

import re

_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\u2190-\u21FF"
    "\u2300-\u23FF\u25A0-\u25FF\u2600-\u26FF\u2700-\u27BF\uFE0F\u200D]+")
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?(?:```|$)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|mailto:|/)[^)]*\)")
_ANGLE_URL_RE = re.compile(r"<(https?://[^>]+)>")
_URL_RE = re.compile(r"https?://([^\s<>\"'()]+)")
_TABLE_SEP_RE = re.compile(r"(?m)^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_MD_RE = re.compile(r"[*_`#>~\[\]|]+")
_WS_RE = re.compile(r"\s+")


def _url_to_host(match: re.Match) -> str:
    raw = match.group(1)
    trail = ""
    while raw and raw[-1] in ".,!?;:":
        trail = raw[-1] + trail
        raw = raw[:-1]
    host = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if host.lower().startswith("www."):
        host = host[4:]
    return (host or "ссылка") + trail


def clean_for_speech(text: str) -> str:
    """Текст для рта: без кода, таблиц, длинных URL, эмодзи, разметки и тегов эмоций."""
    t = str(text or "")
    try:
        from noah.voice_director import strip_voice_markers
        t = strip_voice_markers(t)
    except Exception:
        pass
    t = _CODE_BLOCK_RE.sub(" ", t)
    t = _MD_LINK_RE.sub(r"\1", t)
    t = _ANGLE_URL_RE.sub(r"\1", t)
    t = _URL_RE.sub(_url_to_host, t)
    t = _TABLE_SEP_RE.sub(" ", t)
    t = _EMOJI_RE.sub(" ", t)
    t = re.sub(r"\[(?:✓|✖|ok|ok:|—)[^\]]*\]", " ", t, flags=re.IGNORECASE)
    t = _MD_RE.sub(" ", t)
    t = t.replace("№", "номер ").replace("→", " — ").replace("%", " процентов")
    t = _WS_RE.sub(" ", t).strip()
    return t
