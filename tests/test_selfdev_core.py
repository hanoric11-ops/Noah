"""Контракт и изоляция отдельного ядра паттернов саморазвития."""
from __future__ import annotations

import datetime as dt
import os
import sqlite3


def test_usage_patterns_require_explicit_opt_in_by_default():
    from noah.config import DEFAULTS

    assert DEFAULTS["mind"]["usage_patterns"]["enabled"] is False
    assert DEFAULTS["mind"]["usage_patterns"]["paused"] is False
    assert DEFAULTS["mind"]["usage_patterns"]["monitor_os_apps"] is True
    assert DEFAULTS["mind"]["usage_patterns"]["excluded_apps"] == []
    assert DEFAULTS["mind"]["usage_patterns"]["idle_after_seconds"] == 120
    assert DEFAULTS["mind"]["usage_patterns"]["retention_days"] == 90


def test_usage_pattern_core_is_opt_in_and_profile_scoped(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient

    disabled = SelfDevCoreClient(tmp_path, "Alice", enabled=False)
    assert disabled.record_usage("noah_function", "files_search") is False
    assert disabled.running is False
    assert disabled.db_path.exists() is False
    disabled.close()

    client = SelfDevCoreClient(tmp_path, "Alice", enabled=True, monitor_os=True)
    try:
        assert client.record_usage("noah_function", "files_search") is True
        assert client.record_usage("noah_function", "files_search") is True
        assert client.record_usage("os_app", "firefox.exe", active_seconds=45) is True
        assert client.running is True
        assert client._proc is not None and client._proc.pid != os.getpid()

        items = client.summary()
        by_key = {(item["source"], item["subject_id"]): item for item in items}
        assert by_key[("noah_function", "files_search")]["uses"] == 2
        assert by_key[("os_app", "firefox.exe")]["active_seconds"] == 45
        assert by_key[("os_app", "firefox.exe")]["time_bucket"] in {
            "morning", "afternoon", "evening", "night",
        }
        assert all(
            not ({"arguments", "content", "title", "url", "path", "timestamp"} & item.keys())
            for item in items
        )

        other_profile = SelfDevCoreClient(tmp_path, "Bob", enabled=True)
        try:
            assert other_profile.db_path != client.db_path
            assert other_profile.summary() == []
        finally:
            other_profile.close()

        assert client.clear() is True
        assert client.summary() == []
        with sqlite3.connect(client.db_path) as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(usage_daily)")}
        assert columns == {
            "day", "time_bucket", "source", "subject_id", "event_count", "active_seconds",
        }
    finally:
        client.close()
    assert client.running is False
    assert client.record_usage("noah_function", "files_search") is False


def test_worker_drops_buffered_sampler_segment_when_collection_is_paused(tmp_path, monkeypatch):
    from io import BytesIO
    import json

    from noah import selfdev_worker
    from noah.selfdev_worker import UsagePatternStore

    class _Monitor:
        def __init__(self, callback, **_settings):
            self.callback = callback
            self._running = False

        @property
        def running(self):
            return self._running

        def start(self):
            self._running = True
            return True

        def stop(self, timeout_s=2.0):
            self._running = False
            # Simulate the real monitor flushing a buffered segment on stop.
            self.callback(
                "private.exe", 30, True, dt.datetime.now().astimezone(),
            )
            return True

    monkeypatch.setattr(selfdev_worker, "DesktopActivityMonitor", _Monitor)

    def request(request_id, command, payload):
        return {
            "protocol": "noah.selfdev",
            "version": 1,
            "id": request_id,
            "cmd": command,
            "payload": payload,
        }

    settings = {
        "enabled": True,
        "paused": False,
        "monitor_os_apps": True,
        "idle_after_seconds": 120,
        "retention_days": 30,
        "excluded_apps": [],
    }
    lines = [
        request(1, "configure", settings),
        request(2, "configure", {**settings, "paused": True}),
        request(3, "summary", {"limit": 10}),
        request(4, "shutdown", {}),
    ]
    input_stream = BytesIO(
        b"".join(json.dumps(line).encode("utf-8") + b"\n" for line in lines)
    )
    output_stream = BytesIO()
    store = UsagePatternStore(tmp_path / "worker-pause.sqlite3")
    try:
        selfdev_worker.serve(input_stream, output_stream, store)
    finally:
        store.close()

    responses = [json.loads(line) for line in output_stream.getvalue().splitlines()]
    assert all(response["ok"] for response in responses)
    assert responses[2]["result"]["items"] == []


def test_usage_client_applies_pause_monitor_exclusions_and_consent_live(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient

    client = SelfDevCoreClient(
        tmp_path,
        "Alice",
        enabled=True,
        monitor_os=True,
        excluded_apps=["Editor.EXE", "../invalid"],
    )
    try:
        assert client.excluded_apps == ("editor.exe",)
        assert client.record_usage("noah_function", "files_search") is True
        assert client.record_usage("os_app", "editor.exe", active_seconds=30) is False
        assert client.record_usage("os_app", "browser.exe", active_seconds=30) is True

        assert client.configure(paused=True) is True
        assert client.record_usage("noah_function", "files_search") is False
        assert any(item["subject_id"] == "files_search" for item in client.summary())

        assert client.configure(paused=False, monitor_os=False) is True
        assert client.record_usage("noah_function", "mind_action") is True
        assert client.record_usage("os_app", "browser.exe", active_seconds=5) is False
        assert client.configure(enabled=False) is True
        assert client.running is False
        assert client.summary() == []

        # Clearing is available even after consent has been revoked.
        assert client.clear() is True
        with sqlite3.connect(client.db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM usage_daily").fetchone()[0] == 0
    finally:
        client.close()


def test_selfdev_core_restarts_unresponsive_worker_and_keeps_committed_data(
    tmp_path, monkeypatch,
):
    from noah.selfdev_core import SelfDevCoreClient

    client = SelfDevCoreClient(
        tmp_path, "Alice", enabled=True, monitor_os=False,
    )
    try:
        assert client.record_usage("noah_function", "before_timeout") is True
        initial = client.summary()
        assert [item["subject_id"] for item in initial] == ["before_timeout"]
        old_process = client._proc
        assert old_process is not None

        real_exchange = client._exchange

        def _timeout_summary(command, payload, *, wait):
            if command == "summary":
                return None
            return real_exchange(command, payload, wait=wait)

        monkeypatch.setattr(client, "_exchange", _timeout_summary)
        assert client.summary() == []
        assert client._proc is None
        assert old_process.poll() is not None

        monkeypatch.undo()
        assert client.record_usage("noah_function", "after_restart") is True
        assert client._proc is not None and client._proc is not old_process
        items = client.summary()
        counts = {item["subject_id"]: item["uses"] for item in items}
        assert counts == {"before_timeout": 1, "after_restart": 1}
    finally:
        client.close()


def test_selfdev_usage_history_tracks_profile_switch_rename_and_delete(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient

    client = SelfDevCoreClient(tmp_path, "Alice", enabled=True, monitor_os=True)
    try:
        assert client.record_usage("noah_function", "files_search") is True
        assert client.summary()[0]["subject_id"] == "files_search"
        alice_path = client.db_path

        assert client.set_profile("Bob") is True
        assert client.summary() == []
        assert client.record_usage("os_app", "browser.exe", active_seconds=30) is True
        assert client.summary()[0]["subject_id"] == "browser.exe"
        bob_path = client.db_path
        assert bob_path != alice_path

        assert client.rename_profile("Bob", "Robert") is True
        assert client.db_path != bob_path
        assert bob_path.exists() is False
        assert client.summary()[0]["active_seconds"] == 30

        assert client.delete_profile("Robert") is True
        assert client.summary() == []
        assert client.set_profile("Alice") is True
        assert client.summary()[0]["subject_id"] == "files_search"
    finally:
        client.close()


def test_selfdev_worker_runtime_settings_gate_collection_and_app_monitoring(tmp_path):
    from io import BytesIO
    import json

    from noah.selfdev_worker import UsagePatternStore, serve

    def request(request_id, command, payload):
        return {
            "protocol": "noah.selfdev",
            "version": 1,
            "id": request_id,
            "cmd": command,
            "payload": payload,
        }

    base = {
        "enabled": False,
        "paused": False,
        "monitor_os_apps": True,
        "idle_after_seconds": 120,
        "retention_days": 30,
        "excluded_apps": ["Browser.EXE"],
    }
    lines = [
        request(1, "configure", base),
        request(2, "record_usage", {"source": "noah_function", "function_id": "files_search"}),
        request(3, "configure", {**base, "enabled": True, "paused": True}),
        request(4, "record_usage", {"source": "noah_function", "function_id": "files_search"}),
        request(5, "configure", {**base, "enabled": True, "paused": False}),
        request(6, "record_usage", {"source": "os_app", "app_id": "browser.exe", "active_seconds": 10}),
        request(7, "record_usage", {"source": "noah_function", "function_id": "mind_action"}),
        request(8, "configure", {
            **base, "enabled": True, "paused": False, "monitor_os_apps": False,
        }),
        request(9, "record_usage", {"source": "os_app", "app_id": "browser.exe", "active_seconds": 10}),
        request(10, "summary", {"limit": 10}),
        request(11, "shutdown", {}),
    ]
    input_stream = BytesIO(
        b"".join(json.dumps(line).encode("utf-8") + b"\n" for line in lines)
    )
    output_stream = BytesIO()
    store = UsagePatternStore(tmp_path / "worker-runtime.sqlite3")
    try:
        serve(input_stream, output_stream, store)
    finally:
        store.close()

    responses = [json.loads(line) for line in output_stream.getvalue().splitlines()]
    assert [item["ok"] for item in responses] == [
        True, False, True, False, True, False, True, True, False, True, True,
    ]
    assert responses[1]["error"] == "collection_disabled"
    assert responses[3]["error"] == "collection_disabled"
    assert responses[5]["error"] == "application_excluded"
    assert responses[8]["error"] == "app_monitoring_disabled"
    assert {item["subject_id"] for item in responses[9]["result"]["items"]} == {
        "mind_action",
    }


def test_main_core_records_function_id_without_arguments():
    from noah.core import NoahCore

    observed = []

    class _Recorder:
        def record_usage(self, source, identifier):
            observed.append((source, identifier))

    core = NoahCore.__new__(NoahCore)
    core._selfdev_usage = _Recorder()
    wrapped = core._track_action_usage(
        lambda name, arguments: (name, arguments.get("query")),
    )
    assert wrapped("web_search", {"query": "private words"}) == (
        "web_search", "private words",
    )
    assert observed == [("noah_function", "web_search")]


def test_core_reloads_usage_settings_into_live_client_and_local_engine():
    from types import SimpleNamespace

    from noah.core import NoahCore

    events = []

    class _Client:
        def __init__(self):
            self.updates = []

        def configure(self, **settings):
            self.updates.append(settings)
            events.append("worker")
            return True

        def summary(self, limit=30):
            return []

    class _Evolution:
        def __init__(self):
            self.updates = []

        def configure_usage_patterns(self, **settings):
            self.updates.append(settings)
            events.append("mind:on" if settings["enabled"] else "mind:off")

    client = _Client()
    evolution = _Evolution()
    core = NoahCore.__new__(NoahCore)
    core._profile = "Alice"
    core._selfdev_usage = client
    core._mind = SimpleNamespace(evolution=evolution)

    core._configure_usage_runtime({"mind": {"enabled": True, "usage_patterns": {
        "enabled": True,
        "paused": True,
        "monitor_os_apps": False,
        "idle_after_seconds": 300,
        "retention_days": 7,
        "excluded_apps": ["browser.exe"],
    }}})
    assert client.updates[-1] == {
        "enabled": True,
        "paused": True,
        "monitor_os": False,
        "idle_after_seconds": 300,
        "retention_days": 7,
        "excluded_apps": ["browser.exe"],
    }
    assert evolution.updates[-1]["enabled"] is True
    assert evolution.updates[-1]["retention_days"] == 7
    assert evolution.updates[-1]["usage_provider"] == client.summary

    core._configure_usage_runtime({"mind": {"enabled": False, "usage_patterns": {
        "enabled": True,
    }}})
    assert client.updates[-1]["enabled"] is False
    assert evolution.updates[-1]["enabled"] is False
    assert events[-2:] == ["mind:off", "worker"]


def test_core_clears_only_active_profile_usage_reflections():
    import threading
    from types import SimpleNamespace

    from noah.core import NoahCore

    cleared_profiles = []

    class _Client:
        def clear(self):
            return True

    class _Knowledge:
        def clear_usage_reflections(self, profile=None):
            cleared_profiles.append(profile)
            return 2

    core = NoahCore.__new__(NoahCore)
    core._profile = "Alice"
    core._selfdev_usage = _Client()
    core._mind = SimpleNamespace(
        evolution=SimpleNamespace(_busy=threading.Lock()),
        knowledge=_Knowledge(),
    )

    assert core._clear_usage_data() == (True, 2)
    assert cleared_profiles == ["Alice"]
    assert core._mind.evolution._busy.acquire(blocking=False) is True
    core._mind.evolution._busy.release()


def test_core_clears_usage_reflections_when_mind_module_is_disabled(tmp_path):
    from noah.core import NoahCore
    from noah.mind.memory import KnowledgeStore

    db_path = tmp_path / "mind" / "memory.db"
    knowledge = KnowledgeStore(db_path, profile="Alice")
    usage_reflection = knowledge.add_reflection(
        "usage_selfdev", "activity", "private usage-derived insight",
    )
    knowledge.close()

    class _Client:
        def clear(self):
            return True

    core = NoahCore.__new__(NoahCore)
    core._profile = "Alice"
    core._usage_data_dir = tmp_path
    core._selfdev_usage = _Client()
    core._mind = None

    assert core._clear_usage_data() == (True, 1)
    knowledge = KnowledgeStore(db_path, profile="Alice")
    try:
        assert usage_reflection not in {
            item["id"] for item in knowledge.reflections(limit=10)
        }
    finally:
        knowledge.close()


def test_usage_pattern_core_rejects_paths_urls_and_unstructured_payloads(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient
    from noah.selfdev_worker import UsagePatternStore, _handle_request

    client = SelfDevCoreClient(tmp_path, "default", enabled=True, monitor_os=True)
    assert client.record_usage("os_app", "/home/alice/private.exe") is False
    assert client.record_usage("os_app", "https://example.test/private") is False
    assert client.record_usage("noah_function", "files_search", active_seconds=4) is False
    assert client.running is False

    store = UsagePatternStore(tmp_path / "protocol.sqlite3")
    try:
        response, stop = _handle_request({
            "protocol": "noah.selfdev",
            "version": 1,
            "id": 1,
            "cmd": "record_usage",
            "payload": {
                "source": "noah_function",
                "function_id": "files_search",
                "arguments": "must not cross the core boundary",
            },
        }, store)
        assert response["ok"] is False
        assert response["error"] == "invalid_payload"
        assert stop is False
        assert store.summary() == []

        response, stop = _handle_request({
            "protocol": "noah.selfdev",
            "version": 1,
            "id": 2,
            "cmd": "record_usage",
            "payload": {
                "source": "os_app",
                "app_id": "browser",
                "active_seconds": 10 ** 500,
            },
        }, store)
        assert response["ok"] is False
        assert response["error"] == "invalid_payload"
        assert stop is False

        response, stop = _handle_request({
            "protocol": "noah.selfdev",
            "version": 1,
            "id": 2 ** 80,
            "cmd": "ping",
            "payload": {},
        }, store)
        assert response["ok"] is False
        assert response["error"] == "protocol_mismatch"
        assert response["id"] is None
        assert stop is False

        valid_function = {
            "protocol": "noah.selfdev",
            "version": 1,
            "id": 3,
            "cmd": "record_usage",
            "payload": {"source": "noah_function", "function_id": "files_search"},
        }
        response, stop = _handle_request(
            valid_function, store, collection_enabled=False,
        )
        assert response["error"] == "collection_disabled"
        assert stop is False

        valid_app = {
            "protocol": "noah.selfdev",
            "version": 1,
            "id": 4,
            "cmd": "record_usage",
            "payload": {"source": "os_app", "app_id": "browser", "active_seconds": 10},
        }
        response, stop = _handle_request(
            valid_app, store, monitor_os_enabled=False,
        )
        assert response["error"] == "app_monitoring_disabled"
        assert stop is False

        invalid_config = {
            "protocol": "noah.selfdev",
            "version": 1,
            "id": 5,
            "cmd": "configure",
            "payload": {
                "enabled": True, "paused": False, "monitor_os_apps": True,
                "idle_after_seconds": 120, "retention_days": 30,
                "excluded_apps": ["/home/private"],
            },
        }
        response, stop = _handle_request(invalid_config, store)
        assert response["error"] == "invalid_payload"
        assert stop is False
    finally:
        store.close()
        client.close()


def test_usage_store_keeps_only_daily_coarse_aggregates_and_prunes(tmp_path):
    from noah.selfdev_worker import UsagePatternStore

    store = UsagePatternStore(tmp_path / "usage.sqlite3", retention_days=7)
    local_tz = dt.datetime.now().astimezone().tzinfo
    today = dt.date.today()
    try:
        assert store._conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
        store.record(
            "noah_function", "mind_action", now=dt.datetime.combine(
                today, dt.time(9, 0), tzinfo=local_tz,
            ),
        )
        store.record(
            "noah_function", "mind_action", now=dt.datetime.combine(
                today, dt.time(10, 0), tzinfo=local_tz,
            ),
        )
        store.record(
            "noah_function", "old_action", now=dt.datetime.combine(
                today - dt.timedelta(days=20), dt.time(9, 0), tzinfo=local_tz,
            ),
        )
        store.prune(today=today)
        items = store.summary()
        assert items == [{
            "source": "noah_function",
            "subject_id": "mind_action",
            "time_bucket": "morning",
            "uses": 2,
            "active_seconds": 0,
            "days": 1,
        }]
    finally:
        store.close()
