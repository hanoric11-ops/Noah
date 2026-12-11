"""Действия Ной: напоминания (Фаза 2)."""
from noah import DATA_DIR
from noah.actions.registry import Action, register
from noah.reminders import ReminderStore, parse_due, fmt_local

_store: ReminderStore | None = None
_active_profile: str | None = None


def _resolve_active_profile() -> str:
    if _active_profile:
        return _active_profile
    try:
        from noah import config as cfgmod
        cfg = cfgmod.load() or {}
        prof = str((cfg.get("profiles") or {}).get("active") or "").strip()
        if prof:
            return prof
    except Exception:
        pass
    return "default"


def set_active_profile(profile: str) -> None:
    """Синхронизировать профиль action-магазина напоминаний с ядром."""
    global _active_profile
    _active_profile = str(profile or "default").strip() or "default"
    if _store is not None:
        _store.profile = _active_profile


def get_store() -> ReminderStore:
    global _store
    prof = _resolve_active_profile()
    if _store is None:
        _store = ReminderStore(DATA_DIR / "reminders.db", profile=prof)
    elif _store.profile != prof:
        _store.profile = prof
    return _store


def _details_add(args: dict) -> list[str]:
    ts = parse_due(args.get("due", ""))
    when = fmt_local(ts) if ts else str(args.get("due"))
    return [f"Напомнить: {args.get('text', '')}", f"Когда: {when}"]


def add_reminder(text: str, due: str) -> str:
    """Поставить напоминание в указанное время."""
    text = str(text or "").strip()
    if not text:
        return "Ошибка: текст напоминания пуст."
    ts = parse_due(due)
    if ts is None:
        return ("Ошибка: не удалось распознать время. Передавай время в формате ISO "
                "«ГГГГ-ММ-ДДTЧЧ:ММ» (например 2026-10-27T18:30), либо относительный "
                "«+30m» / «+2h» / «+1d», либо «18:30».")
    rid = get_store().add(text, ts)
    return f"Напоминание №{rid} установлено на {fmt_local(ts)}: «{text}»."


def _details_delete(args: dict) -> list[str]:
    r = get_store().get(int(args.get("reminder_id", 0) or 0))
    if r:
        return [f"Напоминание №{r['id']}: «{r['text']}» ({fmt_local(r['due_ts'])})"]
    return [f"№{args.get('reminder_id')}"]


def list_reminders() -> str:
    """Список активных напоминаний."""
    items = get_store().pending()
    if not items:
        return "Активных напоминаний нет."
    lines = [f"Активных напоминаний: {len(items)}:"]
    for r in items:
        lines.append(f"  №{r['id']} — {fmt_local(r['due_ts'])} — «{r['text']}»")
    return "\n".join(lines)


def delete_reminder(reminder_id: int) -> str:
    """Удалить напоминание по номеру."""
    try:
        rid = int(reminder_id)
    except (TypeError, ValueError):
        return "Ошибка: укажи номер напоминания (reminder_id)."
    if get_store().delete(rid):
        return f"Напоминание №{rid} удалено."
    return f"Напоминание №{rid} не найдено. Посмотри список через list_reminders."


# ---------------------------------------------------------------- единый фасад `reminders` (v0.34.0)
# Оптимизация количества: 3 действий объединены в ОДНО `reminders`.

def reminders(action: str = "list", text: str = "", due: str = "", reminder_id: int = 0) -> str:
    """Единый фасад напоминаний. add — safe, delete — confirm."""
    a = str(action or "list").strip().lower()
    if a in ("list", "list_reminders"):
        return list_reminders()
    if a in ("add", "add_reminder"):
        return add_reminder(text, due)
    if a in ("delete", "delete_reminder"):
        return delete_reminder(int(reminder_id or 0))
    return (f"Reminders: неизвестное под-действие «{a}». "
            "Доступны: add, list, delete.")


def _reminders_risk(a: dict) -> str:
    return "confirm" if str(a.get("action", "")).strip().lower() == "delete" else "safe"


register(Action(
    name="reminders",
    description="Напоминания Ноя: add (ставить), list (показать), delete (удалить).",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "add/list/delete.", "default": "list"},
            "text": {"type": "string", "description": "Текст напоминания."},
            "due": {"type": "string", "description": "Время: ISO, +30m, +2h, +1d, 18:30."},
            "reminder_id": {"type": "integer", "description": "Номер для delete."},
        },
        "required": [],
    },
    risk=_reminders_risk,
    func=reminders,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'list')}",
                          f"Текст: {a.get('text', '')}",
                          f"Время: {a.get('due', '')}",
                          f"id: {a.get('reminder_id', 0)}"],
))
