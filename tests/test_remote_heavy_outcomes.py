import pytest


@pytest.mark.parametrize(("kind", "params", "expected"), [
    ("unknown-fixture", {}, "error"),
    ("action", {"name": "missing-fixture"}, "error"),
    ("action", {"name": "fixture", "args": {}}, "denied"),
])
def test_heavy_rejected_work_is_not_reported_done(monkeypatch, kind, params, expected):
    from noah import actions
    from noah.remote import sync

    monkeypatch.setattr(sync, "_HEAVY_JOBS", {})
    monkeypatch.setattr("noah.remote_live.push", lambda packet: None)
    monkeypatch.setattr("noah.config.load", lambda **kw: {})
    monkeypatch.setitem(actions.REGISTRY, "fixture", object())
    monkeypatch.setattr(actions, "effective_risk", lambda *args: "deny")
    job = sync.start_heavy_job(kind=kind, params=params, sync_wait_s=3)
    assert job["status"] == expected
    assert job["error"] and not job["artifacts"]


def test_heavy_http_final_status_and_event_agree(monkeypatch):
    import http.client
    import json
    import threading
    from noah.remote import RemoteServer, _RemoteState, sync

    monkeypatch.setattr(sync, "_HEAVY_JOBS", {})
    monkeypatch.setattr(_RemoteState, "start", lambda self: None)
    monkeypatch.setattr(_RemoteState, "stop", lambda self: None)
    events = []
    published = threading.Event()

    def push(packet):
        events.append(packet)
        published.set()

    monkeypatch.setattr("noah.remote_live.push", push)
    server = RemoteServer(port=0, token="fixture-heavy", relay_cfg={"enabled": False})

    def request(method, path, data=None):
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        try:
            conn.request(method, path, body=json.dumps(data) if data is not None else None,
                         headers={"X-Noah-Token": "fixture-heavy", "Content-Type": "application/json"})
            response = conn.getresponse()
            assert response.status == 200
            return json.loads(response.read())
        finally:
            conn.close()

    try:
        server.start()
        started = request("POST", "/api/heavy", {"kind": "unknown-fixture", "sync_wait_s": 3})
        assert started["ok"] is True  # Request accepted, not the job result.
        assert started["status"] == "error"
        listed = request("GET", "/api/heavy/" + started["job_id"])["job"]
        assert listed["status"] == "error" and listed["error"] and not listed["artifacts"]
        assert published.wait(3)
        assert events[-1]["status"] == listed["status"]
    finally:
        server.stop()


def test_heavy_confirmation_and_structured_action_failures(monkeypatch):
    from noah import actions
    from noah.actions.registry import Action
    from noah.remote import sync

    monkeypatch.setattr(sync, "_HEAVY_JOBS", {})
    monkeypatch.setattr("noah.remote_live.push", lambda packet: None)
    monkeypatch.setattr("noah.config.load", lambda **kw: {})
    called = []
    name = "fixture_heavy_action"

    def run():
        called.append(True)
        return '{"ok": false, "error": "fixture"}'

    monkeypatch.setitem(actions.REGISTRY, name, Action(name=name, description="fixture",
                                                     parameters={}, risk="safe", func=run))
    monkeypatch.setattr(actions, "effective_risk", lambda *args: "confirm")
    args = {"kind": "action", "params": {"name": name}, "sync_wait_s": 3}
    assert sync.start_heavy_job(**args)["status"] == "confirmation_required"
    assert not called
    assert sync.start_heavy_job(**args, confirmed=True)["status"] == "error"
    assert called == [True]


def test_heavy_reports_registry_execution_exception(monkeypatch):
    from noah import actions
    from noah.actions.registry import Action
    from noah.remote import sync

    monkeypatch.setattr(sync, "_HEAVY_JOBS", {})
    monkeypatch.setattr("noah.remote_live.push", lambda packet: None)
    monkeypatch.setattr("noah.config.load", lambda **kw: {})
    monkeypatch.setattr(actions, "effective_risk", lambda *args: "safe")

    def fail():
        raise OSError("fixture exception")

    name = "fixture_heavy_fault"
    monkeypatch.setitem(actions.REGISTRY, name, Action(name=name, description="fixture",
                                                     parameters={}, risk="safe", func=fail))
    job = sync.start_heavy_job(kind="action", params={"name": name}, sync_wait_s=3)
    assert job["status"] == "error" and "fixture exception" in job["error"]


def test_http_retries_reuse_running_job_and_reject_changed_payload(monkeypatch):
    import http.client
    import json
    import threading
    from noah.remote import RemoteServer, _RemoteState, sync

    monkeypatch.setattr(sync, "_HEAVY_JOBS", {})
    monkeypatch.setattr(_RemoteState, "start", lambda self: None)
    monkeypatch.setattr(_RemoteState, "stop", lambda self: None)
    monkeypatch.setattr("noah.remote_live.push", lambda packet: None)
    entered, finish, completed = threading.Event(), threading.Event(), threading.Event()
    executed = []

    def work(*args):
        executed.append(args)
        entered.set()
        finish.wait(5)
        completed.set()
        return "fixture success"

    monkeypatch.setattr(sync, "_run_heavy_target", work)
    server = RemoteServer(port=0, token="fixture-heavy", relay_cfg={"enabled": False})

    def post(payload):
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        try:
            conn.request("POST", "/api/heavy", json.dumps(payload),
                         {"X-Noah-Token": "fixture-heavy", "Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    payload = {"kind": "fixture", "prompt": "one", "request_id": "request-1"}
    try:
        server.start()
        status, first = post(payload)
        assert status == 200 and entered.wait(3)
        status, duplicate = post(payload)
        assert status == 200 and duplicate["job_id"] == first["job_id"]
        assert post({**payload, "prompt": "changed"})[0] == 409
        finish.set()
        status, settled = post({**payload, "sync_wait_s": 3})
        assert status == 200 and settled["job_id"] == first["job_id"]
        assert settled["status"] == "done" and len(executed) == 1
    finally:
        finish.set()
        completed.wait(3)
        server.stop()


def test_heavy_capacity_preserves_active_and_retryable_jobs(monkeypatch):
    import threading
    from noah.remote import sync

    monkeypatch.setattr(sync, "_HEAVY_JOBS", {})
    monkeypatch.setattr(sync, "_MAX_HEAVY_HISTORY", 1)
    monkeypatch.setattr("noah.remote_live.push", lambda packet: None)
    release = threading.Event()
    monkeypatch.setattr(sync, "_run_heavy_target", lambda *args: release.wait(5) and "finished")
    first = sync.start_heavy_job(kind="fixture", request_id="first")
    try:
        with pytest.raises(sync.HeavyJobRequestError) as full:
            sync.start_heavy_job(kind="fixture", request_id="second")
        assert full.value.status == 429
        assert sync.get_heavy_job(first["job_id"])["status"] == "running"
    finally:
        release.set()
    retry = sync.start_heavy_job(kind="fixture", request_id="first", sync_wait_s=3)
    assert retry["status"] == "done" and retry["job_id"] == first["job_id"]
    with pytest.raises(sync.HeavyJobRequestError) as full:
        sync.start_heavy_job(kind="fixture", request_id="second")
    assert full.value.status == 429
    until = sync._HEAVY_JOBS[first["job_id"]]["_retry_until"]
    monkeypatch.setattr(sync.time, "monotonic", lambda: until + 1)
    assert sync.start_heavy_job(kind="fixture", request_id="second", sync_wait_s=3)["status"] == "done"
    assert sync.get_heavy_job(first["job_id"]) is None
