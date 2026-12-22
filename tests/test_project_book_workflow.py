from types import SimpleNamespace

from noah.core_handlers.personal import handle_personal
from noah.personal import PersonalStore
from noah.project_folders import project_folder_path


def test_project_folder_must_be_absolute_and_a_directory(tmp_path):
    file = tmp_path / "not-a-folder"
    file.touch()
    assert project_folder_path(str(tmp_path)) == str(tmp_path)
    for invalid in (None, "", ".", "https://example.com", str(file), str(tmp_path / "missing")):
        assert project_folder_path(invalid) is None


def test_project_rename_and_repoint_preserves_identity_and_scope(tmp_path):
    store = PersonalStore(tmp_path / "personal.db")
    pid = store.projects_add("Alpha", str(tmp_path), profile="one", strict=True)
    second = store.projects_add("Beta", str(tmp_path), profile="one", strict=True)
    assert pid > 0 and second > pid
    assert not store.projects_add("alpha", "/wrong", profile="one", strict=True)
    assert not store.projects_add("Beta", "/wrong", profile="one", item_id=pid)
    assert not store.projects_add("Other", "/wrong", profile="two", item_id=pid)
    relocated = tmp_path / "relocated"
    relocated.mkdir()
    assert store.projects_add("Alpha moved", str(relocated), "new note", profile="one", item_id=pid) == pid
    project = store.projects_find(str(pid), profile="one")
    assert (project["name"], project["path"], project["note"]) == ("Alpha moved", str(relocated), "new note")
    assert store.projects_delete(pid, profile="one")
    assert relocated.is_dir()
    assert not store.projects_add("Alpha", str(relocated), profile="one", item_id=pid)


def test_project_bus_rejects_requests_for_previous_profile(tmp_path):
    replies = []
    core = SimpleNamespace(_profile="current")
    bus = SimpleNamespace(send=replies.append)
    handle_personal(core, bus, {"profile": "previous", "rid": "stale", "id": 8},
                    "projects.delete", app_data_dir=lambda: tmp_path)
    assert replies[0]["kind"] == "projects" and replies[0]["rid"] == "stale"
    assert not replies[0]["ok"]
