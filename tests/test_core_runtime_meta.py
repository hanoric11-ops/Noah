import json
import os
import subprocess
import sys
from pathlib import Path


def test_selfdev_evolution_client_writes_runtime_meta(tmp_path):
    from noah.selfdev_evolution_core import SelfDevEvolutionCoreClient

    client = SelfDevEvolutionCoreClient(tmp_path, "default")
    # Fake a running process object (use current process pid for liveness checks in probe).
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        client._write_runtime_meta(proc)
        meta_path = tmp_path / "selfdev_evolution_runtime.json"
        assert meta_path.exists()
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        assert data["core"] == "selfdev"
        assert data["pid"] == proc.pid
        assert data["profile"] == "default"
        assert "token" not in data

        client._remove_runtime_meta(expected_pid=proc.pid)
        assert not meta_path.exists()
    finally:
        proc.kill()
        proc.wait(timeout=5)


def test_selfdev_usage_client_writes_runtime_meta(tmp_path):
    from noah.selfdev_core import SelfDevCoreClient

    client = SelfDevCoreClient(tmp_path, "default", enabled=False)
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        client._write_runtime_meta(proc)
        meta_path = tmp_path / "selfdev_usage_runtime.json"
        assert meta_path.exists()
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        assert data["core"] == "usage"
        assert data["pid"] == proc.pid
        assert data["profile"] == "default"
        assert "token" not in data

        # wrong pid should not remove
        client._remove_runtime_meta(expected_pid=proc.pid + 999999)
        assert meta_path.exists()
        client._remove_runtime_meta(expected_pid=proc.pid)
        assert not meta_path.exists()
    finally:
        proc.kill()
        proc.wait(timeout=5)


def test_probe_runtime_status_main_prefers_runtime_file(tmp_path):
    import json
    from noah.cores.runtime import probe_runtime_status

    # No file -> fallback to current process
    res = probe_runtime_status("main", data_dir=tmp_path)
    assert res["known"] is True
    assert res["pid_alive"] is True
    assert res.get("kind") == "current_process"

    # With file -> use file pid (simulate another process pid that is alive: use our own pid)
    meta = {
        "core": "main",
        "pid": 999999999,
        "started_at": 1.0,
        "protocol": "noah.bus",
        "protocol_version": 1,
    }
    (tmp_path / "main_runtime.json").write_text(json.dumps(meta), encoding="utf-8")
    res2 = probe_runtime_status("main", data_dir=tmp_path)
    assert res2["known"] is True
    assert res2["pid"] == 999999999
    assert res2["pid_alive"] is False  # pid should not exist
    assert "kind" not in res2
