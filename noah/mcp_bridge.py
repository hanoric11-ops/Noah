"""Формальный MCP-слой (Model Context Protocol) поверх noah/actions (Этап 2).

Стандартизирует реестр действий Ноя по протоколу MCP (паттерн goose / open-jarvis):
  • ``tools/list``   — JSON-Schema инструменты с аннотациями риска и учётом access-tier;
  • ``tools/call``   — унифицированный вызов с защитой Human-in-the-loop (confirm);
  • ``handle_jsonrpc`` — JSON-RPC 2.0 диспетчер (initialize, ping, tools/list, tools/call);
  • реестр MCP-серверов с проверкой URL через ``noah.supervisor.is_host_allowed``.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass
from urllib.parse import urlparse

GUEST_TOOLS: frozenset[str] = frozenset({"web_search", "get_weather", "list_skills"})
VERIFIED_TOOLS: frozenset[str] = frozenset({"web_search", "get_weather", "list_skills", "job_search"})


def _allowed_for_tier(tier: str) -> frozenset[str] | None:
    t = str(tier or "owner").strip().lower()
    if t == "unverified":
        return GUEST_TOOLS
    if t == "verified":
        return VERIFIED_TOOLS
    return None  # owner — все инструменты реестра


@dataclass
class MCPServerConfig:
    name: str
    transport: str = "stdio"     # stdio | http
    endpoint: str = ""           # команда (для stdio) или URL (для http)
    description: str = ""
    enabled: bool = True
    added_at: float = 0.0


class MCPBridge:
    """Адаптер реестра действий Ноя и внешних/локальных MCP-серверов."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self):
        self._lock = threading.Lock()
        self._servers: dict[str, MCPServerConfig] = {
            "noah-builtin": MCPServerConfig(
                name="noah-builtin",
                transport="internal",
                endpoint="noah.actions.REGISTRY",
                description="Встроенный реестр инструментов Ноя",
                enabled=True,
                added_at=time.time(),
            )
        }

    # ------------------------------------------------------------ реестр серверов
    def register_server(
        self,
        name: str,
        *,
        transport: str = "stdio",
        endpoint: str = "",
        description: str = "",
    ) -> tuple[bool, str]:
        sname = str(name or "").strip()
        tr = str(transport or "stdio").strip().lower()
        ep = str(endpoint or "").strip()
        if not sname or len(sname) > 48:
            return False, "Некорректное имя MCP-сервера."
        if tr not in ("stdio", "http", "internal"):
            return False, f"Неподдерживаемый транспорт MCP: {tr}"
        if not ep:
            return False, "Не указан endpoint (команда или URL)."

        if tr == "http":
            parsed = urlparse(ep)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                return False, "Некорректный HTTP(S) URL для MCP-сервера."
            if host not in ("127.0.0.1", "localhost"):
                try:
                    from noah.supervisor import is_host_allowed
                    if not is_host_allowed(host):
                        return False, f"Хост «{host}» не разрешён надзирателем (ALLOWED_HOSTS)."
                except Exception:
                    return False, "Не удалось проверить хост через надзирателя."
        elif tr == "stdio":
            bad_chars = (";", "&", "|", "`", "$(", "\n", "\r")
            if any(ch in ep for ch in bad_chars):
                return False, "Команда stdio содержит запрещённые shell-символы."

        cfg = MCPServerConfig(
            name=sname,
            transport=tr,
            endpoint=ep,
            description=str(description or "").strip()[:200],
            enabled=True,
            added_at=time.time(),
        )
        with self._lock:
            self._servers[sname] = cfg
        return True, f"MCP-сервер «{sname}» ({tr}) зарегистрирован."

    def remove_server(self, name: str) -> bool:
        sname = str(name or "").strip()
        if sname == "noah-builtin":
            return False
        with self._lock:
            return self._servers.pop(sname, None) is not None

    def list_servers(self) -> list[dict]:
        with self._lock:
            return [asdict(s) for s in self._servers.values()]

    # ------------------------------------------------------------ MCP tools API
    def list_tools(self, *, tier: str = "owner") -> list[dict]:
        from noah.actions import REGISTRY
        allowed = _allowed_for_tier(tier)
        items: list[dict] = []
        for a in REGISTRY.values():
            if allowed is not None and a.name not in allowed:
                continue
            default_risk = a.risk_for({})
            items.append({
                "name": a.name,
                "description": a.description,
                "inputSchema": a.parameters,
                "annotations": {
                    "risk": default_risk if isinstance(a.risk, str) else "dynamic",
                    "readOnlyHint": default_risk == "safe" and isinstance(a.risk, str),
                    "destructiveHint": default_risk == "confirm",
                },
            })
        return items

    def describe_tool(self, name: str, *, tier: str = "owner") -> dict | None:
        tname = str(name or "").strip()
        for tool in self.list_tools(tier=tier):
            if tool["name"] == tname:
                return tool
        return None

    def call_tool(
        self,
        name: str,
        arguments: dict | None = None,
        *,
        tier: str = "owner",
        profile: str | None = None,
        confirmed: bool = False,
    ) -> dict:
        from noah.actions import REGISTRY, execute

        tname = str(name or "").strip()
        t_tier = str(tier or "owner").strip().lower()
        allowed = _allowed_for_tier(t_tier)
        if allowed is not None and tname not in allowed:
            return {
                "content": [{"type": "text", "text": f"Инструмент MCP «{tname}» запрещён для уровня «{t_tier}»."}],
                "isError": True,
                "meta": {"tier": t_tier, "denied": True},
            }

        action = REGISTRY.get(tname)
        if action is None:
            return {
                "content": [{"type": "text", "text": f"Неизвестный инструмент MCP: {tname}"}],
                "isError": True,
                "meta": {"tier": t_tier},
            }

        args = dict(arguments or {})
        if tname == "job_search" and profile:
            if t_tier in ("verified", "unverified") or not args.get("profile"):
                args["profile"] = profile

        risk = action.risk_for(args)
        if risk == "confirm" and not confirmed:
            return {
                "content": [{
                    "type": "text",
                    "text": f"Инструмент MCP «{tname}» требует подтверждения человека (risk=confirm).",
                }],
                "isError": True,
                "requiresConfirmation": True,
                "meta": {"risk": risk, "tier": t_tier},
            }

        out = str(execute(tname, args))
        return {
            "content": [{"type": "text", "text": out}],
            "isError": False,
            "meta": {"risk": risk, "tier": t_tier},
        }

    # ------------------------------------------------------------ JSON-RPC 2.0
    def handle_jsonrpc(
        self,
        request: dict,
        *,
        tier: str = "owner",
        profile: str | None = None,
        confirmed: bool = False,
    ) -> dict:
        req = dict(request or {})
        rpc_id = req.get("id")
        method = str(req.get("method", "") or "").strip()
        params = req.get("params") or {}

        if method == "initialize":
            try:
                from noah import __version__ as _ver
            except Exception:
                _ver = "0.37.2"
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}, "resources": {}},
                    "serverInfo": {"name": "noah-mcp-bridge", "version": str(_ver)},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {"tools": self.list_tools(tier=tier)},
            }
        if method == "tools/call":
            if not isinstance(params, dict) or not params.get("name"):
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": "Invalid params: expected {name, arguments}"},
                }
            res = self.call_tool(
                str(params.get("name", "")),
                params.get("arguments") if isinstance(params.get("arguments"), dict) else {},
                tier=tier,
                profile=profile,
                confirmed=bool(params.get("confirmed", confirmed)),
            )
            return {"jsonrpc": "2.0", "id": rpc_id, "result": res}
        if method == "resources/list":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "resources": [
                        {
                            "uri": f"mcp://server/{s['name']}",
                            "name": s["name"],
                            "description": s["description"],
                            "mimeType": "application/json",
                        }
                        for s in self.list_servers()
                    ]
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def format_summary(self, *, tier: str = "owner") -> str:
        tools = self.list_tools(tier=tier)
        servers = self.list_servers()
        safe_cnt = sum(1 for t in tools if (t.get("annotations") or {}).get("risk") == "safe")
        return (
            f"MCP-мост ({tier}): инструментов {len(tools)} "
            f"(безопасных: {safe_cnt}, с подтверждением/дин.: {len(tools) - safe_cnt}), "
            f"серверов: {len(servers)}"
        )


_GLOBAL_BRIDGE = MCPBridge()


def get_mcp_bridge() -> MCPBridge:
    return _GLOBAL_BRIDGE


def json_dumps_rpc(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)
