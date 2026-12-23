"""Tests for profile resolution in the core profile runtime."""
from __future__ import annotations

from types import SimpleNamespace


def test_get_active_profile_preserves_configured_id_and_default():
    from noah.core_profile_runtime import get_active_profile

    core = SimpleNamespace(_config={"profiles": {"active": "work"}})
    assert get_active_profile(core) == "work"

    core._config = {"profiles": {}}
    assert get_active_profile(core) == "default"

    # Resolution returns the stored identifier verbatim; the safe public alias
    # is responsible for its historical fallback behavior.
    core._config = {"profiles": {"active": ""}}
    assert get_active_profile(core) == ""


def test_active_profile_safe_alias_falls_back_on_invalid_config_shape():
    from noah.core import NoahCore

    core = object.__new__(NoahCore)
    core._config = {"profiles": None}
    core._profile = "work"

    assert core._active_profile() == "work"


def test_active_language_uses_profile_resolution_and_voice_fallback(monkeypatch):
    from noah import i18n
    from noah.core_profile_runtime import active_language

    config = {"voice": {"language": "fr"}}
    core = SimpleNamespace(_config=config, _profile="work")
    calls = []
    monkeypatch.setattr(
        i18n,
        "get_language",
        lambda cfg, profile=None: calls.append((cfg, profile)) or "en",
    )

    assert active_language(core) == "en"
    assert calls == [(config, "work")]

    def _broken_get_language(*_args, **_kwargs):
        raise RuntimeError("language service unavailable")

    monkeypatch.setattr(i18n, "get_language", _broken_get_language)
    assert active_language(core) == "fr"

    core._config = {"voice": {"language": "  "}}
    assert active_language(core) == "ru"


def _two_profiles(memory=None):
    core = SimpleNamespace(
        _config={"profiles": {"known": ["alice", "bob"], "active": "bob",
                              "data": {"alice": {"user_name": "Alice"}, "bob": {"user_name": "Bob"}}}},
        _profile="bob", _memory=memory, _personal=None, _reminders=None,
        _profile_user_name=lambda: "Bob",
    )
    core._profiles_known = lambda: list(core._config["profiles"]["known"])
    return core


