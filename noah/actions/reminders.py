"""Действия Ной: напоминания (Фаза 2)."""
from noah import DATA_DIR
from noah.actions import Action, register
from noah.reminders import ReminderStore, parse_due, fmt_local

_store: ReminderStore | None = None


def get_store() -> ReminderStore:
    global _store
    if _store is None:
        _store = ReminderStore(DATA_DIR / "reminders.db")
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


register(Action(
    name="add_reminder",
    description="Поставить напоминание. Время: ISO «ГГГГ-ММ-ДДTЧЧ:ММ», либо «+30m»/«+2h»/«+1d», либо «18:30», либо секунды.",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "О чём напомнить"},
            "due": {"type": "string", "description": "Когда: ISO-дата, +30m, +2h, 18:30 или секунды"},
        },
        "required": ["text", "due"],
    },
    risk="safe",
    func=add_reminder,
    details_fn=_details_add,
))

register(Action(
    name="list_reminders",
    description="Показать все активные напоминания.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=list_reminders,
))

register(Action(
    name="delete_reminder",
    description="Удалить напоминание по его номеру (id из списка).",
    parameters={
        "type": "object",
        "properties": {
            "reminder_id": {"type": "integer", "description": "Номер напоминания"},
        },
        "required": ["reminder_id"],
    },
    risk="confirm",
    func=delete_reminder,
    details_fn=_details_delete,
))
