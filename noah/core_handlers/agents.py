"""Application handlers for the agent pool, IPW telemetry, and MCP bridge."""
from __future__ import annotations

from typing import Any

from noah.paths import app_data_dir


def handle_agents(core: Any, bus: Any, message: dict) -> None:
    """Preserve the existing agent/IPW/MCP bus protocol."""
    msg_type = str(message.get("type", ""))
    if msg_type in ("agents.status", "agents.plan", "agents.run", "agents.cancel"):
        from noah.agents import AgentBudget, get_agent_pool
        from noah.ipw import get_tracker
        from noah.mcp_bridge import get_mcp_bridge
        from noah.user_isolation import resolve_memory_scope

        pool = getattr(core, "_agent_pool", None) or get_agent_pool()
        mcp = getattr(core, "_mcp_bridge", None) or get_mcp_bridge()
        scope = resolve_memory_scope(
            message,
            default_profile=getattr(core, "_profile", "default"),
            data_dir=app_data_dir(),
        )
        _cfg = getattr(core, "_config", None) or {}
        vbudget = float(((_cfg.get("brains") or {}).get("vram_budget_gb")) or 5.5)

        if msg_type == "agents.status":
            try:
                _lim = max(1, min(50, int(message.get("limit", 12) or 12)))
            except (TypeError, ValueError):
                _lim = 12
            snap = pool.status_snapshot(limit=_lim)
            ipw_s = get_tracker().summary(budget_gb=vbudget)
            mcp_tools = mcp.list_tools(tier=scope.tier)
            bus.send({
                "type": "agents.status",
                "ok": True,
                "pool": snap,
                "ipw": ipw_s,
                "mcp": {"tools_count": len(mcp_tools), "servers": mcp.list_servers()},
            })
            return

        if msg_type == "agents.plan":
            goal = str(message.get("goal", "") or "").strip()
            if not goal:
                bus.send({"type": "agents.result", "action": "plan", "ok": False,
                          "message": "Укажите цель задачи."})
                return
            try:
                _ms = max(0, int(message.get("max_steps", 0) or 0))
            except (TypeError, ValueError):
                _ms = 0
            task = pool.create_plan(
                goal,
                profile=scope.profile,
                tier=scope.tier,
                max_steps=_ms,
                use_llm=bool(message.get("use_llm", True)),
            )
            bus.send({"type": "agents.result", "action": "plan", "ok": True,
                      "task": task.to_dict()})
            return

        if msg_type == "agents.run":
            if scope.tier != "owner":
                bus.send({"type": "agents.result", "action": "run", "ok": False,
                          "message": "Запуск пула агентов разрешён только владельцу."})
                return
            goal = str(message.get("goal", "") or "").strip()
            if not goal:
                bus.send({"type": "agents.result", "action": "run", "ok": False,
                          "message": "Укажите цель задачи."})
                return
            try:
                _ms = max(0, int(message.get("max_steps", 0) or 0))
            except (TypeError, ValueError):
                _ms = 0
            task = pool.run_task(
                goal,
                profile=scope.profile,
                tier=scope.tier,
                budget=AgentBudget(
                    max_steps=_ms,
                    allow_confirm_actions=bool(message.get("allow_confirm", False)),
                ),
                use_llm=bool(message.get("use_llm", True)),
            )
            bus.send({"type": "agents.result", "action": "run",
                      "ok": task.status in ("done", "waiting_confirm"),
                      "task": task.to_dict()})
            bus.send({
                "type": "agents.status",
                "ok": True,
                "pool": pool.status_snapshot(limit=12),
                "ipw": get_tracker().summary(budget_gb=vbudget),
                "mcp": {"tools_count": len(mcp.list_tools(tier=scope.tier)),
                        "servers": mcp.list_servers()},
            })
            return

        if msg_type == "agents.cancel":
            if scope.tier != "owner":
                bus.send({"type": "agents.result", "action": "cancel", "ok": False,
                          "message": "Отмена задач пула разрешена только владельцу."})
                return
            tid = str(message.get("task_id", "") or "").strip()
            ok = pool.cancel_task(tid) if tid else False
            bus.send({"type": "agents.result", "action": "cancel", "ok": ok,
                      "task_id": tid,
                      "message": f"Задача {tid} отменена." if ok else "Задача не найдена."})
            return

    if msg_type == "ipw.status":
        from noah.ipw import get_tracker
        _cfg = getattr(core, "_config", None) or {}
        vbudget = float(((_cfg.get("brains") or {}).get("vram_budget_gb")) or 5.5)
        bus.send({"type": "ipw.status", "ok": True,
                  "summary": get_tracker().summary(budget_gb=vbudget),
                  "report": get_tracker().format_report(budget_gb=vbudget)})
        return

    if msg_type == "mcp.list":
        from noah.mcp_bridge import get_mcp_bridge
        from noah.user_isolation import resolve_memory_scope
        mcp = getattr(core, "_mcp_bridge", None) or get_mcp_bridge()
        scope = resolve_memory_scope(
            message,
            default_profile=getattr(core, "_profile", "default"),
            data_dir=app_data_dir(),
        )
        bus.send({
            "type": "mcp.list",
            "ok": True,
            "tier": scope.tier,
            "tools": mcp.list_tools(tier=scope.tier),
            "servers": mcp.list_servers(),
            "summary": mcp.format_summary(tier=scope.tier),
        })
        return