def test_rename_rejects_existing_destination_before_writing(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from noah.core_profile_runtime import edit_profile
    from noah.memory import Memory

    save = Mock()
    monkeypatch.setattr("noah.config.save", save)
    alice = Memory(tmp_path / "chat.db", "alice")
    bob = Memory(tmp_path / "chat.db", "bob")
    try:
        alice.add("user", "one")
        bob.add("user", "two")
        core = _two_profiles(alice)
        result = edit_profile(core, {"old": "alice", "new": "bob"}, journal_log=Mock())
        assert result["ok"] is False
        assert core._profiles_known() == ["alice", "bob"]
        assert core._config["profiles"]["data"]["bob"]["user_name"] == "Bob"
        assert alice.stats()["messages"] == bob.stats()["messages"] == 1
        save.assert_not_called()
    finally:
        alice.close()
        bob.close()


def test_delete_failure_keeps_profile_registered_for_retry(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from noah.core_profile_runtime import delete_profile
    from noah.memory import Memory

    save = Mock()
    monkeypatch.setattr("noah.config.save", save)
    alice = Memory(tmp_path / "chat.db", "alice")
    try:
        alice.add("user", "fixture")
        core = _two_profiles(alice)
        core._home_widgets_dir = tmp_path
        with monkeypatch.context() as fail:
            fail.setattr(alice, "delete_profile", Mock(side_effect=OSError("fixture")))
            result = delete_profile(core, "alice", journal_log=Mock())
        assert result["ok"] is False and "alice" in result["known"]
        assert alice.stats()["messages"] == 1
        save.assert_not_called()
        assert delete_profile(core, "alice", journal_log=Mock())["ok"] is True
        assert core._profiles_known() == ["bob"]
        assert alice.stats()["messages"] == 0
    finally:
        alice.close()


def test_profile_bus_mutations_do_not_wait_for_inflight_chat():
    from threading import Lock
    from unittest.mock import Mock
    from noah.core_handlers.profiles import handle_profiles

    core = _two_profiles()
    core._active_profile = lambda: "bob"
    core._chat_lock = Lock()
    core._switch_profile = Mock(return_value={"profile": "alice"})
    core._edit_profile = Mock()
    core._delete_profile = Mock()
    sent = []
    bus = SimpleNamespace(send=sent.append)
    switch = {"type": "profile.switch", "name": "alice"}
    with core._chat_lock:
        for message in (switch, {"type": "profiles.edit"}, {"type": "profiles.delete"}):
            handle_profiles(core, bus, message)
        assert all(packet["busy"] and packet["active"] == "bob" for packet in sent)
        assert [p["type"] for p in sent] == ["profile.changed", "profiles.edited", "profiles.deleted"]
        for mutation in (core._switch_profile, core._edit_profile, core._delete_profile):
            mutation.assert_not_called()
    handle_profiles(core, bus, switch)
    core._switch_profile.assert_called_once_with("alice")
    assert sent[-1]["profile"] == "alice"


def test_direct_chat_holds_profile_guard_against_bus_switch(monkeypatch):
    from threading import Event, Lock, RLock, Thread
    from unittest.mock import Mock
    from noah.core import NoahCore
    from noah.core_handlers.profiles import handle_profiles

    core = _two_profiles()
    core._active_profile = lambda: "bob"
    core._chat_lock = Lock()
    core._profile_chat_lock = RLock()
    core._switch_profile = Mock(return_value={"profile": "alice"})
    entered, finish = Event(), Event()

    def request(*args, **kwargs):
        entered.set()
        return {"ok": finish.wait(5)}

    monkeypatch.setattr("noah.core._handle_message_runtime", request)
    thread = Thread(target=NoahCore.handle_message, args=(core, {"type": "chat"}))
    thread.start()
    sent = []
    switch = {"type": "profile.switch", "name": "alice"}
    try:
        assert entered.wait(5)
        assert not core._chat_lock.locked()  # Direct call, not desktop chat.
        handle_profiles(core, SimpleNamespace(send=sent.append), switch)
        assert sent[-1]["busy"] is True
        core._switch_profile.assert_not_called()
    finally:
        finish.set()
        thread.join(5)
    assert not thread.is_alive()
    handle_profiles(core, SimpleNamespace(send=sent.append), switch)
    core._switch_profile.assert_called_once_with("alice")


def test_partial_rename_reserves_destination_and_resumes_after_restart(tmp_path, monkeypatch):
    from copy import deepcopy
    from unittest.mock import Mock
    from noah.core_profile_runtime import delete_profile, edit_profile, switch_profile
    from noah.memory import Memory
    from noah.reminders import ReminderStore

    saved = {}
    monkeypatch.setattr("noah.config.save", lambda cfg: saved.update(deepcopy(cfg)))
    chat = Memory(tmp_path / "chat.db", "alice")
    reminders = ReminderStore(tmp_path / "reminders.db", "alice")
    destination = Memory(tmp_path / "chat.db", "alicia")
    try:
        chat.add("user", "fixture")
        reminders.notify("test", "archive")
        core = _two_profiles(chat)
        core._reminders = reminders
        core._home_widgets_dir = tmp_path
        core._profile_bindings = lambda: {}
        change = {"old": "alice", "new": "alicia"}
        with monkeypatch.context() as interruption:
            interruption.setattr(reminders, "rename_profile", Mock(side_effect=OSError("fixture")))
            result = edit_profile(core, change, journal_log=Mock())
        assert result["ok"] is False
        assert core._profiles_known() == ["alice", "bob"]
        assert destination.stats()["messages"] == 1
        assert reminders.notifications()[0]["text"] == "archive"
        # Recreate the runtime from saved configuration and the same SQLite files.
        runtime = _two_profiles(chat)
        runtime._config = deepcopy(saved)
        runtime._reminders = reminders
        runtime._home_widgets_dir = tmp_path
        runtime._profile_bindings = lambda: {}
        assert switch_profile(runtime, "alicia", journal_log=Mock())["busy"] is True
        assert delete_profile(runtime, "alice", journal_log=Mock())["ok"] is False
        assert edit_profile(runtime, {"old": "alice", "new": "other"}, journal_log=Mock())["ok"] is False
        assert edit_profile(runtime, change, journal_log=Mock())["ok"] is True
        assert runtime._profiles_known() == ["alicia", "bob"]
        assert not saved["profiles"].get("pending_rename")
        assert destination.stats()["messages"] == 1
        reminders.profile = "alicia"
        assert [r["text"] for r in reminders.notifications()] == ["archive"]
    finally:
        chat.close()
        destination.close()
        reminders.close()


def test_failed_final_config_write_keeps_rename_retryable(tmp_path, monkeypatch):
    from copy import deepcopy
    from unittest.mock import Mock
    from noah.core_profile_runtime import edit_profile
    from noah.memory import Memory

    saved = []
    fail_final = True

    def save(cfg):
        if fail_final and not cfg["profiles"].get("pending_rename"):
            raise OSError("synthetic final save error")
        saved.append(deepcopy(cfg))

    monkeypatch.setattr("noah.config.save", save)
    memory = Memory(tmp_path / "memory.db", "alice")
    try:
        memory.add("user", "fixture")
        core = _two_profiles(memory)
        core._home_widgets_dir = tmp_path
        change = {"old": "alice", "new": "alicia"}
        assert edit_profile(core, change, journal_log=Mock())["ok"] is False
        assert core._profiles_known() == ["alice", "bob"]
        assert core._config == saved[-1]
        fail_final = False
        assert edit_profile(core, change, journal_log=Mock())["ok"] is True
        assert saved[-1]["profiles"]["known"] == ["alicia", "bob"]
        memory.profile = "alicia"
        assert memory.stats()["messages"] == 1
    finally:
        memory.close()
