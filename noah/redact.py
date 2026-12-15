"""Перенесено verbatim из noah.gateway (разрыв импортного цикла)."""
from __future__ import annotations

import re

_SECRET_PATTERNS = (
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\b(?:nvapi-[A-Za-z0-9_\-]{30,}|hf_[A-Za-z0-9]{24,}|gsk_[A-Za-z0-9]{20,})\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}\b"),
    re.compile(r"\b\d{8,11}:[A-Za-z0-9_\-]{20,}\b"),  # Telegram bot token
    re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY-----"),
)


def redact_sensitive_text(text: str) -> str:
    """Замаскировать явные ключи/токены в исходящем тексте шлюза."""
    out = str(text or "")
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[СКРЫТО]", out)
    return out
