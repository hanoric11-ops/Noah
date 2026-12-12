"""Optional context, isolation, and agent integrations for the core."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def initialize_integrations(
    core: Any,
    *,
    app_data_dir: Callable[..., Any],
) -> None:
    """Attach best-effort context, scoped-memory, MCP, and agent services."""
    self = core

    # Context compression and profile/user isolation are optional features.
    self._context_compressor = None
    self._scoped_mem = None
    try:
        from noah.context_manager import ContextCompressor
        self._context_compressor = ContextCompressor()
    except Exception:
        pass
    try:
        from noah.user_isolation import ScopedMemoryManager
        self._scoped_mem = ScopedMemoryManager(
            memory_db_path=self._memory_db_path,
            mind_dir=(app_data_dir() / "mind") if self._mind is not None else None,
            default_profile=self._profile,
            default_memory=self._memory,
            default_mind=self._mind,
            cfg=self._config,
        )
    except Exception:
        pass

    # The MCP bridge and AgentPool are independent optional integrations.
    self._mcp_bridge = None
    self._agent_pool = None
    try:
        from noah.mcp_bridge import get_mcp_bridge
        self._mcp_bridge = get_mcp_bridge()
    except Exception:
        pass
    try:
        from noah.agents import get_agent_pool
        self._agent_pool = get_agent_pool()
        self._agent_pool.bind(
            router=self._router,
            mind=self._mind,
            mcp_bridge=self._mcp_bridge,
            scoped_mem=self._scoped_mem,
        )
    except Exception:
        pass
