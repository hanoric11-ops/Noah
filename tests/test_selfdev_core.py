"""Контракт и изоляция отдельного ядра паттернов саморазвития."""
from __future__ import annotations

import datetime as dt
import os
import sqlite3


def test_usage_patterns_require_explicit_opt_in_by_default():
    from noah.config import DEFAULTS

    assert DEFAULTS["mind"]["usage_patterns"]["enabled"] is False
    assert DEFAULTS["mind"]["usage_patterns"]["monitor_os_apps"] is True
    assert DEFAULTS["mind"]["usage_patterns"]["idle_after_seconds"] == 120


def test_usage_pattern_core_is_opt_in_and_profile_scoped(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient

    disabled = SelfDevCoreClient(tmp_path, "Alice", enabled=False)
    assert disabled.record_usage("noah_function", "files_search") is False
    assert disabled.running is False
    assert disabled.db_path.exists() is False
    disabled.close()

    client = SelfDevCoreClient(tmp_path, "Alice", enabled=True)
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


def test_selfdev_usage_history_tracks_profile_switch_rename_and_delete(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient

    client = SelfDevCoreClient(tmp_path, "Alice", enabled=True)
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


def test_usage_pattern_core_rejects_paths_urls_and_unstructured_payloads(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient
    from noah.selfdev_worker import UsagePatternStore, _handle_request

    client = SelfDevCoreClient(tmp_path, "default", enabled=True)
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
