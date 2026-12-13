from __future__ import annotations

import os


class _FakeHandle:
    def __init__(self, payload):
        self._payload = payload

    def status(self):
        return dict(self._payload)


class _FakeProc:
    def __init__(self, pid=None, alive=True):
        self.pid = pid if pid is not None else os.getpid()
        self._alive = alive

    def poll(self):
        return None if self._alive else 1


def test_kernel_manager_live_snapshot_from_status():
    from noah.core_kernel_runtime import CoreKernelManager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("selfdev", process_isolated=True)
    mgr.set_handle("selfdev", _FakeHandle({
        "name": "selfdev",
        "kind": "evolution",
        "running": True,
        "pid": 12345,
        "profile": "default",
        "start_failures": 2,
        "restart_pending": False,
        "secret": "MUST_NOT_LEAK",
    }))

    snap = mgr.snapshot("selfdev")
    assert snap["name"] == "selfdev"
    assert snap["source"] == "live_handle"
    assert snap["managed"] is True
    assert snap["running"] is True
    assert snap["pid"] == 12345
    assert snap["profile"] == "default"
    assert snap["start_failures"] == 2
    assert "secret" not in snap
    assert "MUST_NOT_LEAK" not in str(snap)


def test_kernel_manager_supervisor_proc_snapshot():
    from noah.core_kernel_runtime import CoreKernelManager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    proc = _FakeProc(pid=os.getpid(), alive=True)
    mgr.register("supervisor", process_isolated=True)
    mgr.set_handle("supervisor_proc", proc)

    snap = mgr.snapshot("supervisor")
    assert snap["source"] == "live_handle"
    assert snap["pid"] == os.getpid()
    assert snap["running"] is True
    assert snap["pid_alive"] is True


def test_kernel_manager_main_snapshot():
    from noah.core_kernel_runtime import CoreKernelManager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    snap = mgr.snapshot("main")
    assert snap["source"] == "live_handle"
    assert snap["pid"] == os.getpid()
    assert snap["running"] is True
    assert snap["pid_alive"] is True


def test_cores_status_payload_prefers_live_manager(monkeypatch):
    from noah.core_kernel_runtime import CoreKernelManager, set_current_kernel_manager
    from noah.core_cores_runtime import cores_status_payload

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.set_handle("selfdev", _FakeHandle({
        "name": "selfdev",
        "kind": "evolution",
        "running": True,
        "pid": 4242,
        "profile": "default",
    }))
    set_current_kernel_manager(mgr)
    try:
        payload = cores_status_payload(probe_health=True, data_dir="/tmp/noah-test-missing")
        selfdev = [c for c in payload["cores"] if c["name"] == "selfdev"][0]
        assert selfdev["live"]["source"] == "live_handle"
        assert selfdev["live"]["pid"] == 4242
        # promoted into runtime for compatibility
        assert selfdev["runtime"]["known"] is True
        assert selfdev["runtime"]["pid"] == 4242
    finally:
        set_current_kernel_manager(None)


def test_cores_status_payload_without_probe_exposes_live(monkeypatch):
    from noah.core_kernel_runtime import CoreKernelManager, set_current_kernel_manager
    from noah.core_cores_runtime import cores_status_payload

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.set_handle("usage", _FakeHandle({
        "name": "usage",
        "kind": "usage_patterns",
        "running": False,
        "pid": None,
        "profile": "default",
        "enabled": True,
    }))
    set_current_kernel_manager(mgr)
    try:
        payload = cores_status_payload(probe_health=False)
        usage = [c for c in payload["cores"] if c["name"] == "usage"][0]
        assert usage["live"]["source"] == "live_handle"
        assert usage["live"]["running"] is False
        assert "runtime" not in usage  # no probe requested
    finally:
        set_current_kernel_manager(None)


def test_handle_kernel_adapter_uses_status_allowlist():
    from noah.cores.adapters import HandleKernelAdapter

    class H:
        def status(self):
            return {"running": True, "pid": 321, "profile": "p", "secret": "NOPE"}

    ad = HandleKernelAdapter("selfdev", H(), kind="selfdev")
    snap = ad.snapshot()
    assert snap["name"] == "selfdev"
    assert snap["source"] == "live_handle"
    assert snap["pid"] == 321
    assert snap["running"] is True
    assert "secret" not in snap


def test_supervisor_proc_adapter_snapshot_alive():
    from noah.cores.adapters import SupervisorProcAdapter

    ad = SupervisorProcAdapter(proc=_FakeProc(pid=os.getpid(), alive=True), ipc_client=object())
    snap = ad.snapshot()
    assert snap["name"] == "supervisor"
    assert snap["running"] is True
    assert snap["pid_alive"] is True
    assert snap["has_ipc_client"] is True


def test_manager_register_adapter():
    from noah.core_kernel_runtime import CoreKernelManager
    from noah.cores.adapters import HandleKernelAdapter

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register_adapter(HandleKernelAdapter("usage", _FakeHandle({"running": True, "pid": 77}), kind="usage"))
    snap = mgr.snapshot("usage")
    assert snap["source"] == "live_handle"
    assert snap["pid"] == 77
