"""Process isolation and IPC contract for EvolutionEngine self-development."""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _test_config(*, active_profile: str = "Alice") -> dict:
    return {
        "mind": {
            "enabled": True,
            "idle_wait_sec": 0,
            "background_interval_min": 5,
            "usage_patterns": {"enabled": False},
        },
        "brains": {
            "route_mode": "local_only",
            "local": {"enabled": False},
            "cloud": {"enabled": False},
            "specialists": {},
        },
        "profiles": {
            "active": active_profile,
            "known": ["default", active_profile],
            "data": {"default": {}, active_profile: {}},
        },
    }


def test_packaged_launcher_exposes_evolution_worker_route():
    repo_root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        [
            sys.executable,
            str(repo_root / "run_noah.py"),
            "--selfdev-evolution-worker",
            "--help",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=10.0,
        check=False,
    )
    assert completed.returncode == 0
    assert "Noah self-development evolution core" in completed.stdout
    assert "--profile" in completed.stdout


def test_frozen_client_routes_worker_through_packaged_executable(tmp_path, monkeypatch):
    import noah.selfdev_evolution_core as evolution_core

    captured = {}

    class _Pipe:
        def close(self):
            pass

    class _Process:
        pid = 76543
        stdin = _Pipe()
        stdout = io.StringIO()

        def poll(self):
            return None

    def _popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return _Process()

    monkeypatch.setattr(evolution_core.sys, "frozen", True, raising=False)
    monkeypatch.setattr(evolution_core.sys, "executable", "/bundle/Noah.exe")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle/runtime-libs")
    monkeypatch.setattr(evolution_core.subprocess, "Popen", _popen)

    client = evolution_core.SelfDevEvolutionCoreClient(tmp_path, "Alice")
    assert client._spawn() is True
    assert captured["command"] == [
        "/bundle/Noah.exe",
        "--selfdev-evolution-worker",
        "--data-dir",
        str(tmp_path.resolve()),
        "--profile",
        "Alice",
    ]
    assert captured["kwargs"]["env"]["LD_LIBRARY_PATH"] == "/bundle/runtime-libs"
    client._reader.join(timeout=1.0)
    client._proc = None
    client._reader = None


def test_windowed_worker_recovers_inherited_stdio_handles(tmp_path):
    from noah.selfdev_evolution_protocol import (
        EVOLUTION_PROTOCOL,
        EVOLUTION_PROTOCOL_VERSION,
    )

    def request(request_id, command):
        return {
            "protocol": EVOLUTION_PROTOCOL,
            "version": EVOLUTION_PROTOCOL_VERSION,
            "id": request_id,
            "cmd": command,
            "payload": {},
        }

    source = (
        "import sys; from noah.selfdev_evolution_worker import main; "
        "sys.stdin = None; sys.stdout = None; "
        "raise SystemExit(main(sys.argv[1:]))"
    )
    repo_root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            source,
            "--data-dir",
            str(tmp_path),
            "--profile",
            "Alice",
        ],
        input=(
            json.dumps(request(1, "ping")) + "\n"
            + json.dumps(request(2, "shutdown")) + "\n"
        ),
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=10.0,
        check=False,
    )
    assert completed.returncode == 0
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2]
    assert replies[0]["result"]["state"] == "ready"
    assert replies[1]["result"]["stopping"] is True


