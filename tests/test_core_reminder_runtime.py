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
