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


def test_viewer_idle_grace_handles_background_timer_throttling(monkeypatch):
    from scripts.windows_visual_bench import bridge as bridge_module

    clock = [1000.0]
    monkeypatch.setattr(bridge_module.time, "monotonic", lambda: clock[0])
    bridge = VisualQABridge(session_seconds=600)
    code = bridge.pairing_code_for_console
    paired, viewer = bridge.pair("viewer", code, "browser-test")
    assert paired

    # A browser tab may throttle its heartbeat while a local Windows dialog or
    # another app is in front; the bounded grace tolerates brief throttling.
    clock[0] += 120
    assert bridge.info()["enabled"] is True
    assert bridge.info()["viewerPaired"] is True

    clock[0] += 60
    assert bridge.info()["enabled"] is False
    assert bridge.info()["viewerPaired"] is False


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


def test_fixed_test_profiles_require_pc_approval_and_run_one_at_a_time():
    bridge = VisualQABridge(session_seconds=300)
    viewer_token, agent_token = _pair_both(bridge)

    ok, queued = bridge.enqueue(viewer_token, {
        "type": "test.run", "profile": "full_check",
    })
    assert ok and queued["queued"] is True
    assert bridge.info()["testRunning"] is True

    duplicate_ok, duplicate = bridge.enqueue(viewer_token, {
        "type": "test.run", "profile": "full_pytest",
    })
    assert not duplicate_ok and "уже" in duplicate["error"]
    bad_ok, bad = bridge.enqueue(viewer_token, {
        "type": "test.run", "profile": "full_check", "command": "whoami",
    })
    assert not bad_ok and "фиксированный" in bad["error"]
    unknown_ok, unknown = bridge.enqueue(viewer_token, {
        "type": "test.run", "profile": "../../custom.py",
    })
    assert not unknown_ok and "Неизвестный" in unknown["error"]

    ok, command, error = bridge.next_command(agent_token, wait_s=0)
    assert ok and not error
    assert command["type"] == "test.run"
    assert command["profile"] == "full_check"
    assert command["approvalRequired"] is True
    assert "argv" not in command and "command" not in command

    completed, _message = bridge.complete(agent_token, command["id"], {
        "status": "ok", "message": "approved profile finished",
    })
    assert completed
    assert bridge.info()["testRunning"] is False


def test_test_profile_commands_and_child_environment_are_bounded(tmp_path):
    import sys

    from scripts.windows_visual_bench.test_profiles import (
        TEST_PROFILES,
        build_test_command,
        build_test_environment,
    )

    assert set(TEST_PROFILES) == {"supervisor_ipc", "wake_native", "full_pytest", "full_check"}
    assert build_test_command("../../escape", sys.executable) is None
    assert build_test_command("full_check", sys.executable) == [sys.executable, "scripts/ci_runner.py"]

    base = {
        "PATH": "/usr/bin",
        "OPENAI_API_KEY": "must-not-be-inherited",
        "GITHUB_TOKEN": "must-not-be-inherited",
        "HTTPS_PROXY": "http://user:secret@proxy.invalid",
        "NOAH_DATA_DIR": "/private/data",
        "PYTHONPATH": "/untrusted/imports",
        "PYTHONHOME": "/untrusted/python",
        "VERIFY_RUN_SERVER_TEST": "1",
        "VERIFY_VOLUME_STEP_PROBE": "1",
    }
    run_root = tmp_path / "isolated-run"
    artifacts = tmp_path / "artifacts"
    env = build_test_environment(
        "full_check", base_env=base, repo_root=tmp_path, run_root=run_root,
        artifacts_dir=artifacts,
    )
    assert env is not None
    assert env["NOAH_DATA_DIR"] == str(run_root / "noah-data")
    assert env["PYTHONPATH"] == str(tmp_path.resolve())
    assert "OPENAI_API_KEY" not in env and "GITHUB_TOKEN" not in env
    assert "HTTPS_PROXY" not in env and "PYTHONHOME" not in env
    assert env["VERIFY_SETUP_PRISMML"] == "0"
    assert env["VERIFY_DOWNLOAD_BONSAI"] == "0"
    assert env["VERIFY_DOWNLOAD_TEST_MODEL"] == "0"
    assert env["VERIFY_RUN_SERVER_TEST"] == "0"
    assert env["VERIFY_VOLUME_STEP_PROBE"] == "0"


