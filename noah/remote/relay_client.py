"""Клиент исходящего VPS-туннеля для удалённого доступа к Ною вне LAN.

Ной на ПК открывает ИСХОДЯЩЕЕ WebSocket-подключение (wss:// или ws://) к вашему
VPS-релею (relay/noah_relay.py). Белый IP на домашнем роутере и проброс портов
не требуются. Все входящие через туннель HTTP-запросы повторно проверяются
локальным токеном шины (data/noah.token) с защитой от timing-attack и
опциональным списком доверенных устройств (trusted_devices).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import secrets
import threading
import time
import urllib.parse
from typing import Any

try:
    from websockets.sync.client import connect as _ws_connect
except Exception:  # pragma: no cover
    _ws_connect = None

CHUNK_BYTES = 384 * 1024  # 384 КБ чанк при передаче файлов через туннель


def relay_ws_url(raw_url: str) -> str:
    """Преобразовать адрес VPS-релея (wss://<host> или <host>:<port>) в ws(s)://<host>/ws/pc."""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "wss://" + s
    p = urllib.parse.urlparse(s)
    scheme = p.scheme.lower()
    if scheme == "https":
        scheme = "wss"
    elif scheme == "http":
        scheme = "ws"
    elif scheme not in ("ws", "wss"):
        return ""
    if not p.netloc:
        return ""
    path = (p.path or "").rstrip("/")
    if not path:
        path = "/ws/pc"
    elif not path.endswith("/ws/pc"):
        path = f"{path}/ws/pc"
    return urllib.parse.urlunparse((scheme, p.netloc, path, "", "", ""))


def external_api_relay_base(raw_url: str) -> str:
    """Reject obviously local or insecure relay URLs without contacting them."""
    import ipaddress

    try:
        parsed = urllib.parse.urlsplit(relay_http_base_url(raw_url))
        host = (parsed.hostname or "").lower().rstrip(".")
        _ = parsed.port
        if parsed.scheme != "https" or parsed.username is not None or not host:
            return ""
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".test", ".invalid")):
                return ""
        else:
            if not address.is_global or address.is_multicast:
                return ""
        return parsed.geturl()
    except ValueError:
        return ""


def relay_http_base_url(raw_url: str) -> str:
    """Публичный HTTP(S)-адрес VPS-релея для клиентов (телефон/браузер)."""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s
    p = urllib.parse.urlparse(s)
    scheme = p.scheme.lower()
    if scheme == "wss":
        scheme = "https"
    elif scheme == "ws":
        scheme = "http"
    if scheme not in ("http", "https") or not p.netloc:
        return ""
    path = (p.path or "").rstrip("/")
    if path.endswith("/ws/pc"):
        path = path[:-6]
    return urllib.parse.urlunparse((scheme, p.netloc, path, "", "", ""))


def extract_relay_host(raw_url: str) -> str:
    """Извлечь hostname из URL релея."""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "wss://" + s
    p = urllib.parse.urlparse(s)
    return str(p.hostname or "").strip().lower()


def compute_relay_auth_sig(
    secret: str,
    *,
    node_id: str,
    ts: float,
    nonce: str,
    challenge: str,
) -> str:
    """HMAC-SHA256 подпись для рукопожатия с relay/noah_relay.py."""
    msg = f"noah-relay-auth:{node_id}:{round(float(ts), 3)}:{nonce}:{challenge}".encode("utf-8")
    return hmac.new(str(secret).encode("utf-8"), msg, hashlib.sha256).hexdigest()


