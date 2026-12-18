import http.client
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from noah import api_keys
from noah.remote.funnel_gateway import FunnelGateway, MAX_BODY


def test_funnel_only_proxies_scoped_openai_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "keys.json")
    issued = api_keys.create_key("funnel", scopes=["models:read", "chat:complete"])
    models_only = api_keys.create_key("models", scopes=["models:read"])
    seen = []

    class Upstream(BaseHTTPRequestHandler):
        def reply(self):
            size = int(self.headers.get("Content-Length", "0"))
            seen.append((self.path, self.headers["Authorization"], self.headers.get("X-Noah-Token"), self.rfile.read(size)))
            self.send_response(200)
            self.send_header("Content-Type", "application/json" if self.command == "GET" else "text/event-stream")
            self.end_headers()
            self.wfile.write(b'{}' if self.command == "GET" else b'data: [DONE]\n\n')

        do_GET = reply
        do_POST = reply

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    gateway = FunnelGateway(upstream.server_port, port=0, concurrency=1)
    for server in (upstream, gateway):
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(method, path, key=issued["key"], headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", gateway.server_port, timeout=3)
        try:
            conn.request(method, path, body=body, headers={"Authorization": f"Bearer {key}", **(headers or {})})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    try:
        assert call("GET", "/api/keys")[0] == 404
        assert call("GET", "/v1/models?token=x")[0] == 404
        assert call("GET", "/v1/models", key="owner-token")[0] == 401
        assert call("POST", "/v1/chat/completions", key=models_only["key"])[0] == 403
        assert call("POST", "/v1/chat/completions", headers={"Content-Length": str(MAX_BODY + 1)})[0] == 413
        with gateway.slots:
            assert call("GET", "/v1/models")[0] == 429
        assert call("GET", "/v1/models", headers={"X-Noah-Token": "not-forwarded"}) == (200, b"{}")
        assert call("POST", "/v1/chat/completions", body=b'{}') == (200, b"data: [DONE]\n\n")
        assert seen == [
            ("/v1/models", f"Bearer {issued['key']}", None, b""),
            ("/v1/chat/completions", f"Bearer {issued['key']}", None, b"{}"),
        ]
        assert api_keys.revoke_key(issued["id"])
        assert call("GET", "/v1/models")[0] == 401
    finally:
        for server in (gateway, upstream):
            server.shutdown()
            server.server_close()
