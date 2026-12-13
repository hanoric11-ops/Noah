"""Runtime helpers for the modular Noah cores registry."""
from __future__ import annotations

from typing import Any


def cores_status_payload(
    content: Any = None,
    *,
    probe_health: bool | None = None,
    data_dir: str | None = None,
) -> dict[str, Any]:
    """Build a bus-safe cores status payload."""
    from noah.cores import core_statuses, cores_report_text

    probe = (
        bool((content or {}).get("probe_health"))
        if probe_health is None and isinstance(content, dict)
        else bool(probe_health)
    )
    cores = core_statuses(probe_health=probe)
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
                try:
                    item["runtime"] = probe_runtime_status(
                        str(item.get("name") or ""), data_dir=data_dir,
                    )
                except Exception:
                    item["runtime"] = {"known": False, "reason": "probe_error"}
        except Exception:
            pass
    report = cores_report_text(probe_health=probe, statuses=cores)
    return {
        "status": "ok",
        "type": "cores.status",
        "cores": cores,
        "report": report,
    }


def cores_report_text_safe(*, probe_health: bool = False) -> str:
    from noah.cores import cores_report_text

    return cores_report_text(probe_health=probe_health)


def cores_names(*, probe_health: bool = False) -> list[str]:
    from noah.cores import core_statuses

    return [str(item.get("name") or "?") for item in core_statuses(probe_health=probe_health)]
