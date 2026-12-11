"""Действие mcp_bridge — стандартизированный MCP-доступ к инструментам Ноя."""
from __future__ import annotations

import json

from noah.actions.registry import Action, register
from noah.mcp_bridge import get_mcp_bridge


def mcp_bridge(action: str = "tools_list", tool_name: str = "",
               arguments_json: str = "", tier: str = "owner",
               confirmed: bool = False) -> str:
    """MCP-фасад поверх реестра действий Ноя."""
    bridge = get_mcp_bridge()
    act = str(action or "tools_list").strip().lower()

    if act == "tools_list":
        tools = bridge.list_tools(tier=tier)
        lines = [bridge.format_summary(tier=tier) + ":"]
        for t in tools[:40]:
            rk = (t.get("annotations") or {}).get("risk", "?")
            lines.append(f"- {t['name']} [{rk}] — {t['description'][:90]}")
        if len(tools) > 40:
            lines.append(f"… и ещё {len(tools) - 40} инструментов")
        return "\n".join(lines)

    if act == "describe":
        desc = bridge.describe_tool(tool_name, tier=tier)
        if not desc:
            return f"MCP-инструмент «{tool_name}» не найден или недоступен для уровня «{tier}»."
        return json.dumps(desc, ensure_ascii=False, indent=2)

    if act == "servers":
        servers = bridge.list_servers()
        lines = [f"Зарегистрированные MCP-серверы ({len(servers)}):"]
        for s in servers:
            lines.append(f"- {s['name']} [{s['transport']}] {s['endpoint']} — {s['description']}")
        return "\n".join(lines)

    if act == "call":
        args = {}
        if str(arguments_json or "").strip():
            try:
                args = json.loads(str(arguments_json))
                if not isinstance(args, dict):
                    return "MCP call: arguments_json должен быть JSON-объектом."
            except Exception as exc:
                return f"MCP call: ошибка разбора arguments_json ({exc})."
        res = bridge.call_tool(
            tool_name,
            args,
            tier=tier,
            confirmed=bool(confirmed),
        )
        texts = [c.get("text", "") for c in (res.get("content") or []) if isinstance(c, dict)]
        return "\n".join(texts) or json.dumps(res, ensure_ascii=False)

    return f"Неизвестное под-действие mcp_bridge: «{act}». Доступно: tools_list, describe, servers, call."


def _mcp_risk(args: dict) -> str:
    act = str((args or {}).get("action", "tools_list")).strip().lower()
    return "confirm" if act == "call" else "safe"


register(Action(
    name="mcp_bridge",
    description=(
        "MCP-слой (Model Context Protocol): список инструментов с JSON Schema (tools_list), "
        "описание схемы (describe), серверы (servers) и вызов (call)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["tools_list", "describe", "servers", "call"],
                "description": "Под-действие MCP-моста.",
            },
            "tool_name": {"type": "string", "description": "Имя MCP-инструмента."},
            "arguments_json": {"type": "string", "description": "JSON-аргументы для call."},
            "tier": {"type": "string", "enum": ["owner", "verified", "unverified"], "default": "owner"},
            "confirmed": {"type": "boolean", "default": False},
        },
        "required": ["action"],
    },
    risk=_mcp_risk,
    func=mcp_bridge,
))
