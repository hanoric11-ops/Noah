from scripts.windows_visual_bench.bridge import VisualQABridge


def _pair_both(bridge: VisualQABridge):
    code = bridge.pairing_code_for_console
    viewer_ok, viewer = bridge.pair("viewer", code, "browser-test")
    agent_ok, agent = bridge.pair("agent", code, "agent-test")
    assert viewer_ok and agent_ok
    return viewer["token"], agent["token"]


def test_action_confirm_is_marked_for_windows_agent_and_not_auto_approved():
    bridge = VisualQABridge(session_seconds=300)
    viewer_token, agent_token = _pair_both(bridge)

    ok, queued = bridge.enqueue(viewer_token, {
        "type": "action.run",
        "name": "start_program",
        "args": {"program": "notepad"},
    })
    assert ok
    assert queued["queued"] is True

    ok, command, error = bridge.next_command(agent_token, wait_s=0)
    assert ok and not error
    assert command["approvalRequired"] is True
    # The bridge has no execution path: the paired Windows agent must show its
    # local confirmation and only execute after a positive Windows response.
    assert command["type"] == "action.run"


def test_explicit_install_is_allowed_but_deletion_and_screen_capture_are_denied():
    bridge = VisualQABridge(session_seconds=300)
    viewer_token, _agent_token = _pair_both(bridge)

    ok, queued = bridge.enqueue(viewer_token, {
        "type": "action.run", "name": "models_install", "args": {"model_id": "model-x"},
    })
    assert ok and queued["queued"] is True

    ok, result = bridge.enqueue(viewer_token, {
        "type": "action.run", "name": "run_shell", "args": {"command": "whoami"},
    })
    assert not ok and "error" in result

    ok, result = bridge.enqueue(viewer_token, {
        "type": "action.run", "name": "take_screenshot", "args": {},
    })
    assert not ok and "error" in result

    ok, result = bridge.enqueue(viewer_token, {"type": "chat.send", "text": "удали файлы"})
    assert not ok and "error" in result
    ok, result = bridge.enqueue(viewer_token, {"type": "chat.send", "text": "сними screenshot рабочего стола"})
    assert not ok and "error" in result


def test_pairing_heartbeat_frame_results_and_revocation():
    bridge = VisualQABridge(session_seconds=300)
    viewer_token, agent_token = _pair_both(bridge)

    assert bridge.heartbeat(viewer_token)
    assert bridge.agent_heartbeat(agent_token)
    png = b"\x89PNG\r\n\x1a\n" + b"test"
    pushed, message = bridge.push_frame(agent_token, png, {"width": 640, "height": 480, "windowFound": True})
    assert pushed and "получен" in message
    frame, metadata = bridge.frame(viewer_token)
    assert frame == png
    assert metadata["width"] == 640 and metadata["height"] == 480

    queued, result = bridge.enqueue(viewer_token, {"type": "navigate", "page": "chat"})
    assert queued
    ok, command, error = bridge.next_command(agent_token, wait_s=0)
    assert ok and not error and command["page"] == "chat"
    complete, _ = bridge.complete(agent_token, command["id"], {"status": "ok", "message": "done"})
    assert complete
    ok, results = bridge.results_since(viewer_token, 0)
    assert ok and results[0]["message"] == "done"

    assert bridge.close(viewer_token)
    assert not bridge.heartbeat(viewer_token)
    assert not bridge.agent_heartbeat(agent_token)
    assert not bridge.authenticate(agent_token, "agent")


def test_http_bridge_routes_enforce_pairing_and_confirm_flag():
    import json
    import threading
    from http.server import ThreadingHTTPServer
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    from scripts.windows_visual_bench.server import BenchHandler

    server = ThreadingHTTPServer(("127.0.0.1", 0), BenchHandler)
    server.bridge = VisualQABridge(session_seconds=300)
    server.started_at = 1.0
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(path, *, method="GET", payload=None, token="", origin=""):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            headers["X-Bridge-Token"] = token
        if origin:
            headers["Origin"] = origin
        request = Request(base + path, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=4) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    try:
        assert call("/api/bridge/info")[1]["enabled"] is True
        code = server.bridge.pairing_code_for_console
        status, viewer = call("/api/bridge/pair", method="POST", payload={"role": "viewer", "code": code})
        assert status == 200 and viewer["ok"] is True
        status, agent = call("/api/bridge/pair", method="POST", payload={"role": "agent", "code": code})
        assert status == 200 and agent["ok"] is True
        status, heartbeat = call("/api/bridge/agent/heartbeat", token=agent["token"])
        assert status == 200 and heartbeat["ok"] is True
        status, cross_origin = call(
            "/api/bridge/commands", method="POST", token=viewer["token"],
            origin="https://attacker.example", payload={"type": "navigate", "page": "home"},
        )
        assert status == 403 and cross_origin["ok"] is False
        status, queued = call("/api/bridge/commands", method="POST", token=viewer["token"], payload={
            "type": "action.run", "name": "start_program", "args": {"program": "notepad"},
        })
        assert status == 202 and queued["queued"] is True
        status, next_item = call("/api/bridge/next?wait=0", token=agent["token"])
        assert status == 200 and next_item["command"]["approvalRequired"] is True
    finally:
        server.bridge.close(server.bridge._viewer_token or "")
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
