from types import SimpleNamespace

from noah.core_handlers.reminders import handle_reminders
from noah.reminders import ReminderStore, parse_due, parse_reminder_input


def test_reminder_suffix_is_portable_and_does_not_parse_the_task_as_time():
    task, clock = parse_reminder_input('Sitzung vom 25.10 vorbereiten · +15m')
    assert task == 'Sitzung vom 25.10 vorbereiten' and clock == '+15m'
    assert parse_due(clock) is not None
    assert parse_reminder_input('Preparar informe · 18:30') == ('Preparar informe', '18:30')
    assert parse_reminder_input('Проверить в 18:30 · 25:00')[1] is None
    task, clock = parse_reminder_input('напомни через 5 минут проверить почту')
    assert task == 'проверить почту' and clock == '+300s'


def test_reminder_mutations_and_archive_clear_do_not_follow_a_profile_switch(tmp_path):
    store = ReminderStore(tmp_path / 'reminders.db', profile='new')
    changes = []
    replies = []
    core = SimpleNamespace(_reminders=store, _stats_payload=lambda: {'type': 'stats'},
                           _reminder_mutate=lambda *args: changes.append(args) or {'ok': True})
    bus = SimpleNamespace(send=replies.append)
    try:
        store.notify('Title', 'Body')
        handle_reminders(core, bus, {'type': 'reminders.add', 'profile': 'old', 'request_id': 'old-1'})
        assert replies[0]['request_id'] == 'old-1' and replies[0]['profile'] == 'new'
        assert not changes and not replies[0]['ok']
        handle_reminders(core, bus, {'type': 'notifications.clear', 'profile': 'old'})
        assert len(store.notifications()) == 1
        assert replies[-1]['profile'] == 'new' and len(replies[-1]['items']) == 1
        handle_reminders(core, bus, {'type': 'reminders.add', 'profile': 'new', 'request_id': 'new-1'})
        assert len(changes) == 1 and replies[-3]['request_id'] == 'new-1' and replies[-3]['ok']
        handle_reminders(core, bus, {'type': 'notifications.clear', 'profile': 'new'})
        assert not store.notifications() and replies[-1]['cleared'] == 1
    finally:
        store.close()
