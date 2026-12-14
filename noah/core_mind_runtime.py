"""Mind runtime bridges, initialization, and startup recovery handshake."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def migrate_mind_database(
    data_dir: Any,
    *,
    journal_log_fn: Callable[..., Any],
) -> None:
    """Move legacy Mind tables out of the shared conversation database."""
    try:
        import sqlite3 as sqlite_module
        from pathlib import Path

        old_db = Path(data_dir) / "memory.db"
        new_db = Path(data_dir) / "mind" / "memory.db"
        if not old_db.is_file() or new_db.is_file():
            return
        old_conn = sqlite_module.connect(str(old_db))
        tables = {
            row[0]
            for row in old_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        mind_tables = {"notes", "note_versions", "reflections"} & tables
        if not mind_tables:
            old_conn.close()
            return
        new_db.parent.mkdir(parents=True, exist_ok=True)
        new_conn = sqlite_module.connect(str(new_db))
        # ATTACH lets INSERT..SELECT copy tables between the two databases.
        new_conn.execute("ATTACH DATABASE ? AS olddb", (str(old_db),))
        for table in sorted(mind_tables):
            info = old_conn.execute(f"PRAGMA table_info({table})").fetchall()
            column_defs = []
            for _cid, name, column_type, _not_null, _default, primary_key in info:
                quoted_name = '"' + str(name).replace('"', '""') + '"'
                primary_key_sql = " PRIMARY KEY" if primary_key else ""
                column_defs.append(
                    f"{quoted_name} {column_type or 'TEXT'}{primary_key_sql}"
                )
            if not column_defs:
                continue
            new_conn.execute(
                f"CREATE TABLE {table} ({', '.join(column_defs)})"
            )
            new_conn.execute(
                f"INSERT INTO {table} SELECT * FROM olddb.{table}"
            )
        new_conn.commit()
        old_conn.close()
        new_conn.close()
        journal_log_fn(
            "ядро",
            "mind_db_migrated",
            detail=f"Разум → {new_db} (таблицы: {sorted(mind_tables)})",
        )
    except Exception:
        pass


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
    self._selfdev_evolution = None
    if mind_factory is not None and bool(
        self._config.get("mind", {}).get("enabled", True)
    ):
        try:
            data_dir = app_data_dir()
            migrate_mind_db(data_dir)
            self._mind = mind_factory(
                data_dir=data_dir / "mind",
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
                km = getattr(self, "_kernel_manager", None)
                if km is not None:
                    km.register_component("mind", self._mind, kind="component", process_isolated=False,
                                          entrypoint="noah.mind.mind_engine:Mind", protocol="internal")
            except Exception:
                pass
            try:
                from noah.mind.evolution import UpdateRecovery
                self._recovery_startup = UpdateRecovery(
                    self._mind.evolution
                ).startup_begin_boot()
            except Exception:
                self._recovery_startup = None

            # The EvolutionEngine cycle is owned by a profile-bound child
            # process. Unit tests keep the in-process Mind seam so they do not
            # spawn background services; production never silently falls back
            # to running a failed child cycle in the primary core.
            import os
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient
                client = SelfDevEvolutionCoreClient(data_dir, self._profile)
                self._selfdev_evolution = client
                try:
                    km = getattr(self, "_kernel_manager", None)
                    if km is not None:
                        km.set_handle("selfdev", client)
                except Exception:
                    pass
                attach = getattr(self._mind, "set_evolution_core", None)
                if callable(attach) and not attach(client):
                    journal_log_fn(
                        "ядро", "selfdev_evolution_config_error",
                        detail="не удалось применить начальные настройки worker-а",
                        level="w",
                    )
                if not client.start():
                    journal_log_fn(
                        "ядро", "selfdev_evolution_start_error",
                        detail="отдельное ядро саморазвития не прошло handshake",
                        level="w",
                    )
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
