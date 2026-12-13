from __future__ import annotations

from noah.cores import (
    CORE_REGISTRY,
    GATEWAY_CORE,
    INDEX_CORE,
    MAIN_CORE,
    REMOTE_CORE,
    SELFDEV_CORE,
    SUPERVISOR_CORE,
    USAGE_CORE,
    VOICE_CORE,
    all_cores,
    core_statuses,
    cores_report_text,
    get_core,
)


def test_core_registry_contains_required_three_cores():
    names = [core.name for core in all_cores()]
    # Required by architecture direction: main, self-development, supervisor.
    assert names[:3] == ["main", "supervisor", "selfdev"]
    # Additional cores are allowed when a boundary is justified.
    assert "usage" in names
    assert "remote" in names
    assert "gateway" in names
    assert "index" in names
    assert "voice" in names
    assert len(names) == 8


def test_required_cores_are_process_isolated():
    assert MAIN_CORE.process_isolated is True
    assert SUPERVISOR_CORE.process_isolated is True
    assert SELFDEV_CORE.process_isolated is True
    assert USAGE_CORE.process_isolated is True
    assert REMOTE_CORE.process_isolated is True
    # In-process lifecycle services are also explicit cores.
    assert GATEWAY_CORE.process_isolated is False
    assert INDEX_CORE.process_isolated is False
    assert VOICE_CORE.process_isolated is False


def test_core_registry_lookup_and_status_shape():
    core = get_core("selfdev")
    assert core is SELFDEV_CORE
    assert get_core("missing") is None

    statuses = core_statuses()
    assert len(statuses) == len(CORE_REGISTRY)
    for payload in statuses:
        assert payload["name"]
        assert payload["role"]
        assert payload["entrypoint"]
        assert isinstance(payload["owns"], list)
        # health is optional but our built-ins provide it
        assert "health" in payload
        assert isinstance(payload["health"], dict)
        assert "ok" in payload["health"]


def test_core_entrypoints_point_to_real_modules():
    assert MAIN_CORE.entrypoint == "noah.core:main"
    assert SUPERVISOR_CORE.entrypoint == "noah.supervisor_worker:main"
    assert SELFDEV_CORE.entrypoint == "noah.selfdev_evolution_worker:main"
    assert USAGE_CORE.entrypoint == "noah.selfdev_worker:main"
    assert REMOTE_CORE.entrypoint == "noah.remote:main"


def test_cores_report_text_contains_registry_entries():
    report = cores_report_text(probe_health=False)
    assert "Ядра Ноя" in report
    for name in ("main", "supervisor", "selfdev", "usage", "remote"):
        assert name in report
    assert "entrypoint:" in report


def test_cores_status_bus_handler_returns_report():
    from noah.core_message_runtime import process_non_chat_message

    class _Mem:
        def add(self, *args, **kwargs):
            return None

    class _Core:
        _memory = _Mem()
        _scoped_mem = None
        _profile = "default"
        _handlers = {}
        _action_execute = None

    result = process_non_chat_message(
        _Core(),
        {"type": "cores.status", "content": {"probe_health": False}},
        "cores.status",
        {"probe_health": False},
        None,
        None,
        True,
        journal_log=lambda *args, **kwargs: None,
        path_class=__import__("pathlib").Path,
        datetime_module=__import__("datetime").datetime,
        clip_store_class=object,
        screen_reader=lambda *args, **kwargs: "",
    )
    assert result["status"] == "ok"
    assert result["type"] == "cores.status"
    names = [c["name"] for c in result["cores"]]
    for name in ("main", "supervisor", "selfdev", "usage", "remote", "index", "voice"):
        assert name in names
    assert "Ядра Ноя" in result["report"]


def test_core_cores_runtime_payload_shape():
    from noah.core_cores_runtime import cores_names, cores_status_payload

    payload = cores_status_payload(probe_health=False)
    assert payload["status"] == "ok"
    assert payload["type"] == "cores.status"
    assert isinstance(payload["report"], str)
    names = [c["name"] for c in payload["cores"]]
    assert names[:3] == ["main", "supervisor", "selfdev"]
    assert "index" in names and "voice" in names
    assert cores_names(probe_health=False) == names


def test_probe_runtime_status_supervisor_redacts_token(tmp_path):
    import json
    import os

    from noah.cores.runtime import probe_runtime_status

    # No metadata file
    res = probe_runtime_status("supervisor", data_dir=tmp_path)
    assert res["known"] is False
    assert res["reason"] == "ipc_metadata_missing"

    # Metadata exists: only safe fields returned.
    meta = {
        "protocol": "noah.supervisor",
        "protocol_version": 1,
        "host": "127.0.0.1",
        "port": 12345,
        "token": "SECRET_TOKEN_MUST_NOT_LEAK",
        "pid": os.getpid(),
        "core_pid": 999,
        "strict": True,
        "started_at": 1.0,
    }
    (tmp_path / "supervisor_ipc.json").write_text(json.dumps(meta), encoding="utf-8")
    res2 = probe_runtime_status("supervisor", data_dir=tmp_path)
    assert res2["known"] is True
    assert res2["pid_alive"] is True
    assert res2["port"] == 12345
    assert "token" not in res2
    assert "SECRET_TOKEN_MUST_NOT_LEAK" not in str(res2)


def test_cores_status_payload_probe_includes_runtime():
    from noah.core_cores_runtime import cores_status_payload

    payload = cores_status_payload(probe_health=True)
    main = [c for c in payload["cores"] if c["name"] == "main"][0]
    assert "runtime" in main
    assert main["runtime"]["pid_alive"] is True


def test_probe_runtime_status_selfdev_and_usage_meta(tmp_path):
    import json
    import os

    from noah.cores.runtime import probe_runtime_status

    # missing
    assert probe_runtime_status("selfdev", data_dir=tmp_path)["reason"] == "runtime_metadata_missing"
    assert probe_runtime_status("usage", data_dir=tmp_path)["reason"] == "runtime_metadata_missing"

    (tmp_path / "selfdev_evolution_runtime.json").write_text(json.dumps({
        "core": "selfdev", "kind": "evolution", "pid": os.getpid(),
        "profile": "default", "started_at": 1.0,
        "protocol": "noah.selfdev.evolution", "protocol_version": 1,
        "secret_should_not_exist": "nope",
    }), encoding="utf-8")
    (tmp_path / "selfdev_usage_runtime.json").write_text(json.dumps({
        "core": "usage", "kind": "usage_patterns", "pid": os.getpid(),
        "profile": "default", "started_at": 2.0,
        "protocol": "noah.selfdev", "protocol_version": 1,
    }), encoding="utf-8")

    s = probe_runtime_status("selfdev", data_dir=tmp_path)
    u = probe_runtime_status("usage", data_dir=tmp_path)
    assert s["known"] is True and s["pid_alive"] is True
    assert s["profile"] == "default"
    assert s["kind"] == "evolution"
    assert "secret_should_not_exist" not in s

    assert u["known"] is True and u["pid_alive"] is True
    assert u["kind"] == "usage_patterns"
