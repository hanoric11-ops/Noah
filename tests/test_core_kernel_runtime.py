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


class _FakeLifecycleHandle:
    def __init__(self):
        self.started = 0
        self.closed = 0
        self.restarted = 0
        self.running = False
        self.pid = 555

    def start(self):
        self.started += 1
        self.running = True
        return True

    def close(self):
        self.closed += 1
        self.running = False
        return None

    def restart(self):
        self.restarted += 1
        self.running = True
        return True

    def status(self):
        return {"name": "selfdev", "running": self.running, "pid": self.pid if self.running else None}




def test_handle_kernel_adapter_start_stop_restart():
    from noah.cores.adapters import HandleKernelAdapter

    h = _FakeLifecycleHandle()
    ad = HandleKernelAdapter("selfdev", h, kind="selfdev")
    s = ad.start()
    assert s["ok"] is True
    assert s["op"] == "start"
    assert h.started == 1
    assert h.running is True

    st = ad.stop()
    assert st["ok"] is True
    assert st["op"] == "stop"
    assert h.closed == 1
    assert h.running is False

    r = ad.restart()
    assert r["ok"] is True
    assert r["op"] == "restart"
    # restart() method exists on handle -> used directly
    assert h.restarted == 1


def test_handle_kernel_adapter_restart_fallback_stop_start():
    from noah.cores.adapters import HandleKernelAdapter

    class H:
        def __init__(self):
            self.started = 0
            self.closed = 0
            self.running = True

        def start(self):
            self.started += 1
            self.running = True
            return True

        def close(self):
            self.closed += 1
            self.running = False
            return True

        def status(self):
            return {"running": self.running}

    h = H()
    ad = HandleKernelAdapter("usage", h, kind="usage")
    # no restart() method -> fallback to stop+start
    res = ad.restart()
    assert res["ok"] is True
    assert h.closed == 1
    assert h.started == 1
    assert res["op"] == "restart"


def test_handle_kernel_adapter_no_handle_errors():
    from noah.cores.adapters import HandleKernelAdapter

    ad = HandleKernelAdapter("selfdev", None)
    assert ad.start()["ok"] is False
    assert ad.start()["error"] == "no_handle"
    assert ad.stop()["ok"] is False
    assert ad.restart()["ok"] is False


def test_manager_control_kernel_lifecycle():
    from noah.core_kernel_runtime import CoreKernelManager

    h = _FakeLifecycleHandle()
    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("selfdev", h, kind="selfdev", process_isolated=True)

    r = mgr.control_kernel("selfdev", "status")
    assert r["ok"] is True
    assert r["op"] == "status"
    assert r["snapshot"]["name"] == "selfdev"

    r = mgr.control_kernel("selfdev", "start")
    assert r["ok"] is True
    assert h.started == 1

    r = mgr.control_kernel("selfdev", "stop")
    assert r["ok"] is True
    assert h.closed == 1

    r = mgr.control_kernel("selfdev", "restart")
    assert r["ok"] is True
    assert h.restarted == 1


def test_manager_control_main_protected_and_ensure_running():
    from noah.core_kernel_runtime import CoreKernelManager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    for op in ("start", "stop", "restart"):
        r = mgr.control_kernel("main", op)
        assert r["ok"] is False
        assert r["error"] == "main_kernel_control_denied"

    r = mgr.control_kernel("main", "ensure_running")
    assert r["ok"] is True
    assert r["already_running"] is True
    assert r["snapshot"]["name"] == "main"


def test_manager_control_unknown_and_unsupported_op():
    from noah.core_kernel_runtime import CoreKernelManager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    r = mgr.control_kernel("nope", "status")
    assert r["ok"] is False
    assert r["error"] == "unknown_kernel"

    r = mgr.control_kernel("selfdev", "reboot")
    assert r["ok"] is False
    assert r["error"] == "unsupported_op"


def test_manager_ensure_running_idempotent_and_noop_for_nonstartable():
    from noah.core_kernel_runtime import CoreKernelManager

    # running handle -> already_running
    h = _FakeLifecycleHandle()
    h.running = True
    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("selfdev", h, kind="selfdev", process_isolated=True)
    r = mgr.ensure_running("selfdev")
    assert r["ok"] is True
    assert r["already_running"] is True
    assert h.started == 0

    # not startable (no handle) -> noop
    mgr2 = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr2.register("gateway", kind="gateway", process_isolated=False)
    r2 = mgr2.ensure_running("gateway")
    assert r2["ok"] is True
    assert r2.get("noop") is True
    assert r2.get("reason") == "not_startable"


