"""Reminder parsing, mutation, and due-notification runtime."""
from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any


def parse_reminder_time(when: Any, *, time_module: Any) -> float | None:
    """Parse relative, clock, reminder-language, or Unix timestamp input."""
    import re as _re

    time = time_module
    value = str(when or "").strip()
    if not value:
        return None
    now = time.time()
    match = _re.fullmatch(r"\+(\d+)([smhd])", value)
    if match:
        amount = int(match.group(1))
        multiplier = {"s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]
        return now + amount * multiplier
    try:
        from noah.reminders import parse_due
        parsed = parse_due(value)
        if parsed is not None:
            return parsed
    except Exception:
        pass
    match = _re.fullmatch(r"(\d{1,2}):(\d{2})", value)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        local_time = time.localtime(now)
        timestamp = time.mktime((
            local_time.tm_year, local_time.tm_mon, local_time.tm_mday,
            hour, minute, 0, local_time.tm_wday, local_time.tm_yday,
            local_time.tm_isdst,
        ))
        return timestamp if timestamp > now else timestamp + 86400
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def mutate_reminder(
    core: Any,
    action: str,
    message: dict,
    *,
    journal_log: Callable[..., Any],
) -> dict:
    """Mutate scheduled reminders while preserving the NoahCore parser hook."""
    self = core
    if self._reminders is None:
        return {"ok": False, "message": "напоминания не доступны"}
    try:
        if action == "reminders.add":
            text = str(message.get("text", "") or "").strip()
            if not text:
                return {"ok": False, "message": "Укажите текст напоминания."}
            when = message.get("when", "")
            due_ts = self._parse_when(when)
            if due_ts is None:
                return {"ok": False, "message": "Не удалось распознать время."}
            reminder_id = self._reminders.add(text, due_ts)
            return {
                "ok": True,
                "id": reminder_id,
                "message": f"Напоминание #{reminder_id} поставлено.",
            }
        if action == "reminders.update":
            text = str(message.get("text") or "").strip()
            profile = str(message.get("profile") or "")
            expected_text = message.get("expected_text")
            try:
                rid = int(message.get("id", 0) or 0)
                expected_due = float(message.get("expected_due_ts"))
                new_due = float(message.get("when"))
                valid = (rid > 0 and text and profile and isinstance(expected_text, str)
                         and math.isfinite(expected_due) and math.isfinite(new_due))
            except (TypeError, ValueError, OverflowError):
                valid = False
            if not valid:
                return {"ok": False, "reason": "invalid", "message": "Некорректное изменение напоминания."}
            ok = self._reminders.update_pending(rid, text, new_due, profile=profile,
                                                expected_text=expected_text, expected_due_ts=expected_due)
            if not ok:
                return {"ok": False, "reason": "conflict", "message": "Напоминание уже изменилось или сработало."}
            return {"ok": True, "id": rid, "message": "Напоминание изменено."}
        if action == "reminders.remove":
            reminder_id = int(message.get("id", 0) or 0)
            ok = self._reminders.delete(reminder_id)
            return {
                "ok": bool(ok),
                "message": "Напоминание удалено." if ok else "Не удалось удалить.",
            }
    except Exception as exc:
        journal_log(
            "ядро",
            "reminder_mutate_error",
            detail=f"{action}: {type(exc).__name__}: {exc}",
            level="e",
        )
        return {"ok": False, "message": f"Ошибка: {exc}"}
    return {"ok": False, "message": "неизвестное действие"}


def poll_due_reminders(
    core: Any,
    bus: Any,
    *,
    journal_log: Callable[..., Any],
) -> None:
    """Archive due reminders and retry publishing from the durable outbox."""
    store = core._reminders
    if store is None or bus is None:
        return
    changed = False
    try:
        for reminder in store.due():
            reminder_id = reminder["id"]
            if store.complete_due(reminder_id, reminder["profile"]):
                changed = True
                journal_log("напоминания", "triggered", detail=f"#{reminder_id}")
        for event in store.pending_notifications():
            if core._reminders is not store or store.profile != event["profile"]:
                break
            archive_id = event.pop("archive_id")
            if not bus.send({"type": "notify.show", **event}, queue_on_failure=False):
                break
            store.mark_notification_sent(archive_id, event["profile"])
            changed = True
    except Exception as exc:
        journal_log("напоминания", "delivery_error", detail=type(exc).__name__, level="e")
    if not changed or core._reminders is not store:
        return
    self = core
    try:
        bus.send({
            "type": "reminders.list",
            "profile": self._reminders.profile,
            "items": self._reminders.pending(limit=30),
        })
        bus.send({
            "type": "notifications.list",
            "profile": self._reminders.profile,
            "items": self._reminders.notifications(limit=60),
        })
        bus.send(self._stats_payload())
    except Exception:
        pass
