"""Apply hot configuration changes to active core services."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def apply_runtime_config(
    core: Any,
    *,
    load_config: Callable[..., Any],
    router_factory: Callable[..., Any],
    journal_log: Callable[..., Any],
) -> None:
    """Перечитать config.json и применить на лету (мозги, зрение, индекс, голос)."""
    cfg = load_config()
    core._config = cfg
    server = getattr(core, "_remote_srv", None)
    remote_cfg = cfg.get("remote") or {}
    if server is not None and getattr(server, "_http", None) is not None:
        from noah.remote import DEFAULT_PORT

        try:
            configured_port = int(remote_cfg.get("port") or DEFAULT_PORT)
        except (ValueError, TypeError):
            configured_port = None
        if configured_port != server.port or not remote_cfg.get("enabled", True):
            journal_log("ядро", "remote_restart_required",
                        detail=f"Порт {server.port} остаётся активным до перезапуска Ноя.", level="w")
    try:
        core._configure_usage_runtime(cfg)
    except Exception as exc:
        journal_log("ядро", "selfdev_worker_config_error",
                    detail=f"{type(exc).__name__}: {exc}", level="w")
    try:
        core._router = router_factory(
            cfg.get("brains"),
            cfg.get("privacy"),
            helix_cfg=cfg.get("helix"),
        )
    except Exception as exc:
        journal_log("ядро", "router_reload_error",
                    detail=f"{type(exc).__name__}: {exc}", level="w")
    try:
        _br_rc = (cfg.get("brains") or {})
        _loc_rc = (_br_rc.get("local") or {}) if isinstance(_br_rc, dict) else {}
        _rm_rc = str((_br_rc.get("route_mode") if isinstance(_br_rc, dict) else None) or "local_first").strip().lower()
        if _rm_rc != "cloud_first" or _loc_rc.get("preload_on_start") is True:
            from noah import llama_server as _ls
            reconf = _ls.reconfigure_for_config()
            if not reconf.get("restart_scheduled"):
                _ls.ensure_for_config()
    except Exception:
        pass
    # Зрение / ScreenWatcher
    ss = cfg.get("screensense", {}) or {}
    if getattr(core, "_screenwatcher", None) is not None:
        try:
            core._screenwatcher.interval = max(5, int(ss.get("watch_interval_sec", 20)))
            core._screenwatcher.cfg = ss
            want_ss = bool(ss.get("enabled", True))
            core._screenwatcher.enabled = want_ss
            if want_ss:
                try:
                    from noah.actions.vision import set_watcher
                    set_watcher(core._screenwatcher)
                except Exception:
                    pass
                core._screenwatcher.start()
            else:
                core._screenwatcher.stop()
                try:
                    from noah.actions.vision import set_watcher
                    set_watcher(None)
                except Exception:
                    pass
        except Exception as exc:
            journal_log("ядро", "screensense_reload_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
    # Проводник / FileIndex
    if getattr(core, "_fileindex", None) is not None:
        try:
            fcfg = cfg.get("files", {}) or {}
            core._fileindex.reconfigure(fcfg)
            if not bool(fcfg.get("index_enabled", True)):
                core._fileindex.stop()
        except Exception as exc:
            journal_log("ядро", "fileindex_reload_error",
                        detail=f"{type(exc).__name__}: {exc}", level="w")
    # Привязка языка / голоса / аватара к активному профилю
    try:
        core._save_active_profile_bindings()
    except Exception:
        pass
    if getattr(core, "voice", None) is not None:
        try:
            core.voice.on_config_updated(cfg)
        except Exception:
            pass
    try:
        from noah import voice_engine as _ve
        _ve.ENGINE.reconfigure(cfg)
    except Exception:
        pass
