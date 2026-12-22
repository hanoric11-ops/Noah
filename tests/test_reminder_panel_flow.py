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


def test_edit_updates_same_pending_reminder_and_rejects_stale_or_delivered_rows(tmp_path):
    import time
    from noah.core_reminder_runtime import mutate_reminder

    store = ReminderStore(tmp_path / 'reminders.db', profile='work')
    core = SimpleNamespace(_reminders=store)
    now = time.time()
    try:
        first_due = now + 1800.25
        rid = store.add('Old title', first_due)
        message = {'id': rid, 'profile': 'work', 'expected_text': 'Old title', 'expected_due_ts': first_due,
                   'text': 'Moved meeting', 'when': str(now + 3600)}

        def update(**fields):
            return mutate_reminder(core, 'reminders.update', {**message, **fields}, journal_log=lambda *_a, **_kw: None)

        assert not update(profile='personal')['ok']
        assert not update(when='NaN')['ok']
        assert not update(expected_due_ts=first_due + 1)['ok']
        assert not update(when=now - 5)['ok']
        assert store.get(rid)['text'] == 'Old title'
        assert update()['id'] == rid
        assert store.pending() == [{'id': rid, 'text': 'Moved meeting', 'due_ts': now + 3600}]
        assert update(text='Overwrite with stale copy')['reason'] == 'conflict'
        assert not store.notifications()
        store.mark_done(rid)
        assert not update(expected_text='Moved meeting', expected_due_ts=now + 3600)['ok']
        assert store.get(rid)['done'] == 1
        past_due = now - 3
        past = store.add('About to be delivered', past_due)
        assert not update(id=past, expected_due_ts=past_due, expected_text='About to be delivered')['ok']
        assert store.complete_due(past, 'work')
        assert len(store.notifications()) == 1
    finally:
        store.close()
