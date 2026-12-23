import json
from types import SimpleNamespace


def test_folder_rag_panel_and_actions_do_not_reuse_other_profiles_or_legacy(tmp_path, monkeypatch):
    from noah.actions import automation_pro
    from noah.core_handlers.search_agents import handle_search_agents
    from noah.folder_rag import FolderRAGStore

    monkeypatch.setattr("noah.DATA_DIR", tmp_path)
    monkeypatch.setattr(automation_pro, "DATA_DIR", tmp_path)
    monkeypatch.setattr("noah.paths.app_data_dir", lambda: tmp_path)
    active = ["alice"]
    monkeypatch.setattr("noah.config.load", lambda **kw: {"profiles": {"active": active[0]}})
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "notes.txt").write_text("апельсин синтетический маркер", encoding="utf-8")
    legacy = FolderRAGStore(tmp_path / "folder_rag.db")
    legacy.index_folder(folder)
    legacy.close()
    sent = []
    core = SimpleNamespace(_active_profile=lambda: active[0], _profile="alice")

    def panel(action, **fields):
        handle_search_agents(core, SimpleNamespace(send=sent.append),
                             {"action": action, **fields}, "search_agents.action")
        return json.loads(sent[-1]["message"])

    assert not panel("rag_query", query="апельсин")["hits"]
    panel("rag_add_folder", path=str(folder))
    assert json.loads(automation_pro.folder_rag(action="query", query="апельсин"))["hits"]
    active[0] = "bob"
    assert not panel("rag_query", query="апельсин")["hits"]
    assert not json.loads(automation_pro.folder_rag(action="query", query="апельсин"))["hits"]
    assert sent[-1]["profile"] == "bob"
    assert (tmp_path / "folder_rag.db").exists()


def test_rag_scope_override_and_lifecycle_keep_neighbor_and_documents(tmp_path, monkeypatch):
    from noah.actions import automation_pro
    from noah.folder_rag_profiles import (
        delete_profile_rag, folder_rag_scope, open_profile_rag, rename_profile_rag,
    )

    monkeypatch.setattr(automation_pro, "DATA_DIR", tmp_path)
    monkeypatch.setattr("noah.config.load", lambda **kw: {"profiles": {"active": "bob"}})
    docs = tmp_path / "docs"
    docs.mkdir()
    source = docs / "file.txt"
    source.write_text("синтетический маркер", encoding="utf-8")
    with open_profile_rag(tmp_path, "alice") as store:
        store.index_folder(docs)
    with folder_rag_scope("alice"):
        assert json.loads(automation_pro.folder_rag(action="list"))
    assert not json.loads(automation_pro.folder_rag(action="list"))
    rename_profile_rag(tmp_path, "alice", "alicia")
    rename_profile_rag(tmp_path, "alice", "alicia")  # retry after a later store failed
    with open_profile_rag(tmp_path, "alicia") as store:
        assert store.query("маркер")["hits"]
    with open_profile_rag(tmp_path, "bob") as store:
        store.index_folder(docs)
    delete_profile_rag(tmp_path, "alicia")
    with open_profile_rag(tmp_path, "alicia") as store:
        assert not store.query("маркер")["hits"]
    with open_profile_rag(tmp_path, "bob") as store:
        assert store.query("маркер")["hits"]
    assert source.read_text(encoding="utf-8") == "синтетический маркер"
