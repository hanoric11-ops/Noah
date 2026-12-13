from __future__ import annotations

from noah.cores import (
    CORE_REGISTRY,
    MAIN_CORE,
    REMOTE_CORE,
    SELFDEV_CORE,
    SUPERVISOR_CORE,
    USAGE_CORE,
    all_cores,
    core_statuses,
    get_core,
)


def test_core_registry_contains_required_three_cores():
    names = [core.name for core in all_cores()]
    # Required by architecture direction: main, self-development, supervisor.
    assert names[:3] == ["main", "supervisor", "selfdev"]
    # Additional cores are allowed when a boundary is justified.
    assert "usage" in names
    assert "remote" in names
    assert len(names) == 5


def test_required_cores_are_process_isolated():
    assert MAIN_CORE.process_isolated is True
    assert SUPERVISOR_CORE.process_isolated is True
    assert SELFDEV_CORE.process_isolated is True
    assert USAGE_CORE.process_isolated is True
    assert REMOTE_CORE.process_isolated is True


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
    assert REMOTE_CORE.entrypoint == "noah.remote:main"