def test_evolution_engine_cycle_runs_in_profile_bound_child(tmp_path, monkeypatch):
    # Simulate a non-UTF-8 pipe even on Linux; Windows normally uses its locale.
    import noah.selfdev_evolution_core as core_module
    monkeypatch.setattr(core_module, "_ALLOWED_ENV", (*core_module._ALLOWED_ENV, "PYTHONIOENCODING"))
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")

    from noah.mind import Mind
    from noah.mind.memory import KnowledgeStore
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    config = _test_config()
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("NOAH_CONFIG_PATH", str(config_path))

    mind_root = tmp_path / "mind"
    parent_mind = Mind(mind_root, profile="Alice", cfg=config)
    parent_mind.evolution.set_evolve(True)
    alice_evolution_dir = parent_mind.evolution.dir
    parent_mind.close()

    client = SelfDevEvolutionCoreClient(
        tmp_path,
        "Alice",
        cycle_timeout_s=30.0,
    )
    try:
        assert client.start() is True
        assert client.running is True
        assert client.pid is not None and client.pid != os.getpid()
        expected_profile_dir = (
            mind_root / "profiles" / hashlib.sha256(b"Alice").hexdigest()
        )
        assert alice_evolution_dir == expected_profile_dir

        result = client.pulse(wait=True, timeout_s=30.0)
        assert isinstance(result, dict)
        assert result["status"] == "complete"
        assert result["mode"] == "background"
        assert result["cycles"] == 1

        review = client.review(
            "проверка отдельного процесса",
            background=False,
            timeout_s=30.0,
        )
        assert isinstance(review, dict)
        assert "text" in review
        assert client.wait_idle(timeout_s=30.0) is True

        scheduled_pulse = client.pulse(wait=False)
        assert isinstance(scheduled_pulse, dict)
        assert scheduled_pulse.get("started") is True
        assert client.wait_idle(timeout_s=30.0) is True
        pulse_events = client.drain_events()
        assert any(
            event.get("event") == "pulse_complete"
            and event.get("ok") is True
            for event in pulse_events
        )

        async_review = client.review(
            "асинхронная проверка отдельного процесса",
            background=True,
        )
        assert isinstance(async_review, dict)
        assert async_review.get("started") is True
        assert client.wait_idle(timeout_s=30.0) is True
        review_events = client.drain_events()
        assert any(
            event.get("event") == "review_complete"
            and event.get("ok") is True
            for event in review_events
        )

        alice_knowledge = KnowledgeStore(mind_root / "memory.db", profile="Alice")
        bob_knowledge = KnowledgeStore(mind_root / "memory.db", profile="Bob")
        try:
            assert any(
                item["kind"] == "самоанализ"
                for item in alice_knowledge.reflections(limit=10)
            )
            assert bob_knowledge.reflections(limit=10) == []
        finally:
            alice_knowledge.close()
            bob_knowledge.close()

        failed_pid = client.pid
        client._proc.kill()
        client._proc.wait(timeout=5.0)
        assert client.start() is True
        assert client.running is True
        assert client.pid is not None and client.pid != failed_pid

        old_pid = client.pid
        assert client.set_profile("Bob") is True
        assert client.running is True
        assert client.profile == "Bob"
        assert client.pid is not None and client.pid != old_pid
    finally:
        client.close()
    assert client.running is False


def test_evolution_worker_rejects_unbounded_and_malformed_ipc(tmp_path):
    from noah.selfdev_evolution_protocol import (
        EVOLUTION_MAX_MESSAGE_BYTES,
        EVOLUTION_PROTOCOL,
        EVOLUTION_PROTOCOL_VERSION,
    )
    from noah.selfdev_evolution_worker import serve

    def request(request_id, command, payload):
        return {
            "protocol": EVOLUTION_PROTOCOL,
            "version": EVOLUTION_PROTOCOL_VERSION,
            "id": request_id,
            "cmd": command,
            "payload": payload,
        }

    oversized = b"x" * (EVOLUTION_MAX_MESSAGE_BYTES + 100) + b"\n"
    ping = json.dumps(request(1, "ping", {})).encode("utf-8") + b"\n"
    malformed = json.dumps(request(2, "review", {
        "trigger": "test",
        "background": False,
        "usage_patterns": [{"source": "os_app", "path": "/private"}],
    })).encode("utf-8") + b"\n"
    shutdown = json.dumps(request(3, "shutdown", {})).encode("utf-8") + b"\n"
    output = io.StringIO()

    assert serve(
        io.BytesIO(oversized + ping + malformed + shutdown),
        output,
        data_dir=tmp_path,
        profile="Alice",
    ) == 0
    responses = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [item.get("id") for item in responses] == [1, 2, 3]
    assert responses[0]["result"]["state"] == "ready"
    assert responses[1]["ok"] is False
    assert responses[1]["error"] == "invalid_payload"
    assert responses[2]["result"]["stopping"] is True


def test_startup_failures_use_bounded_restart_backoff(tmp_path, monkeypatch):
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    client = SelfDevEvolutionCoreClient(tmp_path, "Alice")
    attempts = []
    monkeypatch.setattr(client, "_spawn", lambda: attempts.append(1) or False)

    assert client.start() is False
    assert len(attempts) == 1
    assert client.start() is False
    assert len(attempts) == 1

    client._restart_not_before = 0.0
    assert client.start() is False
    assert len(attempts) == 2
    assert client._start_failures == 2


