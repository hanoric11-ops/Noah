"""Runtime helpers for the modular Noah cores registry."""
from __future__ import annotations

from typing import Any


def cores_status_payload(
    content: Any = None,
    *,
    probe_health: bool | None = None,
    data_dir: str | None = None,
    kernel_manager: Any = None,
) -> dict[str, Any]:
    """Build a bus-safe cores status payload."""
    from noah.cores import core_statuses, cores_report_text

    probe = (
        bool((content or {}).get("probe_health"))
        if probe_health is None and isinstance(content, dict)
        else bool(probe_health)
    )
    cores = core_statuses(probe_health=probe)

    # Resolve live manager (in-process only).
    mgr = kernel_manager
    if mgr is None:
        try:
            from noah.core_kernel_runtime import get_current_kernel_manager
            mgr = get_current_kernel_manager()
        except Exception:
            mgr = None

    if probe:
        try:
            from noah.cores.runtime import probe_runtime_status
            if data_dir is None:
                try:
                    from noah.paths import app_data_dir
                    data_dir = app_data_dir()
                except Exception:
                    data_dir = None
            for item in cores:
                name = str(item.get("name") or "")
                try:
                    item["runtime"] = probe_runtime_status(name, data_dir=data_dir)
                except Exception:
                    item["runtime"] = {"known": False, "reason": "probe_error"}
                if name == "supervisor" and data_dir is not None:
                    from noah.supervisor_worker import SupervisorIpcClient

                    try:
                        client = SupervisorIpcClient.from_data_dir(data_dir, timeout=0.5)
                        responding = client.ping().get("ok") is True if client is not None else None
                    except Exception:
                        responding = False
                    item["runtime"]["ipc_responding"] = responding
                # Live in-process handle snapshot (preferred when available).
                if mgr is not None:
                    try:
                        live = mgr.snapshot(name)
                        if isinstance(live, dict) and live.get("source") == "live_handle":
                            item["live"] = live
                            rt = item.get("runtime")
                            if not isinstance(rt, dict) or not rt.get("known"):
                                promoted = {**(rt or {}), "known": True, "source": "live_handle"}
                                for k in ("pid", "pid_alive", "running", "profile", "kind", "uptime_s"):
                                    if k in live:
                                        promoted[k] = live[k]
                                item["runtime"] = promoted
                    except Exception:
                        pass
        except Exception:
            pass
    else:
        # Even without probe_health, expose live manager snapshot (cheap/safe).
        if mgr is not None:
            for item in cores:
                name = str(item.get("name") or "")
                try:
                    live = mgr.snapshot(name)
                    if isinstance(live, dict) and live.get("source") == "live_handle":
                        item["live"] = live
                except Exception:
                    pass

    components: dict[str, Any] = {}
    health: dict[str, Any] = {}
    if mgr is not None:
        try:
            components = mgr.component_snapshots()
        except Exception:
            components = {}
        try:
            health = mgr.health_report()
        except Exception:
            health = {}

    report = cores_report_text(probe_health=probe, statuses=cores)
    return {
        "status": "ok",
        "type": "cores.status",
        "cores": cores,
        "components": components,
        "health": health,
        "report": report,
    }




# Регистрация хука remote_live (разрыв цикла remote -> core_cores_runtime).
from noah import remote_live as _remote_live  # noqa: E402

_remote_live._payload_hook = cores_status_payload

def cores_report_text_safe(*, probe_health: bool = False) -> str:
    from noah.cores import cores_report_text

    return cores_report_text(probe_health=probe_health)


def cores_names(*, probe_health: bool = False) -> list[str]:
    from noah.cores import core_statuses

    return [str(item.get("name") or "?") for item in core_statuses(probe_health=probe_health)]
