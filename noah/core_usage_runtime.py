"""Usage-pattern consent, telemetry recording, and deletion."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def track_action_usage(core: Any, executor: Any) -> Any:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    if not callable(executor) or getattr(self, "_selfdev_usage", None) is None:
        return executor

    def _invoke(name, args, *, confirmed: bool = False):
        try:
            if confirmed:
                return executor(name, args, confirmed=True)
            return executor(name, args)
        finally:
            usage_core = getattr(self, "_selfdev_usage", None)
            if usage_core is not None:
                try:
                    usage_core.record_usage("noah_function", str(name or ""))
                except Exception:
                    pass

    def _tracked(name, args):
        return _invoke(name, args)

    def _tracked_confirmed(name, args):
        return _invoke(name, args, confirmed=True)

    # Approved calls remain on the same usage-tracking path without exposing
    # the trusted flag in model/tool argument dictionaries.
    _tracked.execute_confirmed = _tracked_confirmed
    return _tracked


def configure_usage_runtime(core: Any, cfg: dict, *, app_data_dir: Callable[..., Any], journal_log: Callable[..., Any]) -> None:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    mind_cfg = cfg.get("mind") or {}
    if not isinstance(mind_cfg, dict):
        mind_cfg = {}
    usage_cfg = mind_cfg.get("usage_patterns") or {}
    if not isinstance(usage_cfg, dict):
        usage_cfg = {}
    enabled = bool(mind_cfg.get("enabled", True)
                   and usage_cfg.get("enabled", False))
    paused = bool(usage_cfg.get("paused", False))
    monitor_os = bool(usage_cfg.get("monitor_os_apps", True))

    def _setting_int(key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(usage_cfg.get(key, default) or default)
        except (TypeError, ValueError, OverflowError):
            value = default
        return max(low, min(high, value))

    idle_after = _setting_int("idle_after_seconds", 120, 30, 3600)
    retention_days = _setting_int("retention_days", 90, 7, 365)
    excluded_apps = usage_cfg.get("excluded_apps", [])
    mind = getattr(self, "_mind", None)
    evolution = getattr(mind, "evolution", None) if mind is not None else None
    update_usage = (
        getattr(mind, "configure_usage_patterns", None)
        if mind is not None else None
    ) or getattr(evolution, "configure_usage_patterns", None)

    def _configure_mind_usage(provider) -> None:
        if not callable(update_usage):
            return
        try:
            configured = update_usage(
                enabled=enabled,
                retention_days=retention_days,
                usage_provider=provider,
            )
            if configured is False:
                journal_log(
                    "ядро", "selfdev_evolution_config_error",
                    detail="не удалось применить согласие в отдельном ядре саморазвития",
                    level="w",
                )
        except Exception as exc:
            journal_log("ядро", "selfdev_mind_config_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")

    # Revoke analysis consent before waiting on the worker IPC. That stops
    # an in-flight self-analysis from starting a new usage-derived request.
    if not enabled:
        _configure_mind_usage(None)

    client = getattr(self, "_selfdev_usage", None)
    try:
        if client is None:
            from noah.selfdev_core import SelfDevCoreClient
            data_dir = getattr(self, "_usage_data_dir", None) or app_data_dir()
            client = SelfDevCoreClient(
                data_dir,
                getattr(self, "_profile", "default"),
                enabled=enabled,
                paused=paused,
                monitor_os=monitor_os,
                idle_after_seconds=idle_after,
                retention_days=retention_days,
                excluded_apps=excluded_apps,
            )
            self._selfdev_usage = client
            if enabled and monitor_os and not paused and not client.start():
                journal_log("ядро", "selfdev_worker_start_error",
                            detail="worker не запустился; учёт активности пока остановлен",
                            level="w")
        else:
            configure = getattr(client, "configure", None)
            if callable(configure) and not configure(
                enabled=enabled,
                paused=paused,
                monitor_os=monitor_os,
                idle_after_seconds=idle_after,
                retention_days=retention_days,
                excluded_apps=excluded_apps,
            ):
                journal_log("ядро", "selfdev_worker_config_error",
                            detail="не удалось применить параметры учёта активности",
                            level="w")
    except Exception as exc:
        journal_log("ядро", "selfdev_worker_config_error",
                    detail=f"{type(exc).__name__}: {exc}", level="w")
        client = getattr(self, "_selfdev_usage", None)
    try:
        km = getattr(self, "_kernel_manager", None)
        if km is not None:
            km.set_handle("usage", getattr(self, "_selfdev_usage", None))
    except Exception:
        pass

    if enabled:
        _configure_mind_usage(
            getattr(client, "summary", None) if client is not None else None
        )


def clear_usage_data(core: Any, *, path_class: Any, app_data_dir: Callable[..., Any], journal_log: Callable[..., Any]) -> tuple[bool, int]:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    Path = path_class
    mind = getattr(self, "_mind", None)
    evolution = getattr(mind, "evolution", None) if mind is not None else None
    busy_lock = getattr(evolution, "_busy", None)
    acquired = False
    if busy_lock is not None:
        try:
            acquired = busy_lock.acquire(timeout=30.0)
        except TypeError:
            acquired = busy_lock.acquire(False)
        if not acquired:
            return False, 0
    evolution_core = getattr(self, "_selfdev_evolution", None)
    usage_was_enabled = bool(getattr(evolution, "_usage_patterns_enabled", False))
    retention_days = int(getattr(evolution, "_usage_retention_days", 90) or 90)
    evolution_usage_paused = False
    try:
        if evolution_core is not None:
            try:
                paused = evolution_core.configure_usage(
                    enabled=False,
                    retention_days=retention_days,
                    usage_provider=None,
                )
                if not paused and evolution_core.running:
                    return False, 0
                evolution_usage_paused = True
                if not evolution_core.wait_idle(timeout_s=30.0):
                    return False, 0
            except Exception:
                if getattr(evolution_core, "running", False):
                    return False, 0
                evolution_usage_paused = True

        client = getattr(self, "_selfdev_usage", None)
        try:
            aggregates_cleared = bool(client is not None and client.clear())
        except Exception as exc:
            journal_log("ядро", "selfdev_aggregates_clear_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
            aggregates_cleared = False
        reflections_cleared = 0
        knowledge = getattr(mind, "knowledge", None) if mind is not None else None
        temporary_knowledge = None
        if knowledge is None:
            try:
                memory_db = (
                    Path(getattr(self, "_usage_data_dir", None) or app_data_dir())
                    / "mind" / "memory.db"
                )
                memory_profile = str(getattr(self, "_profile", "default") or "default")
                if memory_db.is_file():
                    from noah.mind.memory import KnowledgeStore
                    temporary_knowledge = KnowledgeStore(
                        memory_db, profile=memory_profile,
                    )
                    knowledge = temporary_knowledge
            except Exception as exc:
                journal_log("ядро", "selfdev_reflections_open_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
                aggregates_cleared = False
        clear_reflections = getattr(knowledge, "clear_usage_reflections", None)
        if callable(clear_reflections):
            try:
                reflections_cleared = int(
                    clear_reflections(profile=getattr(self, "_profile", None)) or 0
                )
            except Exception as exc:
                journal_log("ядро", "selfdev_reflections_clear_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
                aggregates_cleared = False
        if temporary_knowledge is not None:
            try:
                temporary_knowledge.close()
            except Exception as exc:
                journal_log("ядро", "selfdev_reflections_close_error",
                            detail=f"{type(exc).__name__}: {exc}", level="w")
                aggregates_cleared = False
        return aggregates_cleared, reflections_cleared
    finally:
        if evolution_usage_paused and evolution_core is not None and usage_was_enabled:
            try:
                if not evolution_core.configure_usage(
                    enabled=True,
                    retention_days=retention_days,
                    usage_provider=getattr(mind, "_usage_patterns_for_child", None),
                ):
                    journal_log(
                        "ядро", "selfdev_evolution_config_error",
                        detail="не удалось восстановить согласие после удаления агрегатов",
                        level="w",
                    )
            except Exception as exc:
                journal_log(
                    "ядро", "selfdev_evolution_config_error",
                    detail=f"{type(exc).__name__}: {exc}", level="w",
                )
        if acquired:
            try:
                busy_lock.release()
            except RuntimeError:
                pass
