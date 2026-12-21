"""Feature handler for the support bus messages."""
from __future__ import annotations

from typing import Any


def handle_support(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type in (
        "support.status",
        "support.preview",
        "support.send",
        "support.flush",
        "support.clear",
        "support.save_settings",
    ):
        from noah import support as _sup
        if msg_type == "support.save_settings":
            _sup.save_support_settings(
                auto_send_errors=message.get("auto_send_errors"),
                include_logs=message.get("include_logs"),
                include_hardware=message.get("include_hardware"),
                sender_contact=message.get("sender_contact"),
            )
        elif msg_type == "support.clear":
            _sup.clear_history()
        elif msg_type == "support.preview":
            pkg = _sup.collect_diagnostic_package(
                category=str(message.get("category") or "диагностика"),
                summary=str(message.get("subject") or ""),
                detail=str(message.get("message") or ""),
                contact=str(message.get("contact") or ""),
            )
            bus.send({"type": "support.preview", "ok": True, "text": pkg})
            return
        elif msg_type == "support.send":
            res = _sup.send_report(
                category=str(message.get("category") or "обращение"),
                subject=str(message.get("subject") or ""),
                message=str(message.get("message") or ""),
                include_diag=bool(message.get("include_diag", False)),
                kind=str(message.get("kind") or "manual_letter"),
                contact=str(message.get("contact") or ""),
                open_mailto_if_unconfigured=bool(message.get("open_mailto", True)),
            )
            bus.send({
                "type": "support.sent",
                "ok": bool(res.get("ok")),
                "status": res.get("status"),
                "message": res.get("message"),
                "mailto_url": res.get("mailto_url"),
                "report_file": res.get("report_file"),
                "history": _sup.list_history(60),
                "transport": _sup.detect_transport_status(),
            })
            return
        elif msg_type == "support.flush":
            res = _sup.flush_outbox()
            bus.send({
                "type": "support.flush_result",
                "ok": bool(res.get("ok")),
                "sent": int(res.get("sent", 0)),
                "pending": int(res.get("pending", 0)),
                "message": str(res.get("message") or ""),
                "history": _sup.list_history(60),
            })
            return

        bus.send({
            "type": "support.status",
            "ok": True,
            "developer_email": _sup.support_recipient(),
            "settings": _sup.support_settings(),
            "transport": _sup.detect_transport_status(),
            "history": _sup.list_history(60),
        })
        return