def test_evolution_client_ipc_timeout_is_bounded(tmp_path):
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    class _Pipe:
        def __init__(self):
            self.lines = []

        def write(self, value):
            self.lines.append(value)

        def flush(self):
            pass

    class _UnresponsiveProcess:
        pid = 12345

        def __init__(self):
            self.stdin = _Pipe()

        def poll(self):
            return None

    client = SelfDevEvolutionCoreClient(tmp_path, "Alice")
    client._proc = _UnresponsiveProcess()
    started = time.monotonic()
    try:
        response = client._exchange("ping", {}, wait=True, timeout_s=0.1)
        elapsed = time.monotonic() - started
        assert response is None
        assert elapsed < 0.75
        assert len(client._proc.stdin.lines) == 1
    finally:
        client._proc = None


def test_cycle_timeout_terminates_worker_instead_of_leaving_job_running(tmp_path, monkeypatch):
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    class _Pipe:
        def write(self, _value):
            pass

        def flush(self):
            pass

        def close(self):
            pass

    class _RunningProcess:
        pid = 12345
        stdout = None

        def __init__(self):
            self.stdin = _Pipe()
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -15

        def kill(self):
            self.returncode = -9

        def wait(self, timeout=None):
            if self.returncode is None:
                raise TimeoutError(timeout)
            return self.returncode

    client = SelfDevEvolutionCoreClient(tmp_path, "Alice")
    process = _RunningProcess()
    client._proc = process
    monkeypatch.setattr(client, "_exchange", lambda *_args, **_kwargs: None)

    assert client.pulse(wait=True, timeout_s=5.0) is None
    assert process.poll() is not None
    assert client.running is False


def test_async_cycle_watchdog_stops_an_overdue_worker(tmp_path, monkeypatch):
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    class _Pipe:
        def close(self):
            pass

    class _RunningProcess:
        pid = 12347
        stdin = _Pipe()
        stdout = None

        def __init__(self):
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -15

        def kill(self):
            self.returncode = -9

        def wait(self, timeout=None):
            if self.returncode is None:
                raise TimeoutError(timeout)
            return self.returncode

    client = SelfDevEvolutionCoreClient(tmp_path, "Alice")
    process = _RunningProcess()
    client._proc = process
    client._watchdog_proc = process
    client._watchdog_request_id = 7
    client._watchdog_last_request_id = 7
    monkeypatch.setattr(
        client,
        "_exchange",
        lambda *_args, **_kwargs: {"ok": True, "result": {"busy": True}},
    )

    client._expire_cycle_watchdog(process, 7)
    assert process.poll() is not None
    assert client.running is False


def test_revoking_usage_consent_terminates_inflight_evolution_process(tmp_path):
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    class _Pipe:
        def close(self):
            pass

    class _RunningProcess:
        pid = 12346
        stdin = _Pipe()
        stdout = None

        def __init__(self):
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -15

        def kill(self):
            self.returncode = -9

        def wait(self, timeout=None):
            if self.returncode is None:
                raise TimeoutError(timeout)
            return self.returncode

    client = SelfDevEvolutionCoreClient(tmp_path, "Alice")
    process = _RunningProcess()
    client._proc = process
    client._usage_enabled = True

    assert client.configure_usage(
        enabled=False,
        retention_days=90,
        usage_provider=lambda: [],
    ) is True
    assert process.poll() is not None
    assert client.running is False
    assert client._usage_enabled is False
    assert client._usage_provider is None


def test_mind_profile_evolution_storage_moves_on_rename_and_delete(tmp_path):
    from noah.mind import Mind

    mind_root = tmp_path / "mind"
    mind = Mind(mind_root, profile="Alice", cfg={})
    old_dir = mind.evolution.dir
    mind.evolution.set_evolve(True)
    idea_id = mind.evolution.idea_add("Профильная идея", "Только для Alice")
    assert idea_id > 0

    assert mind.rename_profile("Alice", "Alicia") is True
    new_dir = mind.evolution.dir
    assert new_dir != old_dir
    assert not old_dir.exists()
    assert mind.profile == "Alicia"
    assert mind.evolution.evolve_enabled() is True
    assert [item["title"] for item in mind.evolution.ideas()] == ["Профильная идея"]

    assert mind.delete_profile("Alicia") is True
    assert not new_dir.exists()
    mind.close()


def test_enabling_self_development_preflights_isolated_core(tmp_path):
    from noah.mind import Mind

    class _UnavailableCore:
        def __init__(self):
            self.start_calls = 0

        def start(self):
            self.start_calls += 1
            return False

    mind = Mind(tmp_path / "mind", profile="Alice", cfg={})
    core = _UnavailableCore()
    mind._evolution_core = core
    try:
        message = mind.preprocess("включи саморазвитие")
        assert "отдельное ядро пока недоступно" in message
        assert mind.evolution.evolve_enabled() is True
        assert mind.evolution._load_state().get("cycles", 0) == 0
        assert core.start_calls == 1
    finally:
        mind.close()


