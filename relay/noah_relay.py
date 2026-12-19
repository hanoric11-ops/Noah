#!/usr/bin/env python3
"""Лёгкий автономный VPS-релей для проекта «Ной».

Работает на минимальном VPS (512 МБ RAM) как единый HTTP + WebSocket сервер
на одном TCP-порту без тяжёлых зависимостей (чистый Python 3.11+ asyncio):
  • GET  /health           — статус релея для Docker/systemd/Caddy
  • WS   /ws/pc            — защищённый исходящий туннель от Ноя на ПК
                             (работает за любым домашним NAT без белого IP)
  • WS   /ws/mobile        — опциональный канал push-уведомлений на телефон
  • HTTP /*                — прозрачное проксирование HTTPS/HTTP-запросов
    и /n/<node_id>/*         мобильного приложения и браузера к Ною на ПК

Модель безопасности:
  1. ПК аутентифицируется по HMAC-SHA256 с challenge/nonce + окном свежести
     (секрет NOAH_RELAY_SECRET по сети не передаётся).
  2. Телефон передаёт сквозной токен Ноя (X-Noah-Token / Bearer / ?token=),
     который проверяется на самом ПК — релей никогда не хранит личные данные,
     память, ключи или файлы пользователя.
  3. Опционально можно задать NOAH_RELAY_CLIENT_KEY (доп. заголовок X-Relay-Key).

Запуск:
    NOAH_RELAY_SECRET="ваш-длинный-секрет" python3 relay/noah_relay.py --port 8780
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import collections
import hashlib
import hmac
import json
import os
import re
import tempfile
from pathlib import Path
import secrets
import signal
import struct
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

_WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
})


def compute_relay_auth_sig(
    secret: str,
    *,
    node_id: str,
    ts: float,
    nonce: str,
    challenge: str,
) -> str:
    """HMAC-SHA256 подпись рукопожатия ПК ↔ Релей."""
    msg = f"noah-relay-auth:{node_id}:{round(float(ts), 3)}:{nonce}:{challenge}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_relay_auth_frame(
    frame: dict[str, Any],
    *,
    secret: str,
    challenge: str,
    seen_nonces: dict[str, float],
    max_age_s: float = 120.0,
    now: float | None = None,
) -> tuple[bool, str, str]:
    """Проверить auth-фрейм туннеля ПК. Возвращает (ok, node_id, err)."""
    if not isinstance(frame, dict) or frame.get("type") != "relay.auth":
        return False, "", "Ожидался кадр relay.auth"
    node_id = str(frame.get("node_id") or "default").strip() or "default"
    if len(node_id) > 64 or not all(ch.isalnum() or ch in "-_." for ch in node_id):
        return False, "", "Недопустимый node_id"
    nonce = str(frame.get("nonce") or "").strip()
    sig = str(frame.get("sig") or "").strip().lower()
    if not nonce or not sig:
        return False, "", "Отсутствуют nonce или sig"
    try:
        ts_val = float(frame.get("ts"))
    except (TypeError, ValueError):
        return False, "", "Некорректный ts"

    cur = float(now if now is not None else time.time())
    if abs(cur - ts_val) > max(10.0, float(max_age_s)):
        return False, "", "Подпись рукопожатия просрочена (проверьте часы)"

    # Анти-replay
    stale = [k for k, exp in seen_nonces.items() if exp <= cur]
    for k in stale:
        seen_nonces.pop(k, None)
    nkey = f"{node_id}:{nonce}"
    if nkey in seen_nonces:
        return False, "", "Повторный nonce (replay)"

    expected = compute_relay_auth_sig(
        secret, node_id=node_id, ts=ts_val, nonce=nonce, challenge=challenge,
    )
    if not hmac.compare_digest(expected, sig):
        return False, "", "Неверная подпись HMAC"

    seen_nonces[nkey] = cur + max(60.0, float(max_age_s) * 2.0)
    return True, node_id, ""


# ---------------------------------------------------------------- RFC 6455 WS
class _WsConn:
    """Минимальный потокобезопасный (asyncio.Lock) RFC 6455 WebSocket поверх asyncio."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, max_size: int):
        self.reader = reader
        self.writer = writer
        self.max_size = max_size
        self._write_lock = asyncio.Lock()
        self.closed = False

    async def send_text(self, text: str) -> None:
        await self._send_frame(0x1, text.encode("utf-8"))

    async def send_json(self, obj: dict[str, Any]) -> None:
        await self.send_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

    async def send_pong(self, data: bytes = b"") -> None:
        await self._send_frame(0xA, data[:125])

    async def close(self, code: int = 1000, reason: str = "") -> None:
        if self.closed:
            return
        self.closed = True
        try:
            payload = struct.pack("!H", code) + reason.encode("utf-8")[:120]
            await self._send_frame(0x8, payload)
        except Exception:
            pass
        try:
            self.writer.close()
        except Exception:
            pass

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        n = len(payload)
        head = bytearray([0x80 | (opcode & 0x0F)])
        if n < 126:
            head.append(n)
        elif n < 65536:
            head.append(126)
            head.extend(struct.pack("!H", n))
        else:
            head.append(127)
            head.extend(struct.pack("!Q", n))
        async with self._write_lock:
            self.writer.write(bytes(head) + payload)
            await self.writer.drain()

    async def recv_text(self, timeout: float | None = None) -> str | None:
        """Прочитать очередное текстовое сообщение (прозрачно отвечая на ping)."""
        buf = bytearray()
        frag_opcode = None
        while True:
            coro = self._read_frame()
            frame = await (asyncio.wait_for(coro, timeout=timeout) if timeout else coro)
            if frame is None:
                return None
            fin, opcode, data = frame
            if opcode == 0x8:  # close
                self.closed = True
                return None
            if opcode == 0x9:  # ping
                await self.send_pong(data)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode in (0x1, 0x2):
                buf = bytearray(data)
                frag_opcode = opcode
            elif opcode == 0x0 and frag_opcode is not None:
                if len(buf) + len(data) > self.max_size:
                    raise ValueError("WebSocket frame too large")
                buf.extend(data)
            else:
                continue
            if fin:
                return buf.decode("utf-8", errors="replace")

    async def _read_frame(self) -> tuple[bool, int, bytes] | None:
        try:
            hdr = await self.reader.readexactly(2)
        except (asyncio.IncompleteReadError, ConnectionError):
            return None
        b1, b2 = hdr[0], hdr[1]
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", await self.reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await self.reader.readexactly(8))[0]
        if length > self.max_size:
            raise ValueError(f"Frame length {length} exceeds max_size {self.max_size}")
        mask = await self.reader.readexactly(4) if masked else b""
        data = await self.reader.readexactly(length) if length else b""
        if masked and data:
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        return fin, opcode, data


