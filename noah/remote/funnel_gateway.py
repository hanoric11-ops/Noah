"""Loopback-only API gateway for a separately enabled Tailscale Funnel."""
from __future__ import annotations

import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from noah.api_keys import authenticate

DEFAULT_PORT = 8879
MAX_BODY = 2 * 1024 * 1024
_ROUTES = {("GET", "/v1/models"): "models:read", ("POST", "/v1/chat/completions"): "chat:complete"}


class FunnelGateway(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, upstream_port: int, port: int = DEFAULT_PORT, *, concurrency: int = 2):
        if not 1 <= upstream_port <= 65535 or upstream_port == port or concurrency < 1:
            raise ValueError("Invalid gateway or upstream configuration")
        self.probe_id = ""
        self.upstream_port = upstream_port
        self.slots = threading.BoundedSemaphore(concurrency)
        super().__init__(("127.0.0.1", port), _Handler)


class _Handler(BaseHTTPRequestHandler):
    server: FunnelGateway
    server_version = "NoahAPI"
    sys_version = ""

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def log_message(self, *_args):
        # Do not log keys, URLs supplied by clients, or prompt data.
        pass

    def _error(self, status: int, code: str):
        body = json.dumps({"error": {"message": code, "type": "gateway_error", "code": code}}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if status == 401 and self.server.probe_id:
            self.send_header("X-Noah-Gateway", self.server.probe_id)
            self.send_header("Cache-Control", "no-store")
        if status == 429:
            self.send_header("Retry-After", "2")
        self.end_headers()
        self.wfile.write(body)

    def _proxy(self):
        scope = _ROUTES.get((self.command, self.path))
        if scope is None:
            return self._error(404, "route_not_found")
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
            return self._error(400, "invalid_request_framing")
        credentials = self.headers.get_all("Authorization", [])
        scheme, _, key = credentials[0].partition(" ") if len(credentials) == 1 else ("", "", "")
        context = authenticate(key) if scheme.lower() == "bearer" else None
        if not context:
            return self._error(401, "invalid_api_key")
        if scope not in context.get("scopes", []):
            return self._error(403, "insufficient_scope")
        raw_length = self.headers.get("Content-Length", "0")
        if not raw_length.isascii() or not raw_length.isdecimal() or len(raw_length) > 10:
            return self._error(400, "invalid_content_length")
        length = int(raw_length)
        if length > MAX_BODY:
            return self._error(413, "request_too_large")
        if self.command == "GET" and length:
            return self._error(400, "unexpected_body")
        if not self.server.slots.acquire(blocking=False):
            return self._error(429, "gateway_busy")
        conn = http.client.HTTPConnection("127.0.0.1", self.server.upstream_port, timeout=90)
        started = False
        try:
            body = self.rfile.read(length) if length else None
            if length and len(body) != length:
                return self._error(400, "incomplete_body")
            # Never forward cookies, query credentials, X-Noah-Token, or caller Host.
            headers = {"Authorization": f"Bearer {key.strip()}"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            conn.request(self.command, self.path, body=body, headers=headers)
            with conn.getresponse() as response:
                content_type = response.getheader("Content-Type", "application/json")
                if content_type.split(";", 1)[0].strip().lower() not in {"application/json", "text/event-stream"}:
                    return self._error(502, "unexpected_upstream_response")
                self.send_response(response.status)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                started = True
                while chunk := response.read1(16384):
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except (OSError, http.client.HTTPException):
            if not started:
                try:
                    self._error(502, "noah_unavailable")
                except OSError:
                    pass
        finally:
            conn.close()
            self.server.slots.release()

    do_GET = _proxy
    do_POST = _proxy