def test_disabling_self_development_stops_running_child_core(tmp_path):
    from noah.mind import Mind

    class _RunningCore:
        def __init__(self):
            self.stopped = False

        def suspend(self, *, force=False):
            assert force is True
            self.stopped = True
            return True

    mind = Mind(tmp_path / "mind", profile="Alice", cfg={})
    core = _RunningCore()
    mind._evolution_core = core
    mind.evolution.set_evolve(True)
    try:
        message = mind.preprocess("выключи саморазвитие")
        assert "выключено" in message
        assert mind.evolution.evolve_enabled() is False
        assert core.stopped is True
    finally:
        mind.close()


def test_disabling_evolution_serializes_with_scheduled_pulse(tmp_path):
    from threading import Event, Thread
    from noah.mind import Mind

    class _RunningCore:
        def __init__(self):
            self.pulse_started = Event()
            self.release_pulse = Event()
            self.stopped = False

        def pulse(self, **_kwargs):
            self.pulse_started.set()
            assert self.release_pulse.wait(timeout=3.0)
            return {"accepted": True}

        def suspend(self, *, force=False):
            assert force is True
            self.stopped = True
            return True

    mind = Mind(tmp_path / "mind", profile="Alice", cfg={})
    core = _RunningCore()
    mind._evolution_core = core
    mind.evolution.set_evolve(True)
    pulse_thread = Thread(target=mind.pulse)
    disable_started = Event()
    disable_done = Event()

    def _disable():
        disable_started.set()
        mind._set_evolve(False)
        disable_done.set()

    disable_thread = Thread(target=_disable)
    try:
        pulse_thread.start()
        assert core.pulse_started.wait(timeout=3.0)
        disable_thread.start()
        assert disable_started.wait(timeout=3.0)
        assert disable_done.wait(timeout=0.05) is False
        assert mind.evolution.evolve_enabled() is True

        core.release_pulse.set()
        pulse_thread.join(timeout=3.0)
        disable_thread.join(timeout=3.0)
        assert not pulse_thread.is_alive()
        assert not disable_thread.is_alive()
        assert mind.evolution.evolve_enabled() is False
        assert core.stopped is True
    finally:
        core.release_pulse.set()
        if pulse_thread.ident is not None:
            pulse_thread.join(timeout=3.0)
        if disable_thread.ident is not None:
            disable_thread.join(timeout=3.0)
        mind.close()


def test_mind_with_attached_unavailable_core_fails_closed(tmp_path):
    from noah.mind import Mind

    class _UnavailableCore:
        def set_usage_provider(self, _provider):
            pass

        def configure_usage(self, **_kwargs):
            return True

        def review(self, *_args, **_kwargs):
            return None

        def pulse(self, **_kwargs):
            return None

        def suspend(self, **_kwargs):
            pass

    mind = Mind(tmp_path / "mind", profile="Alice", cfg={})
    try:
        mind.evolution.set_evolve(True)
        mind.set_evolution_core(_UnavailableCore())
        result = mind.mind_action("review_now", sync=True)
        assert result["status"] == "ok"
        assert "в основном ядре не запускается" in result["text"]
        assert mind.evolution._load_state().get("cycles", 0) == 0
        assert mind.pulse() is None
        assert mind.evolution._load_state().get("cycles", 0) == 0
    finally:
        mind.close()


def test_worker_is_idle_before_publishing_completion(tmp_path, monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from noah.selfdev_evolution_worker import EvolutionWorkerRuntime

    engine = SimpleNamespace(pulse=lambda **_flags: {"mode": "background", "cycles": 1})
    worker = EvolutionWorkerRuntime(tmp_path, "Alice", mind_factory=lambda *_: SimpleNamespace(evolution=engine))
    written = Event()
    state_at_completion = []

    def observe_write(message):
        state_at_completion.append((worker._job_lock.locked(), message.get("ok")))
        written.set()
        return True

    monkeypatch.setattr(worker, "_write", observe_write)
    assert worker._start_job(request_id=1, task="pulse", payload={"user_busy": False}, wait_for_result=True) is None
    assert written.wait(3)
    assert state_at_completion == [(False, True)]
