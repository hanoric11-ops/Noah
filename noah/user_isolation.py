"""Изоляция памяти и контекста по пользователям и уровням доступа.

Гарантирует многопользовательское разделение данных поверх ``Memory``,
``KnowledgeStore`` / ``SemanticLayer`` и ``access_tiers``:

  • ``owner``      → полный доступ к своему профилю (``default`` или выбранному).
  • ``verified``   → изолированный namespace ``u_<id>``: читает и пишет ТОЛЬКО
                     свою историю и свои факты, не видит память/граф ``owner``.
  • ``unverified`` → эфемерная гостевая зона ``guest_<id>``: default-deny на
                     долговременную память/граф/личные данные, не загрязняет
                     базу владельца.

Ключевое правило безопасности: внешний запрос НЕ может повысить себе права
передачей ``tier="owner"`` или чужого ``profile`` — уровень доверия при
наличии ``sender_id`` проверяется через ``access_tiers.resolve_tier()``.
"""
from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from noah.access_tiers import OWNER, UNVERIFIED, VERIFIED, resolve_tier
from noah.memory import Memory

_SAFE_RE = re.compile(r"[^a-z0-9_-]+")


def sanitize_profile_id(raw: str | None, default: str = "default") -> str:
    """Нормализовать идентификатор профиля (защита от traversal/инъекций)."""
    txt = str(raw or "").strip()
    if not txt:
        return default
    low = txt.lower()
    ascii_part = _SAFE_RE.sub("_", low).strip("_")
    if ascii_part == low and 1 <= len(ascii_part) <= 48:
        return ascii_part
    h = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:8]
    prefix = (ascii_part[:20] + "_") if ascii_part else "p_"
    return f"{prefix}{h}"[:48]


@dataclass(frozen=True)
class MemoryScope:
    profile: str
    tier: str
    sender_id: str = ""
    channel: str = "local"
    can_read_long_term: bool = True
    can_write_long_term: bool = True
    can_access_owner_data: bool = True
    ephemeral: bool = False


def resolve_memory_scope(
    message: dict | None,
    *,
    default_profile: str = "default",
    data_dir: str | Path | None = None,
) -> MemoryScope:
    """Вычислить изолированный MemoryScope для входящего сообщения."""
    msg = dict(message or {})
    channel = str(msg.get("channel") or "local").strip().lower() or "local"
    sender_id = str(msg.get("sender_id") or msg.get("user_id") or "").strip()
    requested_profile = str(msg.get("profile") or "").strip()
    explicit_tier = str(msg.get("tier") or "").strip().lower()
    owner_prof = sanitize_profile_id(default_profile, default="default")

    # Определяем уровень доверия без возможности подмены вверх:
    if sender_id:
        resolved = resolve_tier(sender_id, data_dir=data_dir)
        # Разрешено только дополнительное понижение явным tier (напр. тест/шлюз)
        if explicit_tier in (VERIFIED, UNVERIFIED) and resolved == OWNER:
            tier = explicit_tier
        elif explicit_tier == UNVERIFIED and resolved == VERIFIED:
            tier = UNVERIFIED
        else:
            tier = resolved
    else:
        # Локальный вызов без sender_id: по умолчанию owner, но явное
        # понижение до verified/unverified уважается (никогда не повышаем).
        if explicit_tier in (VERIFIED, UNVERIFIED):
            tier = explicit_tier
        elif channel in ("telegram", "discord", "gmail", "guest", "external"):
            # Внешний канал без опознанного sender_id → default-deny (unverified)
            tier = UNVERIFIED
        else:
            tier = OWNER

    if tier == OWNER:
        prof = sanitize_profile_id(requested_profile, default=owner_prof) if requested_profile else owner_prof
        return MemoryScope(
            profile=prof,
            tier=OWNER,
            sender_id=sender_id,
            channel=channel,
            can_read_long_term=True,
            can_write_long_term=True,
            can_access_owner_data=True,
            ephemeral=False,
        )

    if tier == VERIFIED:
        ident = sender_id or requested_profile or f"{channel}_verified"
        safe = sanitize_profile_id(ident, default="verified")
        prof = safe if safe.startswith("u_") else f"u_{safe}"
        # Гарантируем, что verified никогда не попадёт в default/owner namespace
        if prof == owner_prof:
            prof = f"u_{prof}"
        return MemoryScope(
            profile=prof[:48],
            tier=VERIFIED,
            sender_id=sender_id,
            channel=channel,
            can_read_long_term=True,
            can_write_long_term=True,
            can_access_owner_data=False,
            ephemeral=False,
        )

    # UNVERIFIED: строгий гостевой режим, без доступа к памяти и базе знаний
    ident = sender_id or requested_profile or f"{channel}_guest"
    safe = sanitize_profile_id(ident, default="anon")
    prof = f"guest_{safe}"[:48]
    return MemoryScope(
        profile=prof,
        tier=UNVERIFIED,
        sender_id=sender_id,
        channel=channel,
        can_read_long_term=False,
        can_write_long_term=False,
        can_access_owner_data=False,
        ephemeral=True,
    )


