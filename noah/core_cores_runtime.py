"""Runtime helpers for the modular Noah cores registry."""
from __future__ import annotations

from typing import Any


def cores_status_payload(
    content: Any = None,
    *,
    probe_health: bool | None = None,
) -> dict[str, Any]:
    """Build a bus-safe cores status payload."""
    from noah.cores import core_statuses, cores_report_text

    probe = (
        bool((content or {}).get("probe_health"))
        if probe_health is None and isinstance(content, dict)
        else bool(probe_health)
    )
    return {
        "status": "ok",
        "type": "cores.status",
        "cores": core_statuses(probe_health=probe),
        "report": cores_report_text(probe_health=probe),
    }


def cores_report_text_safe(*, probe_health: bool = False) -> str:
    from noah.cores import cores_report_text

    return cores_report_text(probe_health=probe_health)


def cores_names(*, probe_health: bool = False) -> list[str]:
    from noah.cores import core_statuses

    return [str(item.get("name") or "?") for item in core_statuses(probe_health=probe_health)]
