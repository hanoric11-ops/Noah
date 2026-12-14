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


def test_main_runtime_meta_write_format_and_pid_guarded_removal(tmp_path):
    import os
    import time as time_mod
    from types import SimpleNamespace

    from noah.core_runtime_meta_runtime import (
        remove_main_runtime_meta,
        runtime_meta_path,
        write_main_runtime_meta,
    )

    core = SimpleNamespace(_data_dir=tmp_path)
    meta_path = runtime_meta_path(
        core, path_class=Path, app_data_dir_fn=lambda: str(tmp_path)
    )
    assert meta_path == tmp_path / "main_runtime.json"

    # No data dir and a failing app_data_dir fallback -> None (write is a no-op).
    assert (
        runtime_meta_path(
            SimpleNamespace(),
            path_class=Path,
            app_data_dir_fn=lambda: (_ for _ in ()).throw(RuntimeError("no dir")),
        )
        is None
    )

    # The runtime reaches the path through the core facade, like noah.core does.
    core._main_runtime_meta_path = lambda: meta_path
    write_main_runtime_meta(core, os_module=os, time_module=time_mod)
    assert meta_path.exists()
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    assert data["core"] == "main"
    assert data["kind"] == "main"
    assert data["protocol"] == "noah.bus"
    assert data["protocol_version"] == 1
    assert data["pid"] == os.getpid()
    assert data["data_dir"] == str(tmp_path)
    assert "token" not in data
    if os.name != "nt":
        assert (meta_path.stat().st_mode & 0o777) == 0o600

    # A foreign pid must keep the file (probe contract: liveness of that pid).
    meta_path.write_text(json.dumps(dict(data, pid=os.getpid() + 999999)), encoding="utf-8")
    remove_main_runtime_meta(core, os_module=os)
    assert meta_path.exists()

    # Our own pid -> removed.
    meta_path.write_text(json.dumps(data), encoding="utf-8")
    remove_main_runtime_meta(core, os_module=os)
    assert not meta_path.exists()


def test_noah_core_runtime_meta_and_proactive_facades_delegate(monkeypatch):
    from noah import core as core_mod

    seen: dict = {}

    def fake_write(core, *, os_module, time_module):
        seen["write"] = (core, os_module, time_module)

    def fake_remove(core, *, os_module):
        seen["remove"] = (core, os_module)

    def fake_path(core, *, path_class, app_data_dir_fn):
        seen["path"] = (core, path_class, app_data_dir_fn)
        return "meta.json"

    def fake_proactive(core, **kwargs):
        seen["proactive"] = (core, kwargs)
        return {"ok": True}

    monkeypatch.setattr(core_mod, "_write_main_runtime_meta_runtime", fake_write)
    monkeypatch.setattr(core_mod, "_remove_main_runtime_meta_runtime", fake_remove)
    monkeypatch.setattr(core_mod, "_runtime_meta_path_runtime", fake_path)
    monkeypatch.setattr(core_mod, "collect_proactive_context", fake_proactive)

    obj = core_mod.NoahCore.__new__(core_mod.NoahCore)  # skip heavy __init__
    obj._data_dir = None

    obj._write_main_runtime_meta()
    obj._remove_main_runtime_meta()
    assert obj._main_runtime_meta_path() == "meta.json"
    assert obj._collect_proactive_context() == {"ok": True}

    assert seen["write"][0] is obj
    assert seen["remove"][0] is obj
    assert seen["path"][0] is obj
    assert seen["proactive"][0] is obj
    # The fullscreen probe now lives in noah.ui.window_perch and is passed
    # as a callable (the background runtime keeps its no-UI boundary).
    assert callable(seen["proactive"][1].get("fullscreen_probe"))