def test_supervisor_proc_adapter_controller():
    from noah.cores.adapters import SupervisorProcAdapter

    calls = []

    def start():
        calls.append("start")
        return {"ok": True, "pid": 999}

    def stop():
        calls.append("stop")
        return {"ok": True}

    ad = SupervisorProcAdapter()
    assert ad.can_start() is False
    ad.set_controller(start_fn=start, stop_fn=stop)
    assert ad.can_start() is True
    assert ad.can_stop() is True

    r = ad.start()
    assert r["ok"] is True
    assert r.get("pid") == 999
    r = ad.stop()
    assert r["ok"] is True
    r = ad.restart()
    assert r["ok"] is True
    # restart = stop + start
    assert calls == ["start", "stop", "stop", "start"]


def test_cores_control_action_status_and_errors():
    from noah.actions.cores_control import cores_control
    from noah.core_kernel_runtime import CoreKernelManager, set_current_kernel_manager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("usage", _FakeLifecycleHandle(), kind="usage", process_isolated=True)
    set_current_kernel_manager(mgr)
    try:
        out = cores_control("usage", "status")
        assert "ядро=usage" in out
        assert "op=status" in out

        out2 = cores_control("bad", "status")
        assert "Неизвестное ядро" in out2

        out3 = cores_control("usage", "boom")
        assert "Неизвестная операция" in out3
    finally:
        set_current_kernel_manager(None)


def test_cores_control_action_lifecycle():
    from noah.actions.cores_control import cores_control
    from noah.core_kernel_runtime import CoreKernelManager, set_current_kernel_manager

    h = _FakeLifecycleHandle()
    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("usage", h, kind="usage", process_isolated=True)
    set_current_kernel_manager(mgr)
    try:
        out = cores_control("usage", "start")
        assert "ok=True" in out
        assert h.started == 1
        out = cores_control("usage", "stop")
        assert "ok=True" in out
        assert h.closed == 1
    finally:
        set_current_kernel_manager(None)


def test_handle_kernel_adapter_preserves_safe_inprocess_status_fields():
    from noah.cores.adapters import HandleKernelAdapter

    class IndexLike:
        def status(self):
            return {
                "name": "index",
                "running": True,
                "ready": True,
                "files": 123,
                "scanning": False,
                "roots_count": 2,
                "fts5": True,
                "roots": ["/secret/path"],  # must NOT be exposed
            }

    ad = HandleKernelAdapter("index", IndexLike(), kind="index", process_isolated=False)
    snap = ad.snapshot()
    assert snap["name"] == "index"
    assert snap["source"] == "live_handle"
    assert snap["running"] is True
    assert snap["ready"] is True
    assert snap["files"] == 123
    assert snap["scanning"] is False
    assert snap["roots_count"] == 2
    assert "roots" not in snap


def test_handle_kernel_adapter_running_attr_fallback():
    from noah.cores.adapters import HandleKernelAdapter

    class GatewayLike:
        running = True

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

    ad = HandleKernelAdapter("gateway", GatewayLike(), kind="gateway", process_isolated=False)
    snap = ad.snapshot()
    assert snap["source"] == "live_handle"
    assert snap["running"] is True
    assert ad.can_start() is True
    assert ad.can_stop() is True


def test_readonly_handle_adapter_exposes_status_but_not_control():
    from noah.cores.adapters import ReadOnlyHandleAdapter

    class IndexLike:
        def status(self):
            return {"running": True, "files": 10, "scanning": False}

        def stop(self):
            raise RuntimeError("should not be called")

    ad = ReadOnlyHandleAdapter("index", IndexLike(), kind="index", process_isolated=False)
    snap = ad.snapshot()
    assert snap["source"] == "live_handle"
    assert snap["running"] is True
    assert snap["files"] == 10
    assert ad.can_start() is False
    assert ad.can_stop() is False
    assert ad.start()["ok"] is False
    assert ad.stop()["ok"] is False



def test_manager_bootstrap_known_kernels_registers_all_registry_cores():
    from noah.core_kernel_runtime import CoreKernelManager

    m = CoreKernelManager(data_dir="/tmp/noah-test")
    m.bootstrap_known_kernels()
    snaps = m.snapshots()
    for name in ("main", "supervisor", "selfdev", "usage", "remote", "gateway", "index", "voice"):
        assert name in snaps
        assert snaps[name]["name"] == name
    assert snaps["main"]["running"] is True
    assert snaps["main"]["source"] == "live_handle"
    # metadata from registry/bootstrap
    assert snaps["supervisor"]["entrypoint"] == "noah.supervisor_worker:main"
    assert snaps["selfdev"]["entrypoint"] == "noah.selfdev_evolution_worker:main"
    # non-secret runtime meta filenames
    assert snaps["supervisor"].get("meta_file") == "supervisor_ipc.json"
    assert snaps["selfdev"].get("meta_file") == "selfdev_evolution_runtime.json"
    assert snaps["usage"].get("meta_file") == "selfdev_usage_runtime.json"