def build_auth_frame(
    secret: str,
    *,
    node_id: str = "default",
    challenge: str = "",
    ts: float | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    """Собрать подписанный кадр relay.auth без передачи секрета по сети."""
    nid = str(node_id or "default").strip() or "default"
    cur_ts = round(float(ts if ts is not None else time.time()), 3)
    nc = str(nonce or secrets.token_hex(12))
    sig = compute_relay_auth_sig(
        secret, node_id=nid, ts=cur_ts, nonce=nc, challenge=str(challenge or ""),
    )
    return {
        "type": "relay.auth",
        "node_id": nid,
        "ts": cur_ts,
        "nonce": nc,
        "sig": sig,
    }


def derive_app_preview_token(local_token: str) -> str:
    """Узкий токен только для песочницы превью /app/ (не даёт доступ к /api/*)."""
    if not local_token:
        return ""
    return hmac.new(
        str(local_token).encode("utf-8"),
        b"noah-app-preview-v1",
        hashlib.sha256,
    ).hexdigest()[:32]


def verify_tunnel_client_auth(
    *,
    path: str,
    query: str,
    headers: dict[str, str],
    local_token: str,
    trusted_devices: list[str] | tuple[str, ...] | None = None,
    method: str = "",
    require_trusted_device: bool = False,
    mobile_pairing=None,
) -> tuple[bool, int, str]:
    """Сквозная проверка токена устройства и опционального trusted_devices на ПК."""
    if not local_token:
        return False, 401, "Локальный токен Ноя не настроен"
    norm_hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    tok = norm_hdrs.get("x-noah-token", "").strip()
    if not tok:
        auth = norm_hdrs.get("authorization", "").strip()
        if auth.lower().startswith("bearer "):
            tok = auth[7:].strip()
    ptok = ""
    if not tok and query:
        q = urllib.parse.parse_qs(query)
        tok = str((q.get("token") or [""])[0]).strip()
        ptok = str((q.get("ptok") or [""])[0]).strip()
    if not tok and str(path or "").startswith("/app/"):
        raw_cookie = norm_hdrs.get("cookie", "")
        for part in raw_cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "noah_tok" and v:
                tok = v.strip()
                break

    ok_master = bool(tok and hmac.compare_digest(tok, local_token))

    # OpenAI-compatible Noah keys may pass through the public relay without
    # exposing the master device token. The local RemoteServer validates the
    # same key again; here we only allow the exact API routes/scopes needed.
    api_key_context = None
    auth = norm_hdrs.get("authorization", "").strip()
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    method = str(method or "").upper()
    request_path = str(path or "")
    scoped_key_id = ""
    if request_path.startswith("/k/"):
        key_id, sep, remainder = request_path[3:].partition("/")
        if sep and key_id and remainder.startswith("v1/"):
            scoped_key_id = key_id
            request_path = "/" + remainder
    api_route = request_path in ("/v1/models", "/v1/chat/completions")
    if not ok_master and bearer.startswith("noah_") and api_route:
        try:
            from noah.api_keys import authenticate as _authenticate_api_key
            api_key_context = _authenticate_api_key(bearer)
        except Exception:
            api_key_context = None
        required_scope = "models:read" if request_path == "/v1/models" else "chat:complete"
        expected_method = "GET" if request_path == "/v1/models" else "POST"
        if (api_key_context
                and (not scoped_key_id or hmac.compare_digest(
                    str(api_key_context.get("id") or ""), scoped_key_id))
                and required_scope in (api_key_context.get("scopes") or [])
                and method == expected_method):
            ok_master = True

    expected_ptok = derive_app_preview_token(local_token)
    ok_app_preview = bool(
        not ok_master
        and str(path or "").startswith("/app/")
        and ptok
        and expected_ptok
        and hmac.compare_digest(ptok, expected_ptok)
    )
    # QR enrollment stays local. Only a live LAN-enrolled token may use
    # the same narrow routes through a configured TLS tunnel.
    from noah.remote.pairing import mobile_route_allowed
    mobile_token = norm_hdrs.get("x-noah-token", "")
    if not mobile_token and path == "/":
        mobile_token = (urllib.parse.parse_qs(query).get("token") or [""])[0]
    ok_mobile = bool(mobile_pairing is not None and mobile_route_allowed(method, path)
                     and mobile_pairing.accepts(mobile_token))
    if not ok_master and not ok_app_preview and not ok_mobile:
        return False, 401, "Неверный или отсутствующий токен устройства (X-Noah-Token)"

    # A valid scoped API key is itself the authorization for this narrow API;
    # device allowlists apply to the device-token routes, not API clients.
    if api_key_context and ok_master:
        return True, 200, ""

    allowed_devs = [str(d).strip() for d in (trusted_devices or ()) if str(d).strip()]
    if require_trusted_device and not allowed_devs:
        return False, 403, "Список доверенных устройств пуст; доступ пульта закрыт"
    if allowed_devs:
        dev_id = norm_hdrs.get("x-noah-device-id", "").strip()
        if not dev_id and query:
            q_dev = urllib.parse.parse_qs(query)
            dev_id = str((q_dev.get("device_id") or q_dev.get("device") or [""])[0]).strip()
        if not dev_id or not any(hmac.compare_digest(dev_id, d) for d in allowed_devs):
            return False, 403, "Устройство не входит в список доверенных (trusted_devices)"

    return True, 200, ""


def register_relay_host(raw_url: str, who: str = "owner_relay") -> dict[str, Any]:
    """Явно разрешить хост VPS-релея в Надзирателе (если не заблокирован lock_whitelist)."""
    host = extract_relay_host(raw_url)
    if not host:
        return {"ok": False, "error": "Пустой или некорректный URL релея"}
    from noah.supervisor import add_allowed_host, is_host_allowed
    if is_host_allowed(host):
        return {"ok": True, "host": host, "already": True}
    return add_allowed_host(host, who=who)


class RelayTunnelClient:
    """Фоновый клиент исходящего туннеля Ной (ПК) → VPS-релей."""

    def __init__(
        self,
        *,
        url: str = "",
        secret: str = "",
        node_id: str = "default",
        local_port: int = 8800,
        local_token: str = "",
        trusted_devices: list[str] | None = None,
        require_trusted_device: bool = False,
        client_key: str = "",
        mobile_pairing=None,
        reconnect_min_s: float = 2.0,
        reconnect_max_s: float = 30.0,
    ) -> None:
        self.raw_url = str(url or "").strip()
        self.ws_url = relay_ws_url(self.raw_url)
        self.secret = str(secret or "").strip()
        self.node_id = str(node_id or "default").strip() or "default"
        self.local_port = int(local_port or 8800)
        self.local_token = str(local_token or "").strip()
        self.trusted_devices = list(trusted_devices or [])
        self.require_trusted_device = require_trusted_device is True
        self.client_key = str(client_key or "").strip()
        self.mobile_pairing = mobile_pairing
        self.reconnect_min_s = max(0.5, float(reconnect_min_s))
        self.reconnect_max_s = max(self.reconnect_min_s, float(reconnect_max_s))

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ws = None
        self._send_lock = threading.Lock()
        self.connected = False
        self.last_error = ""
        self.last_connected_ts = 0.0
        self.requests_proxied = 0
        self.bytes_rx = 0
        self.bytes_tx = 0

    def is_configured(self) -> bool:
        return bool(self.ws_url and self.secret)

    def reconfigure(
        self,
        *,
        url: str,
        secret: str,
        node_id: str = "default",
        local_port: int = 8800,
        local_token: str = "",
        trusted_devices: list[str] | None = None,
        require_trusted_device: bool | None = None,
        client_key: str = "",
    ) -> None:
        self.raw_url = str(url or "").strip()
        self.ws_url = relay_ws_url(self.raw_url)
        self.secret = str(secret or "").strip()
        self.node_id = str(node_id or "default").strip() or "default"
        self.local_port = int(local_port or 8800)
        if local_token:
            self.local_token = str(local_token).strip()
        if trusted_devices is not None:
            self.trusted_devices = list(trusted_devices)
        if require_trusted_device is not None:
            self.require_trusted_device = require_trusted_device is True
        self.client_key = str(client_key or "").strip()

    def start(self) -> bool:
        if not self.is_configured():
            self.last_error = "Не задан URL релея или секрет (remote.relay)"
            return False
        if _ws_connect is None:
            self.last_error = "websockets недоступен"
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="noah-relay-tunnel",
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        self.connected = False
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def status(self) -> dict[str, Any]:
        host = extract_relay_host(self.raw_url)
        host_allowed = False
        if host:
            try:
                from noah.supervisor import is_host_allowed
                host_allowed = bool(is_host_allowed(host))
            except Exception:
                host_allowed = False
        return {
            "configured": self.is_configured(),
            "connected": bool(self.connected),
            "require_trusted_device": self.require_trusted_device,
            "ws_url": self.ws_url,
            "public_url": relay_http_base_url(self.raw_url),
            "node_id": self.node_id,
            "host": host,
            "host_allowed": host_allowed,
            "last_error": self.last_error,
            "last_connected_ts": self.last_connected_ts,
            "requests_proxied": self.requests_proxied,
            "bytes_rx": self.bytes_rx,
            "bytes_tx": self.bytes_tx,
        }

    def push_event(self, event: dict[str, Any]) -> bool:
        """Отправить push-событие подключённым мобильным клиентам через релей."""
        ws = self._ws
        if not self.connected or ws is None:
            return False
        return self._send_json(ws, {"type": "relay.push", "event": dict(event or {})})

    def _send_json(self, ws, obj: dict[str, Any]) -> bool:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        with self._send_lock:
            try:
                ws.send(raw)
                self.bytes_tx += len(raw)
                return True
            except Exception:
                return False

    def handle_tunnel_http_request(self, frame: dict[str, Any]) -> list[dict[str, Any]]:
        """Обработать один tunnel.http_req локально и вернуть кадр(ы) ответа."""
        req_id = str(frame.get("req_id") or "")
        method = str(frame.get("method") or "GET").upper()
        path = str(frame.get("path") or "/")
        if not path.startswith("/"):
            path = "/" + path
        query = str(frame.get("query") or "")
        headers = dict(frame.get("headers") or {})
        body_b64 = str(frame.get("body_b64") or "")

        ok_auth, status_code, err_msg = verify_tunnel_client_auth(
            path=path,
            query=query,
            headers=headers,
            local_token=self.local_token,
            trusted_devices=self.trusted_devices,
            require_trusted_device=self.require_trusted_device,
            mobile_pairing=self.mobile_pairing if self.ws_url.startswith("wss://") else None,
            method=method,
        )
        if not ok_auth:
            err_body = json.dumps({"ok": False, "error": err_msg}, ensure_ascii=False).encode("utf-8")
            return [{
                "type": "tunnel.http_resp",
                "req_id": req_id,
                "status": status_code,
                "headers": {"Content-Type": "application/json; charset=utf-8",
                            "X-Noah-Relay-Auth": "denied"},
                "body_b64": base64.b64encode(err_body).decode("ascii"),
            }]

        # Per-key public URLs use /k/<key-id>/v1/...; strip the relay-only
        # key namespace before forwarding to the local OpenAI-compatible API.
        if path.startswith("/k/"):
            key_id, sep, remainder = path[3:].partition("/")
            if sep and key_id and remainder.startswith("v1/"):
                path = "/" + remainder

        try:
            body = base64.b64decode(body_b64) if body_b64 else b""
        except Exception:
            body = b""
        self.bytes_rx += len(body)

        target = f"{path}?{query}" if query else path
        fwd_hdrs = {
            str(k): str(v) for k, v in headers.items()
            if str(k).lower() not in ("host", "content-length", "connection", "transfer-encoding", "x-noah-via")
        }
        fwd_hdrs["X-Noah-Via"] = "relay"
        if body:
            fwd_hdrs["Content-Length"] = str(len(body))

        conn = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", self.local_port, timeout=40.0)
            conn.request(method, target, body=body if body else None, headers=fwd_hdrs)
            resp = conn.getresponse()
            resp_body = resp.read()
            resp_hdrs = {
                k: v for k, v in resp.getheaders()
                if k.lower() not in ("transfer-encoding", "connection", "content-length")
            }
            resp_status = int(resp.status)
        except Exception as exc:
            err_body = json.dumps({"ok": False, "error": f"Локальный пульт недоступен: {exc}"}, ensure_ascii=False).encode("utf-8")
            return [{
                "type": "tunnel.http_resp",
                "req_id": req_id,
                "status": 502,
                "headers": {"Content-Type": "application/json; charset=utf-8"},
                "body_b64": base64.b64encode(err_body).decode("ascii"),
            }]
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        self.requests_proxied += 1
        full_b64 = base64.b64encode(resp_body).decode("ascii") if resp_body else ""
        if len(full_b64) <= CHUNK_BYTES:
            return [{
                "type": "tunnel.http_resp",
                "req_id": req_id,
                "status": resp_status,
                "headers": resp_hdrs,
                "body_b64": full_b64,
            }]

        frames: list[dict[str, Any]] = []
        seq = 0
        for pos in range(0, len(full_b64), CHUNK_BYTES):
            part = full_b64[pos:pos + CHUNK_BYTES]
            is_final = (pos + CHUNK_BYTES) >= len(full_b64)
            chunk_msg: dict[str, Any] = {
                "type": "tunnel.http_resp_chunk",
                "req_id": req_id,
                "seq": seq,
                "data_b64": part,
                "final": is_final,
            }
            if is_final:
                chunk_msg["status"] = resp_status
                chunk_msg["headers"] = resp_hdrs
            frames.append(chunk_msg)
            seq += 1
        return frames

    def _dispatch_async_req(self, ws, frame: dict[str, Any]) -> None:
        frames = self.handle_tunnel_http_request(frame)
        for out in frames:
            if not self._send_json(ws, out):
                break

    def _loop(self) -> None:
        backoff = self.reconnect_min_s
        while not self._stop.is_set():
            if not self.is_configured():
                self.connected = False
                if self._stop.wait(2.0):
                    break
                continue
            try:
                host = extract_relay_host(self.ws_url)
                if host:
                    from noah.supervisor import is_host_allowed
                    if host not in ("127.0.0.1", "localhost", "::1") and not is_host_allowed(host):
                        self.last_error = (
                            f"Хост релея «{host}» не разрешён Надзирателем. "
                            "Добавьте его в Настройках → VPS-релей / Белый список."
                        )
                        self.connected = False
                        if self._stop.wait(5.0):
                            break
                        continue

                extra_hdrs = {}
                if self.client_key:
                    extra_hdrs["X-Relay-Key"] = self.client_key

                with _ws_connect(
                    self.ws_url,
                    max_size=40 * 1024 * 1024,
                    open_timeout=10,
                    additional_headers=extra_hdrs or None,
                ) as ws:
                    self._ws = ws
                    raw_chal = ws.recv(timeout=10.0)
                    chal_msg = json.loads(raw_chal) if raw_chal else {}
                    challenge = str(chal_msg.get("nonce") or "")
                    auth = build_auth_frame(
                        self.secret, node_id=self.node_id, challenge=challenge,
                    )
                    ws.send(json.dumps(auth, ensure_ascii=False))
                    raw_ack = ws.recv(timeout=10.0)
                    ack = json.loads(raw_ack) if raw_ack else {}
                    if ack.get("type") != "relay.auth_ok":
                        raise RuntimeError(str(ack.get("error") or "Релей отклонил аутентификацию"))

                    self.last_connected_ts = time.time()
                    self.last_error = ""
                    self.connected = True
                    backoff = self.reconnect_min_s
                    last_ping = time.time()

                    while not self._stop.is_set():
                        try:
                            raw = ws.recv(timeout=2.0)
                        except TimeoutError:
                            if time.time() - last_ping >= 25.0:
                                last_ping = time.time()
                                if not self._send_json(ws, {"type": "relay.ping"}):
                                    break
                            continue
                        if raw is None:
                            continue
                        try:
                            msg = json.loads(raw)
                        except Exception:
                            continue
                        mtype = str(msg.get("type") or "")
                        if mtype == "tunnel.http_req":
                            threading.Thread(
                                target=self._dispatch_async_req,
                                args=(ws, msg),
                                daemon=True,
                                name="noah-relay-req",
                            ).start()
                        elif mtype == "relay.pong":
                            continue
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
            finally:
                self.connected = False
                self._ws = None
            if self._stop.wait(backoff):
                break
            backoff = min(self.reconnect_max_s, backoff * 1.8)
