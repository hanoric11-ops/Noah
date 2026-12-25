"""Reminder-domain runtime boundary and compatibility tests."""
from __future__ import annotations

from types import SimpleNamespace


def test_reminder_mutation_keeps_core_parser_hook_and_responses(monkeypatch):
    from noah import core

    calls = []

    class _Store:
        def add(self, text, due_ts):
            calls.append(("add", text, due_ts))
            return 41

        def delete(self, reminder_id):
            calls.append(("delete", reminder_id))
            return reminder_id == 41

    fake_core = SimpleNamespace(
        _reminders=_Store(),
        _parse_when=lambda when: calls.append(("parse", when)) or 1234.5,
    )
    monkeypatch.setattr(core, "journal_log", lambda *_args, **_kwargs: None)

    added = core.NoahCore._reminder_mutate(
        fake_core,
        "reminders.add",
        {"text": "  чайник  ", "when": "+5m"},
    )
    removed = core.NoahCore._reminder_mutate(
        fake_core,
        "reminders.remove",
        {"id": 41},
    )

    assert added == {"ok": True, "id": 41, "message": "Напоминание #41 поставлено."}
    assert removed == {"ok": True, "message": "Напоминание удалено."}
    assert calls == [
        ("parse", "+5m"),
        ("add", "чайник", 1234.5),
        ("delete", 41),
    ]


def test_parse_when_preserves_core_time_patch_point(monkeypatch):
    from noah import core

    monkeypatch.setattr(core, "time", SimpleNamespace(time=lambda: 100.0))

    assert core.NoahCore._parse_when("+5m") == 400.0


def test_reminder_outbox_survives_restart_and_respects_active_profile(tmp_path):
    import time

    from noah.core_reminder_runtime import poll_due_reminders
    from noah.reminders import ReminderStore

    db = tmp_path / "reminders.db"
    core = SimpleNamespace(_stats_payload=lambda: {"type": "stats"})
    sent = []
    online = False

    def send(msg, *, queue_on_failure=True):
        if msg["type"] == "notify.show":
            assert not queue_on_failure
            if online:
                sent.append(msg)
            return online
        return online

    def poll(store):
        core._reminders = store
        poll_due_reminders(core, SimpleNamespace(send=send), journal_log=lambda *a, **kw: None)

    alice = ReminderStore(db, "alice")
    legacy_id = alice.notify("Existing history", "Do not replay")
    rid = alice.add("Check the oven", time.time() - 60)
    poll(alice)
    poll(alice)
    assert not alice.pending()
    assert len(alice.notifications()) == 2
    assert [item["id"] for item in alice.pending_notifications()] == [rid]
    alice.close()

    online = True
    bob = ReminderStore(db, "bob")
    poll(bob)
    assert not sent and not bob.notifications()
    bob.close()
    alice = ReminderStore(db, "alice")
    poll(alice)
    poll(alice)
    assert [(item["id"], item["text"]) for item in sent] == [(rid, "Check the oven")]
    assert not alice.pending_notifications()
    assert alice.notifications()[-1]["id"] == legacy_id
    alice.close()


def test_old_notifications_schema_is_migrated_without_replaying_history(tmp_path):
    import sqlite3

    from noah.reminders import ReminderStore

    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE notifications (id INTEGER PRIMARY KEY, ts REAL, title TEXT, text TEXT, profile TEXT)")
        conn.execute("INSERT INTO notifications VALUES (1, 100, 'Title', 'History', 'default')")
    store = ReminderStore(db)
    assert store.notifications()[0]["text"] == "History"
    assert store.pending_notifications() == []
    store.close()


def test_pending_delivery_moves_with_profile_and_is_cancelled_by_archive_clear(tmp_path):
    import time

    from noah.reminders import ReminderStore

    db = tmp_path / "reminders.db"
    store = ReminderStore(db, "old")
    rid = store.add("Moved reminder", time.time() - 1)
    assert store.complete_due(rid, "old")
    store.rename_profile("old", "new")
    assert not store.pending_notifications()
    store.close()
    store = ReminderStore(db, "new")
    assert [row["id"] for row in store.pending_notifications()] == [rid]
    assert store.clear_notifications() == 1
    assert not store.pending_notifications()
    assert store.get(rid)["done"] == 1
    store.close()


