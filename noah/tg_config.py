"""Перенесено verbatim из noah.actions.telegram (разрыв импортного цикла)."""
from __future__ import annotations

DEFAULT_BASE = "https://api.telegram.org"


def tg_cfg() -> dict:
    """Настройки Telegram из конфига (section 'telegram')."""
    from noah.config import load as _load_cfg
    sec = (_load_cfg() or {}).get("telegram") or {}
    token = str(sec.get("bot_token") or (_load_cfg() or {}).get("telegram_bot_token") or "").strip()
    chat_id = str(sec.get("chat_id") or (_load_cfg() or {}).get("telegram_chat_id") or "").strip()
    base = str(sec.get("base_url") or DEFAULT_BASE).rstrip("/")
    timeout = int(sec.get("timeout") or 15)
    return {"token": token, "chat_id": chat_id, "base": base, "timeout": timeout}
