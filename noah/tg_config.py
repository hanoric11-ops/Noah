"""Перенесено verbatim из noah.actions.telegram (разрыв импортного цикла)."""
from __future__ import annotations

DEFAULT_BASE = "https://api.telegram.org"


def tg_cfg() -> dict:
    """Настройки Telegram из конфига (section 'telegram')."""
    from noah.config import load as _load_cfg
    config = _load_cfg() or {}
    sec = config.get("telegram") or {}
    if not isinstance(sec, dict):
        sec = {}
    token = str(sec.get("bot_token") or config.get("telegram_bot_token") or "").strip()
    chat_id = str(sec.get("chat_id") or config.get("telegram_chat_id") or "").strip()
    base = str(sec.get("base_url") or DEFAULT_BASE).rstrip("/")
    try:
        timeout = max(1, min(120, int(sec.get("timeout") or 15)))
    except (TypeError, ValueError, OverflowError):
        timeout = 15
    return {"token": token, "chat_id": chat_id, "base": base, "timeout": timeout}
