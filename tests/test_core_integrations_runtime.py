"""Tests for optional context and agent integration bootstrap."""
from __future__ import annotations

from types import SimpleNamespace


def test_initialize_integrations_binds_optional_services_in_order(monkeypatch, tmp_path):
    from noah import agents, context_manager, mcp_bridge, user_isolation
    from noah.core_integrations_runtime import initialize_integrations

    events = []
    compressor = object()
    scoped_memory = object()
    bridge = object()
    router = object()
    mind = object()
    memory = object()
    config = {"mind": {"enabled": True}}
    pool = SimpleNamespace(
        bind=lambda **ports: events.append(("bind", ports)),
    )
    monkeypatch.setattr(
        context_manager,
        "ContextCompressor",
        lambda: events.append(("compressor",)) or compressor,
    )
    monkeypatch.setattr(
        user_isolation,
        "ScopedMemoryManager",
        lambda **kwargs: events.append(("scoped_memory", kwargs)) or scoped_memory,
    )
    monkeypatch.setattr(
        mcp_bridge,
        "get_mcp_bridge",
        lambda: events.append(("mcp_bridge",)) or bridge,
    )
    monkeypatch.setattr(
        agents,
        "get_agent_pool",
        lambda: events.append(("agent_pool",)) or pool,
    )
    core = SimpleNamespace(
        _memory_db_path=tmp_path / "memory.db",
        _mind=mind,
        _profile="Alice",
        _memory=memory,
        _config=config,
        _router=router,
    )

    initialize_integrations(
        core,
        app_data_dir=lambda: events.append(("app_data_dir",)) or tmp_path,
    )

    expected_scoped_args = {
        "memory_db_path": tmp_path / "memory.db",
        "mind_dir": tmp_path / "mind",
        "default_profile": "Alice",
        "default_memory": memory,
        "default_mind": mind,
        "cfg": config,
    }
    expected_bind_args = {
        "router": router,
        "mind": mind,
        "mcp_bridge": bridge,
        "scoped_mem": scoped_memory,
    }
    assert events == [
        ("compressor",),
        ("app_data_dir",),
        ("scoped_memory", expected_scoped_args),
        ("mcp_bridge",),
        ("agent_pool",),
        ("bind", expected_bind_args),
    ]
    assert core._context_compressor is compressor
    assert core._scoped_mem is scoped_memory
    assert core._mcp_bridge is bridge
    assert core._agent_pool is pool


def test_initialize_integrations_keeps_optional_failures_isolated(monkeypatch):
    from noah import agents, context_manager, mcp_bridge, user_isolation
    from noah.core_integrations_runtime import initialize_integrations

    monkeypatch.setattr(
        context_manager,
        "ContextCompressor",
        lambda: (_ for _ in ()).throw(RuntimeError("compressor unavailable")),
    )
    monkeypatch.setattr(
        user_isolation,
        "ScopedMemoryManager",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("scope unavailable")),
    )
    monkeypatch.setattr(
        mcp_bridge,
        "get_mcp_bridge",
        lambda: (_ for _ in ()).throw(RuntimeError("MCP unavailable")),
    )
    pool = SimpleNamespace(
        bind=lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("bind unavailable")),
    )
    monkeypatch.setattr(agents, "get_agent_pool", lambda: pool)
    core = SimpleNamespace(
        _memory_db_path="memory.db",
        _mind=None,
        _profile="default",
        _memory=object(),
        _config={},
        _router=object(),
    )
    app_data_dir_calls = []

    initialize_integrations(
        core,
        app_data_dir=lambda: app_data_dir_calls.append(True),
    )

    assert core._context_compressor is None
    assert core._scoped_mem is None
    assert core._mcp_bridge is None
    # Existing behavior keeps the pool reference if bind itself raises.
    assert core._agent_pool is pool
    assert app_data_dir_calls == []
