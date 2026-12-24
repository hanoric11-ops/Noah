import time
from types import SimpleNamespace

from noah.core_reminder_runtime import poll_due_reminders
from noah.reminders import ReminderStore


def test_due_and_archive_follow_active_profile(tmp_path):
    db = tmp_path / 'reminders.db'
    alice = ReminderStore(db, profile='alice')
    bob = ReminderStore(db, profile='bob')
    alice_id = alice.add('alice private', time.time() - 1)
    bob_id = bob.add('bob private', time.time() - 1)
    assert bob.get(alice_id) is None and not bob.delete(alice_id)
    bob.mark_done(alice_id)
    assert alice.get(alice_id)['done'] == 0
    sent, journal = [], []
    core = SimpleNamespace(_reminders=alice, _stats_payload=lambda: {'type': 'stats'})
    bus = SimpleNamespace(send=lambda msg, **_: sent.append(msg) or True)

    def poll():
        poll_due_reminders(core, bus, journal_log=lambda *a, **kw: journal.append(kw['detail']))

    poll()
    assert [m['id'] for m in sent if m['type'] == 'notify.show'] == [alice_id]
    assert 'bob private' not in str(sent) and 'alice private' not in str(journal)
    assert [r['id'] for r in bob.due()] == [bob_id]
    assert not bob.notifications() and bob.clear_notifications() == 0
    sent.clear()
    core._reminders = bob
    poll()
    assert [m['id'] for m in sent if m['type'] == 'notify.show'] == [bob_id]
    assert 'alice private' not in str(sent)
    assert not bob.complete_due(bob_id, 'bob')
    assert bob.clear_notifications() == 1 and len(alice.notifications()) == 1


def test_profile_rename_delete_moves_archive_and_pending_together(tmp_path):
    from time import time
    from noah.reminders import ReminderStore

    store = ReminderStore(tmp_path / "reminders.db", "alice")
    try:
        store.add("pending", time() + 600)
        store.notify("archive", "alice history")
        store.notify("archive", "bob history", profile="bob")
        store.rename_profile("alice", "alicia")
        assert not store.pending() and not store.notifications()
        store.profile = "alicia"
        assert [r["text"] for r in store.pending()] == ["pending"]
        assert [r["text"] for r in store.notifications()] == ["alice history"]
        assert store.delete_profile("alicia") == 1
        assert not store.pending() and not store.notifications()
        store.profile = "bob"
        assert [r["text"] for r in store.notifications()] == ["bob history"]
    finally:
        store.close()