def test_manager_component_snapshots_use_same_pattern():
    from noah.core_kernel_runtime import CoreKernelManager

    class BusLike:
        def status(self):
            return {"running": True, "ready": True}

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.bootstrap_known_kernels()
    mgr.register_component("bus", BusLike(), kind="component", process_isolated=False,
                           entrypoint="noah.bus:BusClient", protocol="ws-bus")
    comps = mgr.component_snapshots()
    assert "bus" in comps
    snap = comps["bus"]
    assert snap["name"] == "bus"
    assert snap["source"] == "live_handle"
    assert snap["running"] is True
    # component should not be treated as a kernel control target name collision by default;
    # kernels are still present
    kernels = mgr.snapshots()
    assert "main" in kernels


def test_manager_health_tick_backoff_and_recovery(monkeypatch):
    from noah.core_kernel_runtime import CoreKernelManager

    class FlakyHandle:
        def __init__(self):
            self.running = False
            self.starts = 0

        def start(self):
            self.starts += 1
            # fail first time, succeed later
            if self.starts == 1:
                return False
            self.running = True
            return True

        def close(self):
            self.running = False

        def status(self):
            return {"running": self.running, "pid": 1 if self.running else None}

    h = FlakyHandle()
    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("selfdev", h, kind="selfdev", process_isolated=True)

    t = 1000.0
    r1 = mgr.health_tick(["selfdev"], now=t)
    assert r1["results"]["selfdev"]["ok"] is False
    assert h.starts == 1
    # within backoff -> skipped
    r2 = mgr.health_tick(["selfdev"], now=t + 1.0)
    assert r2["results"]["selfdev"].get("skipped") == "backoff"
    assert h.starts == 1
    # after backoff -> retry and succeed
    r3 = mgr.health_tick(["selfdev"], now=t + 20.0)
    assert r3["results"]["selfdev"]["ok"] is True
    assert h.starts == 2
    # now running -> already running, no extra start
    r4 = mgr.health_tick(["selfdev"], now=t + 21.0)
    assert r4["results"]["selfdev"]["ok"] is True
    assert h.starts == 2


def test_cores_status_payload_includes_components_and_health():
    from noah.core_kernel_runtime import CoreKernelManager, set_current_kernel_manager
    from noah.core_cores_runtime import cores_status_payload

    class _Comp:
        def status(self):
            return {"running": True, "ready": True, "secret": "NOPE"}

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.bootstrap_known_kernels()
    mgr.register_component("bus", _Comp(), kind="component", process_isolated=False)
    mgr.health_tick(["selfdev"], now=100.0)
    set_current_kernel_manager(mgr)
    try:
        payload = cores_status_payload(probe_health=False)
        assert "components" in payload
        assert "bus" in payload["components"]
        bus = payload["components"]["bus"]
        assert bus["source"] == "live_handle"
        assert "secret" not in bus
        assert "health" in payload
        assert "kernels" in payload["health"]
        assert "selfdev" in payload["health"]["kernels"]
    finally:
        set_current_kernel_manager(None)


def test_manager_health_report_contains_non_secret_fields():
    from noah.core_kernel_runtime import CoreKernelManager

    mgr = CoreKernelManager(data_dir="/tmp/noah-test")
    mgr.register("selfdev", kind="selfdev", process_isolated=True)
    # no handle => ensure_running will be noop/not_startable (ok)
    res = mgr.health_tick(["selfdev"], now=10.0)
    assert res["ok"] is True
    rep = mgr.health_report()
    assert rep["ok"] is True
    assert "selfdev" in rep["kernels"]
    entry = rep["kernels"]["selfdev"]
    for k in ("failures", "backoff_s", "last_attempt_ts", "last_ok_ts", "last_error"):
        assert k in entry
    assert "token" not in str(rep).lower()
    assert "secret" not in str(rep).lower()


def test_cores_control_bus_message_owner_only():
    from noah.core_message_runtime import process_non_chat_message

    class FakeCore:
        _kernel_manager = None

    class Scope:
        tier = "guest"

    res = process_non_chat_message(
        FakeCore(),
        {"type": "cores.control"},
        "cores.control",
        {"name": "selfdev", "op": "status"},
        Scope(),
        None,
        False,
        journal_log=lambda *a, **k: None,
        path_class=__import__('pathlib').Path,
        datetime_module=__import__('datetime').datetime,
        clip_store_class=object,
        screen_reader=lambda: None,
    )
    assert isinstance(res, dict)
    assert res.get("status") == "denied"
