"""3-уровневая привилегированная access-gating Ноя (адаптация Sutando, §3).

Каждый входящий канал (локальный, Telegram, Discord, будущий Gmail) метируется
привилегированным уровнем:
    - owner      — хозяин Ноя. Полный доступ к контексту и возможностям.
    - verified   — доверенный контакт (проверенный). Ограниченный, безопасный.
    - unverified — случайный/неизвестный. Минимальный, только разрешённые действия.

Точки применения:
- bridges (интеграции) метят входящие задачи tier (см. workspace.write_task).
- supervisor/DLP применяет tier к исходящим данным (секреты не уходят
  не-owner).
- конфиденциальность: default-deny — не-owner не получает персональные данные.

Протокол идентификации хозяина: TOFU — первый DM-сообщитель на bridge
авто-регистрируется как owner (только при явной настройке allowFrom).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

OWNER = "owner"
VERIFIED = "verified"
UNVERIFIED = "unverified"
ALL_TIERS = (OWNER, VERIFIED, UNVERIFIED)

# Картина capabilities по tier: что разрешено.
# owner: всё (в пределах надзирателя); verified: безопасные действия;
# unverified: только чтение разрешённого, без секретов.
TIER_CAPABILITIES = {
    OWNER: {
        "can_run_any_action": True,
        "can_access_full_context": True,
        "can_receive_secrets": False,   # даже owner не получает секреты явно
        "can_manage_whitelist": True,
        "can_selfdev": True,
    },
    VERIFIED: {
        "can_run_any_action": False,
        "can_access_full_context": False,
        "can_receive_secrets": False,
        "can_manage_whitelist": False,
        "can_selfdev": False,
    },
    UNVERIFIED: {
        "can_run_any_action": False,
        "can_access_full_context": False,
        "can_receive_secrets": False,
        "can_manage_whitelist": False,
        "can_selfdev": False,
    },
}


def tier_path(data_dir: str | Path | None = None) -> Path:
    """Путь к allowlist идентификации (state/auth/access.json)."""
    from noah import DATA_DIR
    base = Path(data_dir) if data_dir else Path(DATA_DIR)
    return base / "workspace" / "state" / "auth" / "access.json"


def load_access(data_dir: str | Path | None = None) -> dict:
    """Загрузить access.json (owner allowlist + verified)."""
    p = tier_path(data_dir)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"owners": [], "verified": [], "allowFrom": []}


def save_access(data: dict, data_dir: str | Path | None = None) -> Path:
    p = tier_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return p


def register_owner(sender_id: str, data_dir: str | Path | None = None) -> dict:
    """TOFU: зарегистрировать хозяина (первый явный доверенный контакт).

    Только при явном вызове (не авто-промоушен). Добавляет в owners.
    """
    data = load_access(data_dir)
    sid = str(sender_id or "").strip()
    if sid and sid not in data.get("owners", []):
        data.setdefault("owners", []).append(sid)
        save_access(data, data_dir)
    return data


def verify_contact(sender_id: str, data_dir: str | Path | None = None) -> dict:
    """Отметить контакт как проверенного (verified)."""
    data = load_access(data_dir)
    sid = str(sender_id or "").strip()
    if sid:
        data.setdefault("verified", [])
        if sid not in data["verified"] and sid not in data.get("owners", []):
            data["verified"].append(sid)
        save_access(data, data_dir)
    return data


def resolve_tier(sender_id: str, data_dir: str | Path | None = None) -> str:
    """Получить tier для отправителя.

    owner > verified > unverified. Неизвестный — unverified (default-deny).
    """
    data = load_access(data_dir)
    sid = str(sender_id or "").strip()
    if sid in data.get("owners", []):
        return OWNER
    if sid in data.get("verified", []):
        return VERIFIED
    return UNVERIFIED


def can(tier: str, capability: str) -> bool:
    """Проверить, разрешён ли capability для tier."""
    caps = TIER_CAPABILITIES.get(tier, TIER_CAPABILITIES[UNVERIFIED])
    return bool(caps.get(capability, False))


def tier_label(tier: str) -> str:
    return {
        OWNER: "хозяин",
        VERIFIED: "проверенный",
        UNVERIFIED: "неизвестный",
    }.get(tier, tier or "неизвестный")


def tier_can_receive(tier: str, content: str) -> tuple[bool, str]:
    """Проверка конфиденциальности: может ли tier получить content.

    Секретный/персональный контент — только owner. Default-deny.
    """
    if tier == OWNER:
        return True, ""
    # Не-owner: если в content есть личные данные — блок.
    from noah.supervisor import inspect_outgoing_text
    allowed, why = inspect_outgoing_text(content)
    if not allowed:
        return False, f"tier «{tier_label(tier)}»: {why}"
    return False, f"tier «{tier_label(tier)}»: персональный контекст только для хозяина"


def apply_tier_to_task(channel: str, sender_id: str,
                       data_dir: str | Path | None = None) -> str:
    """Определить tier для входящей задачи с канала/от отправителя."""
    return resolve_tier(sender_id, data_dir)
