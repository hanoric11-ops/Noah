"""Mind runtime bridges, initialization, and startup recovery handshake."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def initialize_mind(
    core: Any,
    *,
    mind_factory: Callable[..., Any] | None,
    migrate_mind_db: Callable[..., Any],
    app_data_dir: Callable[..., Any],
    journal_log_fn: Callable[..., Any],
) -> None:
    """Create the active-profile Mind and begin its guarded startup window."""
    self = core
    self._mind = None
    if mind_factory is not None and bool(
        self._config.get("mind", {}).get("enabled", True)
    ):
        try:
            migrate_mind_db(app_data_dir())
            self._mind = mind_factory(
                data_dir=app_data_dir() / "mind",
                profile=self._profile,
                cfg=self._config,
                # Only the active profile gets its own opt-in usage summary;
                # scoped guest Minds deliberately do not receive this provider.
                usage_provider=(
                    getattr(self._selfdev_usage, "summary", None)
                    if self._selfdev_usage is not None else None
                ),
            )
            self._mind.set_dialogue_memory(self._memory)
            try:
                from noah.mind.evolution import UpdateRecovery
                self._recovery_startup = UpdateRecovery(
                    self._mind.evolution
                ).startup_begin_boot()
            except Exception:
                self._recovery_startup = None
        except Exception as exc:
            if self._journal_file:
                journal_log_fn(
                    "ядро",
                    "mind_init_error",
                    detail=f"{type(exc).__name__}: {exc}",
                    level="e",
                )
            self._mind = None


def confirm_mind_startup(core: Any) -> None:
    """Mark boot healthy only after the rest of core initialization succeeds."""
    self = core
    if self._mind is not None:
        try:
            from noah.mind.evolution import UpdateRecovery
            UpdateRecovery(self._mind.evolution).confirm_boot_ok()
        except Exception:
            pass


def preprocess_mind(
    core: Any,
    text: str,
    *,
    journal_log_fn: Callable[..., Any],
) -> str | None:
    """Return a quick Mind response before model orchestration, if available."""
    self = core
    if self._mind is None:
        return None
    try:
        return self._mind.preprocess(text)
    except Exception as exc:
        if self._journal_file:
            journal_log_fn(
                "ядро",
                "mind_preprocess_error",
                detail=f"{type(exc).__name__}: {exc}",
                level="e",
            )
        return None


def mind_context(core: Any, text: str) -> str | None:
    """Build the long-term knowledge block for an incoming user message."""
    self = core
    if self._mind is None:
        return None
    try:
        return self._mind.context_block(text)
    except Exception:
        return None


def sync_preference_to_mind(core: Any, category: str, value: str) -> None:
    """Store a personal preference or habit in the active Mind's knowledge."""
    self = core
    if getattr(self, "_mind", None) is None:
        return
    cat = str(category or "").strip()
    val = str(value or "").strip()
    if not val:
        return
    try:
        note_text = f"{cat}: {val}" if cat else val
        note_id = self._mind.knowledge.remember(
            note_text,
            topic=cat or None,
            kind="привычка" if cat == "привычки" else "предпочтение",
            importance=2,
            source="личные_данные",
        )
        if note_id:
            try:
                self._mind.semantic.index_note(
                    note_id, note_text, source="личные_данные", topic=cat or None,
                )
                self._mind.semantic.cognify(
                    val,
                    source="личные_данные",
                    topic=cat or None,
                    store_note=False,
                    note_id=note_id,
                )
            except Exception:
                pass
    except Exception:
        pass


def handle_mind_tool(core: Any, action: str = "status", **kwargs: Any) -> dict:
    """Dispatch the public ``mind`` tool action to the active Mind instance."""
    self = core
    if self._mind is None:
        return {"status": "error", "message": "Разум недоступен"}
    return self._mind.mind_action(action, **kwargs)
