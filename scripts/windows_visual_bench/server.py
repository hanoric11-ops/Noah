#!/usr/bin/env python3
"""Browser visual bench that mirrors Noah's Windows/PySide6 panel shell.

The browser-only shell remains isolated by default. ``--enable-bridge`` opts
into a short-lived, in-memory session with a paired Windows agent; the agent
publishes only the Noah application window and accepts a narrow semantic
command allowlist. The bridge does not expose Noah's master token or a shell.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
BENCH_ROOT = Path(__file__).resolve().parent
STATIC_ROOT = BENCH_ROOT / "static"
WEB3D_ROOT = ROOT / "noah" / "ui" / "web3d"
MODEL_ROOT = WEB3D_ROOT / "models"
for import_root in (ROOT, BENCH_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from bridge import VisualQABridge

try:
    from noah import __version__ as NOAH_VERSION
    from noah.ui import icons as noah_icons
except Exception:  # keep the visual shell available if optional app imports fail
    NOAH_VERSION = "1.0"
    noah_icons = None


def _safe_file(root: Path, relative: str) -> Path | None:
    """Resolve a static path and reject traversal/symlink escapes."""
    base = root.resolve()
    target = (base / relative).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target if target.is_file() else None


class BenchHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "NoahWindowsVisualBench/1.1"

    @property
    def bridge(self) -> VisualQABridge | None:
        return getattr(self.server, "bridge", None)

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _send_json(self, value: object, status: int = 200) -> None:
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def _send_file(self, file_path: Path) -> None:
        suffix = file_path.suffix.lower()
        ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        if suffix in (".glb", ".vrm"):
            ctype = "model/gltf-binary"
        elif suffix == ".gltf":
            ctype = "model/gltf+json"
        elif suffix == ".js":
            ctype = "text/javascript"
        try:
            self._send(file_path.read_bytes(), f"{ctype}; charset=utf-8" if ctype.startswith(("text/", "application/json")) else ctype)
        except OSError:
            self._send(b"Not Found", "text/plain; charset=utf-8", 404)

    def _bridge_token(self) -> str:
        value = str(self.headers.get("X-Bridge-Token") or "").strip()
        if value:
            return value
        auth = str(self.headers.get("Authorization") or "").strip()
        return auth[7:].strip() if auth.lower().startswith("bearer ") else ""

    def _origin_ok(self) -> bool:
        """Reject cross-origin browser writes; native Windows agent sends no Origin."""
        origin = str(self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        try:
            return urlparse(origin).netloc.lower() == str(self.headers.get("Host") or "").lower()
        except Exception:
            return False

    def _read_body(self, max_bytes: int) -> bytes | None:
        if self.headers.get("Transfer-Encoding"):
            self._send_json({"ok": False, "error": "Chunked requests are not accepted."}, 400)
            return None
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "Invalid Content-Length."}, 400)
            return None
        if length < 0:
            self._send_json({"ok": False, "error": "Invalid Content-Length."}, 400)
            return None
        if length > max_bytes:
            self._send_json({"ok": False, "error": "Request body is too large."}, 413)
            return None
        try:
            return self.rfile.read(length) if length else b""
        except OSError:
            return None

    def _read_json(self, max_bytes: int = 20000) -> dict | None:
        raw = self._read_body(max_bytes)
        if raw is None:
            return None
        try:
            value = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "Invalid JSON."}, 400)
            return None
        if not isinstance(value, dict):
            self._send_json({"ok": False, "error": "JSON object required."}, 400)
            return None
        return value

    def _require_bridge(self) -> VisualQABridge | None:
        bridge = self.bridge
        if bridge is None:
            self._send_json({"ok": False, "error": "The temporary bridge is disabled."}, 404)
            return None
        if not bridge.info().get("enabled"):
            self._send_json({"ok": False, "error": "The temporary bridge has expired or was closed."}, 410)
            return None
        return bridge

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        bridge = self.bridge

        if path == "/api/status":
            started = getattr(self.server, "started_at", time.time())
            self._send_json({
                "app": "NOAH",
                "version": NOAH_VERSION,
                "platform": "windows-style visual bench",
                "readOnly": bridge is None,
                "bridgeEnabled": bool(bridge and bridge.info().get("enabled")),
                "uptimeSeconds": max(0, int(time.time() - started)),
                "web3dAssets": WEB3D_ROOT.is_dir(),
            })
            return

        if path == "/api/bridge/info":
            self._send_json(bridge.info() if bridge else {"enabled": False, "paired": False})
            return

        if path == "/api/bridge/heartbeat":
            bridge = self._require_bridge()
            if bridge is None:
                return
            ok = bridge.heartbeat(self._bridge_token())
            self._send_json({"ok": ok}, 200 if ok else 401)
            return

        if path == "/api/bridge/agent/heartbeat":
            bridge = self._require_bridge()
            if bridge is None:
                return
            ok = bridge.agent_heartbeat(self._bridge_token())
            self._send_json({"ok": ok}, 200 if ok else 401)
            return

        if path in ("/api/bridge/frame", "/api/bridge/meta"):
            bridge = self._require_bridge()
            if bridge is None:
                return
            png, metadata = bridge.frame(self._bridge_token())
            if not self._bridge_token() or not bridge.authenticate(self._bridge_token(), "viewer"):
                self._send_json({"ok": False, "error": "Viewer token required."}, 401)
                return
            if path.endswith("/meta"):
                self._send_json({"ok": True, "metadata": metadata, "frameAvailable": png is not None})
            elif png is None:
                self._send_json({"ok": False, "error": "No Windows window frame received yet."}, 404)
            else:
                self._send(png, "image/png")
            return

        if path == "/api/bridge/next":
            bridge = self._require_bridge()
            if bridge is None:
                return
            token = self._bridge_token()
            if not bridge.authenticate(token, "agent"):
                self._send_json({"ok": False, "error": "Windows-agent token required."}, 401)
                return
            query = parse_qs(parsed.query)
            try:
                wait_s = float((query.get("wait") or ["15"])[0])
            except (ValueError, TypeError):
                wait_s = 15.0
            ok, command, error = bridge.next_command(token, wait_s)
            if not ok:
                self._send_json({"ok": False, "error": error}, 401)
            else:
                self._send_json({"ok": True, "command": command})
            return

        if path == "/api/bridge/results":
            bridge = self._require_bridge()
            if bridge is None:
                return
            token = self._bridge_token()
            if not bridge.authenticate(token, "viewer"):
                self._send_json({"ok": False, "error": "Viewer token required."}, 401)
                return
            query = parse_qs(parsed.query)
            try:
                since = int((query.get("since") or ["0"])[0])
            except (ValueError, TypeError):
                since = 0
            ok, results = bridge.results_since(token, since)
            self._send_json({"ok": ok, "results": results}, 200 if ok else 401)
            return

        if path == "/api/icons":
            if noah_icons is None:
                self._send_json({})
            else:
                names = noah_icons.icon_names()
                self._send_json({name: noah_icons.svg(name, size=20) for name in names})
            return

        if path in ("/", "/index.html"):
            target = _safe_file(STATIC_ROOT, "index.html")
        elif path.startswith("/assets/"):
            target = _safe_file(STATIC_ROOT, path[len("/assets/"):])
        elif path in ("/web3d", "/web3d/"):
            target = _safe_file(WEB3D_ROOT, "index.html")
        elif path.startswith("/web3d/"):
            target = _safe_file(WEB3D_ROOT, path[len("/web3d/"):])
        elif path.startswith("/builtin-models/"):
            # scene.js requests built-ins from the site root. Keep that route
            # same-origin; otherwise the Arena preview host is fetched directly.
            target = _safe_file(MODEL_ROOT, path[len("/builtin-models/"):])
        elif path.startswith("/model-previews/"):
            target = _safe_file(MODEL_ROOT / "previews", path[len("/model-previews/"):])
        else:
            target = None

        if target is None:
            self._send(b"Not Found", "text/plain; charset=utf-8", 404)
            return
        self._send_file(target)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        bridge = self.bridge
        if bridge is None:
            self._send_json({"ok": False, "error": "The temporary bridge is disabled."}, 404)
            return
        if not self._origin_ok():
            self._send_json({"ok": False, "error": "Cross-origin request rejected."}, 403)
            return

        if path == "/api/bridge/pair":
            body = self._read_json(4096)
            if body is None:
                return
            ok, result = bridge.pair(
                str(body.get("role") or ""),
                str(body.get("code") or ""),
                str(self.client_address[0] if self.client_address else "unknown"),
            )
            self._send_json({"ok": ok, **result}, 200 if ok else 401)
            return

        if not bridge.info().get("enabled"):
            self._send_json({"ok": False, "error": "The temporary bridge has expired or was closed."}, 410)
            return
        token = self._bridge_token()

        if path == "/api/bridge/frame":
            if not bridge.authenticate(token, "agent"):
                self._send_json({"ok": False, "error": "Windows-agent token required."}, 401)
                return
            if str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower() != "image/png":
                self._send_json({"ok": False, "error": "Content-Type must be image/png."}, 415)
                return
            raw = self._read_body(5 * 1024 * 1024)
            if raw is None:
                return
            metadata: dict = {}
            raw_meta = str(self.headers.get("X-Bridge-Metadata") or "")
            if len(raw_meta) > 1200:
                self._send_json({"ok": False, "error": "Frame metadata is too large."}, 400)
                return
            if raw_meta:
                try:
                    parsed_meta = json.loads(raw_meta)
                    metadata = parsed_meta if isinstance(parsed_meta, dict) else {}
                except json.JSONDecodeError:
                    self._send_json({"ok": False, "error": "Invalid frame metadata."}, 400)
                    return
            ok, message = bridge.push_frame(token, raw, metadata)
            self._send_json({"ok": ok, "message": message}, 200 if ok else 400)
            return

        if path == "/api/bridge/commands":
            if not bridge.authenticate(token, "viewer"):
                self._send_json({"ok": False, "error": "Viewer token required."}, 401)
                return
            body = self._read_json(20000)
            if body is None:
                return
            ok, result = bridge.enqueue(token, body)
            self._send_json(result, 202 if ok else 400)
            return

        if path == "/api/bridge/result":
            if not bridge.authenticate(token, "agent"):
                self._send_json({"ok": False, "error": "Windows-agent token required."}, 401)
                return
            body = self._read_json(32000)
            if body is None:
                return
            ok, message = bridge.complete(token, str(body.get("id") or ""), body.get("result") or {})
            self._send_json({"ok": ok, "message": message}, 200 if ok else 401)
            return

        if path == "/api/bridge/close":
            if not bridge.authenticate(token, "viewer"):
                self._send_json({"ok": False, "error": "Viewer token required."}, 401)
                return
            ok = bridge.close(token)
            self._send_json({"ok": ok, "closed": ok}, 200 if ok else 401)
            return

        self._send_json({"ok": False, "error": "Not found."}, 404)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[visual-bench] {self.address_string()} {fmt % args}", flush=True)


class LocalControlHandler(BaseHTTPRequestHandler):
    """Loopback-only control API for the Arena-side QA agent.

    The public preview cannot reach this listener because it binds exclusively
    to 127.0.0.1. It exposes no files, credentials, or general command runner.
    """

    protocol_version = "HTTP/1.1"
    server_version = "NoahVisualBenchLocalControl/1.0"

    @property
    def bridge(self) -> VisualQABridge | None:
        return getattr(self.server, "bridge", None)

    def _send(self, body: bytes, content_type: str = "application/json; charset=utf-8", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json(self, value: object, status: int = 200) -> None:
        self._send(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), status=status)

    def _is_local(self) -> bool:
        return str(self.client_address[0]) in {"127.0.0.1", "::1"}

    def _read_json(self, limit: int = 20000) -> dict | None:
        if self.headers.get("Transfer-Encoding"):
            self._send_json({"ok": False, "error": "Chunked requests are not accepted."}, 400)
            return None
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "Invalid Content-Length."}, 400)
            return None
        if length < 0 or length > limit:
            self._send_json({"ok": False, "error": "Request body is too large or invalid."}, 413)
            return None
        try:
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json({"ok": False, "error": "Invalid JSON."}, 400)
            return None
        if not isinstance(payload, dict):
            self._send_json({"ok": False, "error": "JSON object required."}, 400)
            return None
        return payload

    def _require_local_bridge(self) -> VisualQABridge | None:
        if not self._is_local():
            self._send_json({"ok": False, "error": "Loopback access only."}, 403)
            return None
        bridge = self.bridge
        if bridge is None or not bridge.info().get("enabled"):
            self._send_json({"ok": False, "error": "The temporary bridge is disabled or expired."}, 410)
            return None
        return bridge

    def do_GET(self) -> None:  # noqa: N802
        bridge = self._require_local_bridge()
        if bridge is None:
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/bridge/info":
            self._send_json(bridge.info())
            return
        if parsed.path == "/api/bridge/frame":
            png, _metadata = bridge.local_frame()
            if png is None:
                self._send_json({"ok": False, "error": "No Windows window frame received yet."}, 404)
                return
            self._send(png, "image/png")
            return
        if parsed.path == "/api/bridge/meta":
            _png, metadata = bridge.local_frame()
            self._send_json({"ok": True, "metadata": metadata, "frameAvailable": _png is not None})
            return
        if parsed.path == "/api/bridge/results":
            query = parse_qs(parsed.query)
            try:
                since = int((query.get("since") or ["0"])[0])
            except (TypeError, ValueError):
                since = 0
            self._send_json({"ok": True, "results": bridge.local_results_since(since)})
            return
        self._send_json({"ok": False, "error": "Not found."}, 404)

    def do_POST(self) -> None:  # noqa: N802
        bridge = self._require_local_bridge()
        if bridge is None:
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/bridge/commands":
            payload = self._read_json()
            if payload is None:
                return
            ok, result = bridge.enqueue_local(payload)
            self._send_json(result, 202 if ok else 400)
            return
        if parsed.path == "/api/bridge/close":
            closed = bridge.revoke_local()
            self._send_json({"ok": closed, "closed": closed}, 200 if closed else 410)
            return
        self._send_json({"ok": False, "error": "Not found."}, 404)

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[visual-bench-local] {fmt % args}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("NOAH_BENCH_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("NOAH_BENCH_PORT", "8891")))
    parser.add_argument("--enable-bridge", action="store_true", help="Enable a temporary paired Windows read/control bridge.")
    parser.add_argument("--bridge-session-seconds", type=int, default=60 * 60)
    parser.add_argument("--control-port", type=int, default=0, help="Loopback-only Arena controller port (0 = choose an ephemeral port).")
    args = parser.parse_args()

    if not (STATIC_ROOT / "index.html").is_file():
        parser.error(f"visual bench assets missing: {STATIC_ROOT}")
    server = ThreadingHTTPServer((args.host, args.port), BenchHandler)
    server.daemon_threads = True
    server.started_at = time.time()
    server.bridge = VisualQABridge(session_seconds=args.bridge_session_seconds) if args.enable_bridge else None
    local_control = None
    local_control_thread = None
    if server.bridge:
        local_control = ThreadingHTTPServer(("127.0.0.1", args.control_port), LocalControlHandler)
        local_control.daemon_threads = True
        local_control.bridge = server.bridge
        local_control_thread = threading.Thread(
            target=local_control.serve_forever,
            name="visual-bench-local-control",
            daemon=True,
        )
        local_control_thread.start()
    print(f"NOAH_WINDOWS_VISUAL_BENCH_READY http://{args.host}:{server.server_address[1]}", flush=True)
    if server.bridge:
        print("NOAH_VISUAL_QA_BRIDGE_TEMPORARY=enabled", flush=True)
        print(f"NOAH_VISUAL_QA_BRIDGE_PAIRING_CODE={server.bridge.pairing_code_for_console}", flush=True)
        print("NOAH_VISUAL_QA_SESSION_SECONDS=" + str(server.bridge.info()["expiresInSeconds"]), flush=True)
        print("NOAH_VISUAL_QA_CONTROL_URL=" + f"http://127.0.0.1:{local_control.server_address[1]}", flush=True)
        print("Bridge captures only the Noah window; tests use fixed, locally confirmed profiles.", flush=True)
    else:
        print("Read-only UI shell; enable --enable-bridge only for an explicitly paired live session.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if server.bridge:
            server.bridge.revoke_local()
        if local_control is not None:
            local_control.shutdown()
            local_control.server_close()
            if local_control_thread is not None:
                local_control_thread.join(timeout=2.0)
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
