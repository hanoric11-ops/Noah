"""Configuration and profile-scoped store bootstrap for ``NoahCore``."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def initialize_core_storage(
    core: Any,
    *,
    load_config_fn: Callable[..., dict],
    app_data_dir: Callable[..., Any],
    os_module: Any,
    path_class: Any,
    memory_factory: Callable[..., Any],
    personal_store_factory: Callable[..., Any],
    reminder_store_factory: Callable[..., Any],
    journal_log_fn: Callable[..., Any],
) -> Any:
    """Load core configuration and open the profile's primary stores.

    The ``NoahCore`` methods for active-profile lookup and usage configuration
    remain callback seams, while factories and module globals are injected by
    the facade so existing monkeypatch points continue to work.
    """
    self = core
    Path = path_class
    self._config = load_config_fn()

    # Apply the configured data path before the first app_data_dir() call.
    config_data_dir = str(
        self._config.get("paths", {}).get("data_dir") or ""
    ).strip()
    if config_data_dir and not os_module.environ.get("NOAH_DATA_DIR"):
        from noah.paths import set_data_dir_override
        set_data_dir_override(config_data_dir)
        import noah as noah_module
        noah_module.DATA_DIR = app_data_dir()

    self._profile = self._get_active_profile()
    memory_db = str(self._config["memory"]["db_path"] or "memory.db")
    memory_path = Path(memory_db)
    if not memory_path.is_absolute():
        # Old configs may contain data/memory.db relative to the working dir.
        # The data directory is now the root, so avoid creating data/data/.
        parts = memory_path.parts
        if len(parts) > 1 and parts[0] == "data":
            memory_path = Path(*parts[1:])
        memory_path = app_data_dir() / memory_path
    self._memory_db_path = memory_path
    self._memory = memory_factory(str(memory_path), profile=self._profile)

    data_dir = app_data_dir()
    self._usage_data_dir = data_dir
    self._selfdev_usage = None
    self._configure_usage_runtime(self._config)

    self._personal_path = data_dir / "personal.db"
    self._reminders_path = data_dir / "reminders.db"
    try:
        self._personal = personal_store_factory(
            str(self._personal_path), profile=self._profile,
        )
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "personal_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )
        self._personal = None
    try:
        self._reminders = reminder_store_factory(
            str(self._reminders_path), profile=self._profile,
        )
    except Exception as exc:
        journal_log_fn(
            "ядро",
            "reminders_init_error",
            detail=f"{type(exc).__name__}: {exc}",
            level="e",
        )
        self._reminders = None

    return data_dir