def assert_scope_access(scope: MemoryScope, target_profile: str) -> tuple[bool, str]:
    """Проверить, может ли ``scope`` читать/писать данные ``target_profile``."""
    target = sanitize_profile_id(target_profile, default="default")
    if scope.tier == OWNER:
        return True, ""
    if scope.profile == target and not scope.ephemeral:
        return True, ""
    return False, (
        f"доступ к профилю «{target}» запрещён для уровня «{scope.tier}» "
        f"(текущий изолированный профиль: «{scope.profile}»)"
    )


class ScopedMemoryManager:
    """Менеджер изолированных хранилищ Memory и Mind по профилям."""

    def __init__(
        self,
        *,
        memory_db_path: str | Path,
        mind_dir: str | Path | None = None,
        default_profile: str = "default",
        default_memory: Memory | None = None,
        default_mind=None,
        cfg: dict | None = None,
    ):
        self.memory_db_path = Path(memory_db_path)
        self.mind_dir = Path(mind_dir) if mind_dir else None
        self.default_profile = sanitize_profile_id(default_profile, default="default")
        self._cfg = dict(cfg or {})
        self._lock = threading.Lock()
        self._memories: dict[str, Memory] = {}
        self._minds: dict[str, object] = {}
        self._ephemeral_histories: dict[str, list[dict]] = {}
        if default_memory is not None:
            self._memories[self.default_profile] = default_memory
        if default_mind is not None:
            self._minds[self.default_profile] = default_mind

    def get_memory(self, scope: MemoryScope) -> Memory | None:
        if scope.ephemeral:
            return None
        with self._lock:
            mem = self._memories.get(scope.profile)
            if mem is None:
                mem = Memory(str(self.memory_db_path), profile=scope.profile)
                self._memories[scope.profile] = mem
            return mem

    def get_mind(self, scope: MemoryScope):
        if not scope.can_read_long_term or self.mind_dir is None:
            return None
        with self._lock:
            m = self._minds.get(scope.profile)
            if m is None:
                try:
                    from noah.mind import Mind
                    m = Mind(
                        data_dir=self.mind_dir,
                        profile=scope.profile,
                        cfg=self._cfg,
                    )
                    self._minds[scope.profile] = m
                except Exception:
                    return None
            return m

    def get_context_history(self, scope: MemoryScope, limit: int = 14) -> list[dict]:
        if scope.ephemeral:
            with self._lock:
                items = list(self._ephemeral_histories.get(scope.profile, []))
            return items[-max(1, int(limit)):]
        mem = self.get_memory(scope)
        return mem.context(limit=limit) if mem is not None else []

    def record_turn(self, scope: MemoryScope, role: str, content: str,
                    brain: str | None = None) -> None:
        if scope.ephemeral:
            with self._lock:
                buf = self._ephemeral_histories.setdefault(scope.profile, [])
                buf.append({"role": role, "content": str(content or "")})
                if len(buf) > 12:
                    del buf[:-12]
            return
        mem = self.get_memory(scope)
        if mem is not None:
            mem.add(role, str(content or ""), brain=brain)

    def set_default_profile(self, profile: str, default_memory: Memory | None = None,
                            default_mind=None) -> None:
        prof = sanitize_profile_id(profile, default="default")
        with self._lock:
            old = self.default_profile
            if old != prof:
                # The active core mutates these default stores in place when a
                # profile changes. Do not leave their old objects cached under
                # the previous key, where a scoped user could see new-profile data.
                if default_memory is not None and self._memories.get(old) is default_memory:
                    self._memories.pop(old, None)
                if default_mind is not None and self._minds.get(old) is default_mind:
                    self._minds.pop(old, None)
            self.default_profile = prof
            if default_memory is not None:
                self._memories[prof] = default_memory
            if default_mind is not None:
                self._minds[prof] = default_mind

    def close_all(self) -> None:
        with self._lock:
            for prof, mem in list(self._memories.items()):
                if prof == self.default_profile:
                    continue
                try:
                    mem._conn.close()
                except Exception:
                    pass
            for prof, m in list(self._minds.items()):
                if prof == self.default_profile:
                    continue
                try:
                    if hasattr(m, "close"):
                        m.close()
                    else:
                        m.knowledge.close()
                except Exception:
                    pass
            self._memories.clear()
            self._minds.clear()
            self._ephemeral_histories.clear()
