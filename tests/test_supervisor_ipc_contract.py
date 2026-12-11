"""Versioning, bounds, and authentication for the isolated Supervisor IPC."""
from __future__ import annotations

import json
import socket
import threading

import pytest

from noah.supervisor_worker import (
    IPC_PROTOCOL,
    IPC_PROTOCOL_VERSION,
    MAX_IPC_REQUEST_BYTES,
    MAX_IPC_RESPONSE_BYTES,
    SupervisorIpcClient,
    SupervisorIpcServer,
    _sign_payload,
    _sign_request,
)


class _StubSupervisor:
    def __init__(self):
        self.notes: list[tuple[str, str]] = []

    def note(self, kind: str, detail: str) -> None:
        self.notes.append((kind, detail))

    def report(self) -> dict:
        return {"running": True}

    def events(self, limit: int = 25) -> list:
        return []

    def analyze_with_guard(self, limit: int = 25) -> dict:
        return {"events_count": 0}


def test_v1_metadata_roundtrip_and_legacy_client_compatibility(tmp_path):
    server = SupervisorIpcServer(_StubSupervisor(), tmp_path)
    server.start()
    try:
        metadata = json.loads((tmp_path / "supervisor_ipc.json").read_text(encoding="utf-8"))
        assert metadata["protocol"] == IPC_PROTOCOL
        assert metadata["protocol_version"] == IPC_PROTOCOL_VERSION

        client = SupervisorIpcClient.from_data_dir(tmp_path)
        assert client is not None
        assert client.protocol_version == IPC_PROTOCOL_VERSION
        reply = client.ping()
        assert reply["ok"] is True
        assert reply["protocol_version"] == IPC_PROTOCOL_VERSION
        assert reply["request_nonce"]

        # Old metadata had no protocol fields; it still negotiates the legacy
        # command-only signature while the upgraded server returns a v1 envelope.
        legacy = SupervisorIpcClient(
            "127.0.0.1", server.port, server.token, protocol_version=0,
        )
        assert legacy.ping()["ok"] is True
    finally:
        server.stop()


def test_v1_signature_covers_parameters_and_rejects_nonce_replay(tmp_path):
    server = SupervisorIpcServer(_StubSupervisor(), tmp_path)
    request = {
        "protocol": IPC_PROTOCOL,
        "protocol_version": IPC_PROTOCOL_VERSION,
        "cmd": "check_host",
        "nonce": "a" * 32,
        "host": "api.z.ai",
    }
    request["sig"] = _sign_request(server.token, request)

    tampered = {**request, "host": "attacker.invalid"}
    assert server.handle_request(tampered)["error"] == "unauthorized"

    assert server.handle_request(request)["allowed"] is True
    assert server.handle_request(request)["error"] == "replayed_nonce"
    assert any(kind == "tamper" for kind, _detail in server.supervisor.notes)

    # Legacy signatures remain accepted, but the nonce is also single-use.
    legacy_nonce = "b" * 16
    legacy_request = {
        "cmd": "ping",
        "nonce": legacy_nonce,
        "sig": _sign_payload(server.token, legacy_nonce, "ping"),
    }
    assert server.handle_request(legacy_request)["ok"] is True
    assert server.handle_request(legacy_request)["error"] == "replayed_nonce"


def test_metadata_and_client_are_loopback_only_and_version_checked(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        SupervisorIpcClient("192.0.2.10", 12345, "token")

    info = tmp_path / "supervisor_ipc.json"
    info.write_text(json.dumps({
        "protocol": IPC_PROTOCOL,
        "protocol_version": IPC_PROTOCOL_VERSION,
        "host": "192.0.2.10",
        "port": 12345,
        "token": "token",
    }), encoding="utf-8")
    assert SupervisorIpcClient.from_data_dir(tmp_path) is None

    info.write_text(json.dumps({
        "protocol": IPC_PROTOCOL,
        "protocol_version": IPC_PROTOCOL_VERSION + 1,
        "host": "127.0.0.1",
        "port": 12345,
        "token": "token",
    }), encoding="utf-8")
    assert SupervisorIpcClient.from_data_dir(tmp_path) is None

    # Old, unversioned info files are deliberately mapped to the compatibility path.
    info.write_text(json.dumps({
        "host": "127.0.0.1", "port": 12345, "token": "token",
    }), encoding="utf-8")
    legacy = SupervisorIpcClient.from_data_dir(tmp_path)
    assert legacy is not None and legacy.protocol_version == 0


def test_spawn_worker_pins_resolved_data_dir_in_child_environment(tmp_path, monkeypatch):
    from pathlib import Path

    from noah import supervisor_worker

    launch_dir = tmp_path / "launcher"
    launch_dir.mkdir()
    monkeypatch.chdir(launch_dir)
    parent_data = tmp_path / "parent-data"
    monkeypatch.setenv("NOAH_DATA_DIR", str(parent_data))

    captured: dict = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(supervisor_worker.subprocess, "Popen", fake_popen)
    expected_data_dir = (launch_dir / "worker-data").resolve()
    process = supervisor_worker.spawn_isolated_supervisor(Path("worker-data"))

    assert process is not None
    assert str(expected_data_dir) in captured["command"]
    child_env = captured["kwargs"]["env"]
    assert child_env["NOAH_DATA_DIR"] == str(expected_data_dir)
    assert child_env["NOAH_DATA_DIR"] != str(parent_data)


def test_request_and_response_frame_limits_are_enforced(tmp_path):
    server = SupervisorIpcServer(_StubSupervisor(), tmp_path)
    client = SupervisorIpcClient("127.0.0.1", 12345, server.token)
    with pytest.raises(ValueError, match="size limit"):
        client.request("inspect_dlp", text="x" * MAX_IPC_REQUEST_BYTES)

    server_sock, client_sock = socket.socketpair()
    try:
        server_sock.settimeout(2.0)
        worker = threading.Thread(target=server._handle_conn, args=(server_sock,), daemon=True)
        worker.start()
        client_sock.sendall(b"x" * (MAX_IPC_REQUEST_BYTES + 1))
        response = json.loads(client_sock.recv(4096).decode("utf-8"))
        worker.join(timeout=2.0)
        assert not worker.is_alive()
        assert response["error"] == "request_too_large"
        assert response["protocol_version"] == IPC_PROTOCOL_VERSION
    finally:
        server_sock.close()
        client_sock.close()

    server_sock, client_sock = socket.socketpair()
    try:
        server._send_response(
            server_sock,
            {"ok": True, "data": "x" * MAX_IPC_RESPONSE_BYTES},
            request_nonce="c" * 32,
        )
        response = json.loads(client_sock.recv(4096).decode("utf-8"))
        assert response["error"] == "response_too_large"
        assert response["protocol_version"] == IPC_PROTOCOL_VERSION
        assert len(json.dumps(response).encode("utf-8")) < MAX_IPC_RESPONSE_BYTES
    finally:
        server_sock.close()
        client_sock.close()