# ---------------------------------------------------------------- Сервер релея
class NoahRelayServer:
    """Асинхронный HTTP + WebSocket релей-сервер."""

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        port: int = 8780,
        secret: str = "",
        client_key: str = "",
        max_body_mb: int = 36,
        api_nodes: dict[str, str] | None = None,
        enrollment_file: Path | None = None,
        enrollment_limit: int = 100,
        request_timeout_s: float = 45.0,
        rate_limit_rpm: int = 240,
    ):
        self.api_nodes = api_nodes
        self.enrollment_file = enrollment_file
        self.enrollment_limit = enrollment_limit
        self.host = host
        self.port = int(port)
        self.secret = str(secret or "").strip() or secrets.token_urlsafe(32)
        self.secret_auto_generated = not bool(str(secret or "").strip())
        self.client_key = str(client_key or "").strip()
        self.max_body_bytes = max(1, int(max_body_mb)) * 1024 * 1024
        self.request_timeout_s = max(5.0, float(request_timeout_s))
        self.rate_limit_rpm = max(30, int(rate_limit_rpm))

        self.started_at = time.time()
        self._server: asyncio.AbstractServer | None = None
        self._active_writers: set[asyncio.StreamWriter] = set()
        self._pc_tunnels: dict[str, dict[str, Any]] = {}
        self._mobile_clients: dict[str, set[_WsConn]] = collections.defaultdict(set)
        self._pending: dict[str, dict[str, Any]] = {}
        self._seen_nonces: dict[str, float] = {}
        self._rate_buckets: dict[str, collections.deque[float]] = {}
        self._stats = {"http_proxied": 0, "ws_pushes": 0, "rejected_auth": 0, "rejected_rl": 0}

    @property
    def actual_port(self) -> int:
        if self._server and self._server.sockets:
            return int(self._server.sockets[0].getsockname()[1])
        return self.port

    def _allow_ip(self, peer_ip: str) -> bool:
        now = time.time()
        dq = self._rate_buckets.setdefault(peer_ip, collections.deque())
        cutoff = now - 60.0
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= self.rate_limit_rpm:
            self._stats["rejected_rl"] += 1
            return False
        dq.append(now)
        return True

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_conn,
            host=self.host,
            port=self.port,
            limit=self.max_body_bytes + 65536,
        )

    async def stop(self) -> None:
        for entry in list(self._pc_tunnels.values()):
            ws: _WsConn = entry["ws"]
            await ws.close(1001, "relay shutdown")
        self._pc_tunnels.clear()
        for conns in list(self._mobile_clients.values()):
            for ws in list(conns):
                await ws.close(1001, "relay shutdown")
        self._mobile_clients.clear()
        for w in list(self._active_writers):
            try:
                w.close()
            except Exception:
                pass
        self._active_writers.clear()
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=1.0)
            except Exception:
                pass
            self._server = None

    # ---------- HTTP разбор и ответ ----------
    async def _read_http_request(
        self, reader: asyncio.StreamReader
    ) -> tuple[str, str, dict[str, str], bytes] | None:
        try:
            raw_line = await asyncio.wait_for(reader.readline(), timeout=15.0)
        except Exception:
            return None
        if not raw_line:
            return None
        try:
            req_line = raw_line.decode("ascii", errors="replace").strip()
            parts = req_line.split(" ", 2)
            if len(parts) < 2:
                return None
            method = parts[0].upper()
            target = parts[1]
        except Exception:
            return None

        headers: dict[str, str] = {}
        for _ in range(128):
            line = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not line or line in (b"\r\n", b"\n"):
                break
            dec = line.decode("latin-1").rstrip("\r\n")
            if ":" in dec:
                k, _, v = dec.partition(":")
                headers[k.strip().lower()] = v.strip()

        body = b""
        if "content-length" in headers:
            try:
                clen = int(headers["content-length"])
            except ValueError:
                return None
            if clen < 0 or clen > self.max_body_bytes:
                raise ValueError(f"Payload too large ({clen} > {self.max_body_bytes})")
            if clen > 0:
                body = await asyncio.wait_for(reader.readexactly(clen), timeout=60.0)
        return method, target, headers, body

    async def _write_http_response(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        reason = {
            200: "OK", 201: "Created", 204: "No Content",
            400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
            404: "Not Found", 413: "Payload Too Large",
            429: "Too Many Requests", 502: "Bad Gateway",
            503: "Service Unavailable", 504: "Gateway Timeout",
        }.get(int(status), "OK")
        lines = [f"HTTP/1.1 {int(status)} {reason}"]
        clean_hdrs: dict[str, str] = {}
        for k, v in (headers or {}).items():
            kl = str(k).lower()
            if kl in _HOP_BY_HOP:
                continue
            clean_hdrs[str(k)] = str(v)
        clean_hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
        clean_hdrs["Content-Length"] = str(len(body))
        clean_hdrs["Connection"] = "close"
        clean_hdrs.setdefault("Cache-Control", "no-store")
        for k, v in clean_hdrs.items():
            lines.append(f"{k}: {v}")
        raw_head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1", errors="replace")
        writer.write(raw_head + body)
        await writer.drain()

    async def _write_json(
        self, writer: asyncio.StreamWriter, status: int, payload: dict[str, Any]
    ) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        await self._write_http_response(
            writer, status, {"Content-Type": "application/json; charset=utf-8"}, raw
        )

    def _check_client_key(
        self, headers: dict[str, str], query_str: str, *, method: str = "", path: str = "",
    ) -> bool:
        if not self.client_key:
            return True
        got = headers.get("x-relay-key", "")
        if not got and query_str:
            q = parse_qs(query_str)
            got = (q.get("relay_key") or [""])[0]
        if got and hmac.compare_digest(got, self.client_key):
            return True

        # A narrowly scoped Noah API credential can authenticate its own
        # per-key OpenAI route; the attached PC validates it before serving.
        # This lets OpenAI clients (which usually cannot add X-Relay-Key) use
        # the public relay without weakening other relay/mobile endpoints.
        auth = str(headers.get("authorization") or "").strip()
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not bearer.startswith("noah_") or len(bearer) < 40:
            return False
        if str(method or "").upper() not in ("GET", "POST"):
            return False
        segments = str(path or "").strip("/").split("/")
        if (len(segments) not in (6, 7) or segments[0] != "n" or not segments[1]
                or segments[2] != "k" or not segments[3] or segments[4] != "v1"):
            return False
        return (method.upper() == "GET" and len(segments) == 6 and segments[5] == "models") or (
            method.upper() == "POST" and len(segments) == 7
            and segments[5:] == ["chat", "completions"]
        )

    def _resolve_node_and_path(
        self, parsed_path: str, headers: dict[str, str], query_str: str
    ) -> tuple[str, str]:
        node = (headers.get("x-noah-node") or "").strip()
        if not node and query_str:
            q = parse_qs(query_str)
            node = str((q.get("node") or [""])[0]).strip()
        path = parsed_path or "/"
        if path.startswith("/n/"):
            rest = path[3:]
            seg, _, tail = rest.partition("/")
            if seg:
                node = unquote(seg)
                path = "/" + tail
        return (node or "default"), (path or "/")

    def _enroll_api_node(self, body: bytes) -> tuple[int, dict]:
        if self.enrollment_file is None or self.api_nodes is None:
            return 404, {"error": "enrollment_disabled"}
        if len(body) > 1024:
            return 413, {"error": "request_too_large"}
        try:
            payload = json.loads(body)
            secret = payload.get("secret") if isinstance(payload, dict) else None
            if not isinstance(secret, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", secret):
                raise ValueError
        except (UnicodeError, ValueError):
            return 400, {"error": "invalid_device_secret"}
        node = hashlib.sha256(b"noah-managed-api-v1\0" + secret.encode("ascii")).hexdigest()[:32]
        existing = self.api_nodes.get(node)
        if existing is not None:
            if not hmac.compare_digest(existing, secret):
                return 409, {"error": "device_conflict"}
            return 200, {"node": node}
        if len(self.api_nodes) >= self.enrollment_limit:
            return 429, {"error": "enrollment_limit"}
        updated = {**self.api_nodes, node: secret}
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                             dir=self.enrollment_file.parent) as handle:
                temp = Path(handle.name)
                json.dump(updated, handle)
                handle.flush()
                os.fsync(handle.fileno())
            temp.replace(self.enrollment_file)
        except OSError:
            if temp is not None:
                temp.unlink(missing_ok=True)
            return 503, {"error": "enrollment_storage_unavailable"}
        self.api_nodes[node] = secret
        return 201, {"node": node}

    async def _handle_conn(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._active_writers.add(writer)
        peer = writer.get_extra_info("peername")
        peer_ip = str(peer[0]) if isinstance(peer, tuple) and peer else "unknown"
        is_ws = False
        try:
            if not self._allow_ip(peer_ip):
                await self._write_json(writer, 429, {"ok": False, "error": "Слишком много запросов к релею."})
                return
            req = await self._read_http_request(reader)
            if req is None:
                return
            method, target, headers, body = req
            parsed = urlparse(target)

            if headers.get("upgrade", "").lower() == "websocket":
                is_ws = True
                await self._upgrade_and_route_ws(reader, writer, parsed, headers)
                return

            if parsed.path == "/health":
                await self._write_json(writer, 200, {
                    "ok": True,
                    "service": "noah-relay",
                    "nodes_online": len(self._pc_tunnels),
                    "uptime_s": round(time.time() - self.started_at, 1),
                    "stats": dict(self._stats),
                })
                return

            if method == "POST" and target == "/api/device/enroll":
                status, payload = self._enroll_api_node(body)
                await self._write_json(writer, status, payload)
                return

            if self.api_nodes is not None:
                node, path = self._resolve_node_and_path(parsed.path, {}, "")
                if (parsed.query or node not in self.api_nodes or parsed.path != f"/n/{node}{path}"
                        or (method, path) not in {("GET", "/v1/models"), ("POST", "/v1/chat/completions")}):
                    await self._write_json(writer, 404, {"error": "route_not_found"})
                    return
            elif not self._check_client_key(headers, parsed.query, method=method, path=parsed.path):
                await self._write_json(writer, 401, {"ok": False, "error": "Неверный X-Relay-Key."})
                return

            node_id, forward_path = self._resolve_node_and_path(parsed.path, headers, parsed.query)
            tunnel = self._pc_tunnels.get(node_id)
            if tunnel is None:
                await self._write_json(writer, 503, {
                    "ok": False,
                    "error": f"ПК Ноя (node={node_id}) сейчас не подключён к релею.",
                    "hint": "Проверьте работу Ноя на ПК или переключитесь в режим Telegram Bot API.",
                })
                return

            await self._proxy_http_to_pc(
                writer, tunnel,
                method=method,
                path=forward_path,
                query=parsed.query,
                headers=headers,
                body=body,
            )
        except ValueError as exc:
            try:
                await self._write_json(writer, 413, {"ok": False, "error": str(exc)})
            except Exception:
                pass
        except Exception:
            pass
        finally:
            self._active_writers.discard(writer)
            if not is_ws:
                try:
                    writer.close()
                except Exception:
                    pass

    async def _upgrade_and_route_ws(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        parsed,
        headers: dict[str, str],
    ) -> None:
        ws_key = headers.get("sec-websocket-key", "")
        if not ws_key:
            await self._write_json(writer, 400, {"ok": False, "error": "Missing Sec-WebSocket-Key"})
            writer.close()
            return
        accept = base64.b64encode(
            hashlib.sha1((ws_key + _WS_MAGIC).encode("ascii")).digest()
        ).decode("ascii")
        resp_head = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
        writer.write(resp_head)
        await writer.drain()

        ws = _WsConn(reader, writer, max_size=self.max_body_bytes + 4 * 1024 * 1024)
        if parsed.path == "/ws/pc":
            await self._serve_pc_tunnel(ws)
        elif parsed.path == "/ws/mobile" and self.api_nodes is None:
            await self._serve_mobile_ws(ws, parsed, headers)
        else:
            await ws.close(1008, "Unknown WebSocket path")

    async def _serve_pc_tunnel(self, ws: _WsConn) -> None:
        challenge = secrets.token_hex(16)
        await ws.send_json({"type": "relay.challenge", "nonce": challenge})

        raw_auth = await ws.recv_text(timeout=15.0)
        if raw_auth is None:
            await ws.close(1008, "Auth timeout")
            return
        try:
            auth_frame = json.loads(raw_auth)
        except Exception:
            await ws.close(1008, "Bad auth JSON")
            return

        if not isinstance(auth_frame, dict):
            await ws.close(1008, "Bad auth frame")
            return
        secret = self.secret
        if self.api_nodes is not None:
            node = auth_frame.get("node_id")
            secret = self.api_nodes.get(node, "") if isinstance(node, str) else ""
            if not secret:
                await ws.close(1008, "Unknown device")
                return
        ok, node_id, err = verify_relay_auth_frame(
            auth_frame,
            secret=secret,
            challenge=challenge,
            seen_nonces=self._seen_nonces,
        )
        if not ok:
            self._stats["rejected_auth"] += 1
            await ws.send_json({"type": "relay.auth_err", "error": err})
            await ws.close(1008, err[:80])
            return

        old = self._pc_tunnels.get(node_id)
        if old is not None and old["ws"] is not ws:
            try:
                await old["ws"].close(1000, "Replaced by new PC session")
            except Exception:
                pass

        tunnel_entry = {
            "ws": ws,
            "node_id": node_id,
            "connected_at": time.time(),
            "chunks": {},
        }
        self._pc_tunnels[node_id] = tunnel_entry
        await ws.send_json({"type": "relay.auth_ok", "node_id": node_id})

        try:
            while True:
                raw = await ws.recv_text(timeout=90.0)
                if raw is None:
                    break
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                mtype = str(msg.get("type") or "")
                if mtype == "relay.ping":
                    await ws.send_json({"type": "relay.pong", "ts": time.time()})
                    continue
                if mtype == "tunnel.http_resp":
                    rid = str(msg.get("req_id") or "")
                    pend = self._pending.get(rid)
                    if pend is not None:
                        pend["resp"] = msg
                        pend["event"].set()
                    continue
                if mtype == "tunnel.http_resp_chunk":
                    rid = str(msg.get("req_id") or "")
                    pend = self._pending.get(rid)
                    if pend is not None:
                        chunks = pend.setdefault("chunks", [])
                        chunks.append((int(msg.get("seq", 0)), str(msg.get("data_b64") or "")))
                        if msg.get("final"):
                            chunks.sort(key=lambda x: x[0])
                            full_b64 = "".join(c[1] for c in chunks)
                            pend["resp"] = {
                                "status": msg.get("status", 200),
                                "headers": msg.get("headers") or {},
                                "body_b64": full_b64,
                            }
                            pend["event"].set()
                    continue
                if mtype == "relay.push":
                    self._stats["ws_pushes"] += 1
                    for mws in list(self._mobile_clients.get(node_id, ())):
                        try:
                            await mws.send_json(msg.get("event") or msg)
                        except Exception:
                            self._mobile_clients[node_id].discard(mws)
        finally:
            if self._pc_tunnels.get(node_id) is tunnel_entry:
                self._pc_tunnels.pop(node_id, None)
            await ws.close(1000, "PC disconnected")

    async def _serve_mobile_ws(
        self, ws: _WsConn, parsed, headers: dict[str, str]
    ) -> None:
        if not self._check_client_key(headers, parsed.query):
            await ws.close(1008, "Invalid relay key")
            return
        node_id, _ = self._resolve_node_and_path(parsed.path, headers, parsed.query)
        self._mobile_clients[node_id].add(ws)
        await ws.send_json({
            "type": "relay.mobile_hello",
            "node_id": node_id,
            "pc_online": node_id in self._pc_tunnels,
        })
        try:
            while True:
                raw = await ws.recv_text(timeout=90.0)
                if raw is None:
                    break
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                if msg.get("type") == "relay.ping":
                    await ws.send_json({"type": "relay.pong", "pc_online": node_id in self._pc_tunnels})
        finally:
            self._mobile_clients[node_id].discard(ws)
            await ws.close(1000, "Mobile disconnected")

    async def _proxy_http_to_pc(
        self,
        writer: asyncio.StreamWriter,
        tunnel: dict[str, Any],
        *,
        method: str,
        path: str,
        query: str,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        req_id = uuid.uuid4().hex[:16]
        ev = asyncio.Event()
        pend: dict[str, Any] = {"event": ev, "resp": None}
        self._pending[req_id] = pend

        fwd_headers = {
            k: v for k, v in headers.items()
            if k not in _HOP_BY_HOP and k != "host"
        }
        frame = {
            "type": "tunnel.http_req",
            "req_id": req_id,
            "method": method,
            "path": path,
            "query": query,
            "headers": fwd_headers,
            "body_b64": base64.b64encode(body).decode("ascii") if body else "",
        }
        try:
            await tunnel["ws"].send_json(frame)
            await asyncio.wait_for(ev.wait(), timeout=self.request_timeout_s)
        except asyncio.TimeoutError:
            await self._write_json(writer, 504, {"ok": False, "error": "Таймаут ответа от ПК Ноя."})
            return
        except Exception as exc:
            await self._write_json(writer, 502, {"ok": False, "error": f"Туннель ПК оборвался: {exc}"})
            return
        finally:
            self._pending.pop(req_id, None)

        resp = pend.get("resp") or {}
        try:
            resp_body = base64.b64decode(str(resp.get("body_b64") or ""))
        except Exception:
            resp_body = b""
        self._stats["http_proxied"] += 1
        await self._write_http_response(
            writer,
            int(resp.get("status", 200)),
            dict(resp.get("headers") or {}),
            resp_body,
        )


async def _run_server(args: argparse.Namespace) -> None:
    api_nodes = None
    if args.api_nodes_file:
        with open(args.api_nodes_file, encoding="utf-8") as handle:
            api_nodes = json.load(handle)
        if not isinstance(api_nodes, dict) or any(
            not isinstance(secret, str) or len(secret) < 32 for secret in api_nodes.values()
        ):
            raise ValueError("Invalid API node registry")
    srv = NoahRelayServer(
        host=args.host,
        port=args.port,
        secret=args.secret,
        client_key=args.client_key,
        max_body_mb=args.max_body_mb,
        api_nodes=api_nodes,
        enrollment_file=Path(args.api_nodes_file) if args.open_enrollment else None,
        enrollment_limit=args.enrollment_limit,
    )
    await srv.start()
    print(f"[NoahRelay] Запущен на {args.host}:{srv.actual_port} (max_body={args.max_body_mb} МБ)")
    if srv.secret_auto_generated and api_nodes is None:
        print(f"[NoahRelay] ВНИМАНИЕ: NOAH_RELAY_SECRET не задан, сгенерирован временный: {srv.secret}")

    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_ev.set)
        except NotImplementedError:
            pass
    try:
        await stop_ev.wait()
    finally:
        await srv.stop()


def main() -> None:
    ap = argparse.ArgumentParser(description="Минимальный VPS-релей для Ноя (512 МБ RAM)")
    ap.add_argument("--host", default=os.environ.get("NOAH_RELAY_HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("NOAH_RELAY_PORT") or os.environ.get("PORT") or 8780))
    ap.add_argument("--secret", default=os.environ.get("NOAH_RELAY_SECRET", ""))
    ap.add_argument("--client-key", default=os.environ.get("NOAH_RELAY_CLIENT_KEY", ""))
    ap.add_argument("--max-body-mb", type=int, default=int(os.environ.get("NOAH_RELAY_MAX_MB") or 36))
    ap.add_argument("--api-nodes-file", default=os.environ.get("NOAH_RELAY_API_NODES_FILE", ""))
    ap.add_argument("--open-enrollment", action="store_true")
    ap.add_argument("--enrollment-limit", type=int, default=100)
    args = ap.parse_args()
    if args.open_enrollment and (not args.api_nodes_file or args.enrollment_limit < 1):
        ap.error("Open enrollment requires an API node registry and a positive limit")
    asyncio.run(_run_server(args))


if __name__ == "__main__":
    main()