def test_windows_agent_never_runs_test_profile_without_local_confirmation(monkeypatch):
    from scripts.windows_visual_bench import windows_agent

    agent = windows_agent.WindowsVisualQAAgent(
        "https://bench.example", "ABCDEFGH2345", noah_url="http://127.0.0.1:8800",
    )
    monkeypatch.setattr(agent, "_ensure_agent_session", lambda: None)
    monkeypatch.setattr(windows_agent, "_confirm_test_run", lambda _profile: False)
    called = []
    monkeypatch.setattr(
        windows_agent, "run_fixed_test_profile",
        lambda *args, **kwargs: called.append(args) or ("ok", "unexpected", ""),
    )

    result = agent._execute({
        "type": "test.run", "profile": "supervisor_ipc", "approvalRequired": True,
    })
    assert result[0] == "denied"
    assert not called

    missing_approval = agent._execute({"type": "test.run", "profile": "supervisor_ipc"})
    assert missing_approval[0] == "denied"
    assert not called
    agent.close()


def test_loopback_control_api_can_queue_and_inspect_without_public_viewer_token():
    import json
    import threading
    from http.server import ThreadingHTTPServer
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen

    from scripts.windows_visual_bench.server import BenchHandler, LocalControlHandler

    bridge = VisualQABridge(session_seconds=300)
    public_server = ThreadingHTTPServer(("127.0.0.1", 0), BenchHandler)
    public_server.bridge = bridge
    public_worker = threading.Thread(target=public_server.serve_forever, daemon=True)
    public_worker.start()
    local_server = ThreadingHTTPServer(("127.0.0.1", 0), LocalControlHandler)
    local_server.bridge = bridge
    local_worker = threading.Thread(target=local_server.serve_forever, daemon=True)
    local_worker.start()
    public_base = f"http://127.0.0.1:{public_server.server_address[1]}"
    local_base = f"http://127.0.0.1:{local_server.server_address[1]}"

    def call(base, path, *, method="GET", payload=None, token=""):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            headers["X-Bridge-Token"] = token
        request = Request(base + path, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=4) as response:
                raw = response.read()
                return response.status, raw
        except HTTPError as exc:
            return exc.code, exc.read()

    try:
        assert local_server.server_address[0] == "127.0.0.1"
        code = bridge.pairing_code_for_console
        status, paired_raw = call(public_base, "/api/bridge/pair", method="POST", payload={
            "role": "agent", "code": code,
        })
        paired = json.loads(paired_raw)
        assert status == 200 and paired["ok"] is True
        agent_token = paired["token"]
        call(public_base, "/api/bridge/agent/heartbeat", token=agent_token)

        status, info_raw = call(local_base, "/api/bridge/info")
        assert status == 200 and json.loads(info_raw)["agentPaired"] is True
        status, queued_raw = call(local_base, "/api/bridge/commands", method="POST", payload={
            "type": "test.run", "profile": "supervisor_ipc",
        })
        queued = json.loads(queued_raw)
        assert status == 202 and queued["queued"] is True

        status, next_raw = call(public_base, "/api/bridge/next?wait=0", token=agent_token)
        next_item = json.loads(next_raw)
        assert status == 200 and next_item["command"]["profile"] == "supervisor_ipc"
        assert next_item["command"]["approvalRequired"] is True

        png = b"\x89PNG\r\n\x1a\n"
        assert bridge.push_frame(agent_token, png)[0]
        status, frame = call(local_base, "/api/bridge/frame")
        assert status == 200 and frame == png

        bridge.complete(agent_token, next_item["command"]["id"], {
            "status": "ok", "message": "local-control-test",
        })
        status, results_raw = call(local_base, "/api/bridge/results?since=0")
        results = json.loads(results_raw)
        assert status == 200 and results["results"][0]["message"] == "local-control-test"
    finally:
        bridge.revoke_local()
        public_server.shutdown()
        local_server.shutdown()
        public_server.server_close()
        local_server.server_close()
        public_worker.join(timeout=2)
        local_worker.join(timeout=2)
