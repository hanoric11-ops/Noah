from types import SimpleNamespace

from noah.core_handlers.personal import handle_personal
from noah.personal import PersonalStore
from noah.ui.contact_search import filter_contacts


def test_contact_filter_searches_multiple_fields_and_formats():
    items = [{"id": 1, "name": "Zoë", "phone": "+358 (40) 123-45", "note": "Helsinki"},
             {"id": 2, "name": "Алёна", "email": "work@example.com"}]
    assert filter_contacts(items, "zoe helsinki") == items[:1]
    assert filter_contacts(items, "3584012345") == items[:1]
    assert filter_contacts(items, "алена example.com") == items[1:]
    assert filter_contacts(items, "", newest=True) == items[::-1]
    assert not filter_contacts(items, "absent")


def test_strict_contact_writes_do_not_overwrite_or_recreate(tmp_path):
    book = PersonalStore(tmp_path / "personal.db")
    cid = book.contacts_add("Aino", "1", profile="alice", strict=True)
    assert cid > 0
    assert book.contacts_add("AINO", "2", profile="alice", strict=True) == 0
    assert book.contacts_add("Aino", "3", profile="bob", item_id=cid, strict=True) == 0
    assert book.contacts_add("Aino renamed", "4", profile="alice", item_id=cid, strict=True) == cid
    assert book.contacts_delete(cid, profile="alice")
    assert book.contacts_add("Aino", "5", profile="alice", item_id=cid, strict=True) == 0
    assert book.contacts_list(profile="alice") == book.contacts_list(profile="bob") == []


def test_contact_requests_are_profile_guarded_and_correlated(tmp_path):
    operations, replies = [], []
    core = SimpleNamespace(_profile="bob", _personal_mutate=lambda kind, msg: (
        operations.append((kind, msg)) or {"kind": "contacts", "ok": True, "id": 7}),
        _personal_list=lambda kind: [], _stats_payload=lambda: {"type": "stats"})
    bus = SimpleNamespace(send=replies.append)
    handle_personal(core, bus, {"profile": "alice", "rid": "old"}, "contacts.add", app_data_dir=lambda: tmp_path)
    assert not operations and replies[-1]["rid"] == "old" and not replies[-1]["ok"]
    handle_personal(core, bus, {"profile": "bob", "rid": "new"}, "contacts.add", app_data_dir=lambda: tmp_path)
    assert len(operations) == 1
    assert replies[-3] == {"type": "personal.result", "kind": "contacts", "ok": True,
                           "id": 7, "rid": "new", "profile": "bob"}
    assert replies[-2]["profile"] == "bob"