def test_durable_reminder_reaches_subscriber_over_real_local_hub(tmp_path):
    import asyncio
    import json
    import time

    import pytest

    websockets = pytest.importorskip('websockets')
    pytest.importorskip('websockets.sync.client')
    from noah import hub
    from noah.bus import BusClient
    from noah.core_reminder_runtime import poll_due_reminders
    from noah.reminders import ReminderStore

    path = tmp_path / 'reminders.db'
    core = SimpleNamespace(_stats_payload=lambda: {'type': 'stats'})

    def poll(bus):
        poll_due_reminders(core, bus, journal_log=lambda *a, **kw: None)

    offline = BusClient('ws://127.0.0.1:1', 'core')
    core._reminders = ReminderStore(path, 'work')
    try:
        rid = core._reminders.add('Check the oven', time.time() - 1)
        poll(offline)
        assert [event['id'] for event in core._reminders.pending_notifications()] == [rid]
    finally:
        core._reminders.close()

    async def exercise():
        server = await hub._serve(0)
        try:
            port = server.sockets[0].getsockname()[1]
            url = f'ws://127.0.0.1:{port}'
            async with websockets.connect(url) as subscriber:
                await subscriber.send(json.dumps({'type': 'auth', 'token': hub._TOKEN}))
                bus = BusClient(url, 'core')
                core._reminders = ReminderStore(path, 'work')
                bus.start()
                try:
                    deadline = asyncio.get_running_loop().time() + 5
                    while len(hub.CLIENTS) < 2 or not bus.connected:
                        assert asyncio.get_running_loop().time() < deadline, 'local hub not ready'
                        await asyncio.sleep(.01)
                    await asyncio.to_thread(poll, bus)
                    await asyncio.to_thread(poll, bus)
                    assert bus.send({'type': 'test.end'})
                    received = []
                    while True:
                        msg = json.loads(await asyncio.wait_for(subscriber.recv(), 5))
                        received.append(msg)
                        if msg['type'] == 'test.end':
                            break
                    notices = [msg for msg in received if msg['type'] == 'notify.show']
                    assert [(msg['id'], msg['profile'], msg['text']) for msg in notices] == [
                        (rid, 'work', 'Check the oven'),
                    ]
                    assert not core._reminders.pending_notifications()
                    assert len(core._reminders.notifications()) == 1
                finally:
                    await asyncio.to_thread(bus.stop)
                    core._reminders.close()
        finally:
            server.close()
            await server.wait_closed()

    asyncio.run(exercise())


def test_invalid_reminder_times_never_enter_store_or_outbox(tmp_path):
    import time
    import pytest
    from noah.core_reminder_runtime import mutate_reminder, parse_reminder_time, poll_due_reminders
    from noah.reminders import ReminderStore

    store = ReminderStore(tmp_path / 'reminders.db', 'alice')
    events = []
    core = SimpleNamespace(_reminders=store, _parse_when=lambda value: parse_reminder_time(value, time_module=time),
                           _stats_payload=lambda: {'type': 'stats'})
    log = lambda *_a, **_kw: None
    try:
        for value in ('25:65', '25.65', 'завтра в 25:00', 'NaN', float('inf'), 1e30, True, '+' + '9' * 5000 + 'd'):
            reply = mutate_reminder(core, 'reminders.add', {'text': 'invalid', 'when': value}, journal_log=log)
            assert not reply['ok'], value
        with pytest.raises(ValueError):
            store.add('invalid direct time', float('inf'))
        assert not store.pending() and not store.pending_notifications()
        reply = mutate_reminder(core, 'reminders.add', {'text': 'valid', 'when': time.time() - 1}, journal_log=log)
        assert reply['ok']
        bus = SimpleNamespace(send=lambda event, **_: events.append(event) or True)
        poll_due_reminders(core, bus, journal_log=log)
        poll_due_reminders(core, bus, journal_log=log)
        assert [(e['id'], e['text']) for e in events if e['type'] == 'notify.show'] == [(reply['id'], 'valid')]
    finally:
        store.close()


def test_reminder_time_preserves_elapsed_duration_and_explicit_offset_across_dst():
    import os
    import time
    from datetime import datetime

    import pytest
    from noah.reminders import parse_due

    if not hasattr(time, 'tzset'):
        pytest.skip('requires POSIX timezone switching')
    previous = os.environ.get('TZ')
    try:
        os.environ['TZ'] = 'EST5EDT,M3.2.0/2,M11.1.0/2'
        time.tzset()
        before_gap = datetime(2026, 3, 8, 1, 30).timestamp()
        assert parse_due('+2h', now_ts=before_gap) == before_gap + 7200
        assert parse_due('02:30', now_ts=before_gap) is None
        early = parse_due('2026-11-01T01:30:00-04:00')
        late = parse_due('2026-11-01T01:30:00-05:00')
        assert late - early == 3600
    finally:
        if previous is None:
            os.environ.pop('TZ', None)
        else:
            os.environ['TZ'] = previous
        time.tzset()
