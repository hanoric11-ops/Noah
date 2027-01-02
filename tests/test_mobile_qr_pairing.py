import concurrent.futures
import http.client
import json

import pytest
from urllib.parse import parse_qs, urlsplit

from noah.remote import RemoteServer, _RemoteState
from noah.remote.pairing import MobilePairing


def test_pairing_rotates_expires_and_is_consumed_once():
    now = [0]
    pairing = MobilePairing(clock=lambda: now[0])
    old, _ = pairing.issue()
    current, ttl = pairing.issue()
    assert old != current and pairing.exchange(old) is None
    now[0] += ttl
    assert pairing.exchange(current) is None
    fresh, _ = pairing.issue()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        tokens = [token for token in pool.map(pairing.exchange, [fresh] * 4) if token]
    assert len(tokens) == 1 and pairing.accepts(tokens[0])
    pairing.revoke_all()
    assert not pairing.accepts(tokens[0])


@pytest.mark.parametrize("windows_package", [False, True])
def test_mobile_qr_loopback_has_no_owner_token_and_only_mobile_routes(monkeypatch, tmp_path, windows_package):
    monkeypatch.setattr("noah.remote_share.app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(_RemoteState, "start", lambda self: None)
    monkeypatch.setattr(_RemoteState, "stop", lambda self: None)
    monkeypatch.setattr("noah.remote.lan_ip_candidates", lambda: ["192.168.17.2"])
    monkeypatch.setattr(_RemoteState, "ask_chat", lambda self, text, rid, session_id: {"ok": True, "answer": text})
    server = RemoteServer(port=0, token="fixture-owner-token", relay_cfg={"enabled": False})

    def request(path, *, token="", body=None):
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Noah-Token"] = token
        try:
            conn.request("GET" if body is None else "POST", path,
                         json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            raw = response.read().decode()
            return response.status, raw
        finally:
            conn.close()

    try:
        server.start()
        assert request("/api/mobile-pairing/issue", body={})[0] == 401
        if windows_package:
            reason = "Screen unavailable in this Windows package"
            monkeypatch.setattr("noah.remote.screen_rtc.screen_rtc_unavailable_reason", lambda: reason)
            for grant in ({"screen": True}, {"control": True}):
                status, raw = request("/api/mobile-pairing/issue", token="fixture-owner-token", body=grant)
                assert status == 409 and json.loads(raw) == {"ok": False, "error": reason}
        status, raw = request("/api/mobile-pairing/issue", token="fixture-owner-token", body={})
        assert status == 200 and "fixture-owner-token" not in raw
        uri = urlsplit(json.loads(raw)["uri"])
        qr = parse_qs(uri.query)
        assert (uri.scheme, uri.netloc) == ("noah", "connect")
        assert set(qr) == {"lan", "pair"} and qr["lan"] == [f"192.168.17.2:{server.port}"]
        code = qr["pair"][0]
        assert request("/api/status", token=code)[0] == 401
        status, raw = request("/api/mobile-pairing/exchange", body={"code": code})
        token = json.loads(raw)["token"]
        assert status == 200 and token.startswith("nm_")
        assert request("/api/mobile-pairing/exchange", body={"code": code})[0] == 403
        status, page = request("/?token=" + token)
        assert status == 200 and token in page and "fixture-owner-token" not in page
        assert "tab-btn-chat" in page and "tab-btn-sync" in page
        status, status_raw = request("/api/status?probe=1", token=token)
        assert status == 200 and set(json.loads(status_raw)) == {"ok", "core"}
        monkeypatch.setattr("noah.remote.list_chat_sessions", lambda **kw: [])
        monkeypatch.setattr("noah.remote.get_relay_status", lambda: {
            "connected": True, "configured": True, "public_url": "https://private-relay.example"})
        monkeypatch.setattr("noah.remote_live.collect_pc_monitor", lambda: {
            "cpu_pct": 12, "profile": "private-profile"})
        monkeypatch.setattr("noah.remote.collect_full_sync", lambda **kw: {"memory": "owner-only"})
        status, sync_raw = request("/api/sync", token=token)
        assert status == 200
        assert json.loads(sync_raw) == {
            "ok": True, "sessions": [], "active_session": "", "history": [], "screen_allowed": False, "control_allowed": False,
            "monitor": {"cpu_pct": 12}, "relay": {"configured": True, "connected": True},
        }
        assert json.loads(request("/api/sync", token="fixture-owner-token")[1])["memory"] == "owner-only"
        server.state.push_event({"type": "notify.show", "text": "owner-only"})
        assert json.loads(request("/api/events", token=token)[1]) == {
            "ok": True, "events": [], "screen_allowed": False, "control_allowed": False,
        }
        assert "owner-only" in request("/api/events", token="fixture-owner-token")[1]
        assert request("/api/chat", token=token, body={"text": "fixture"})[0] == 200
        for path in ("/api/keys", "/api/pairing", "/v1/models", "/api/screenshot", "/api/monitor"):
            assert request(path, token=token)[0] == 401
        for path in ("/api/action", "/api/confirm", "/api/mobile-pairing/issue"):
            assert request(path, token=token, body={})[0] == 401
        assert request("/api/sessions", token=token, body={"action": "delete", "session": "one"})[0] == 403
        upload = {"name": "note.txt", "text": "mobile file"}
        assert request("/api/share/upload", token=token, body=upload)[0] == 200
        assert request("/api/share/upload", token=token, body={**upload, "text": "overwrite"})[0] == 409
        (tmp_path / "share" / "pc.txt").write_text("desktop file")
        (tmp_path / "share" / "link.txt").symlink_to(tmp_path / "share" / "pc.txt")
        assert request("/api/share/link.txt", token=token)[0] == 404
        assert "link.txt" not in request("/api/share", token=token)[1]
        assert request("/api/share/pc.txt", token=token) == (200, "desktop file")
        assert request("/api/share/note.txt", token=token) == (200, "mobile file")
        assert "pc.txt" in request("/api/share", token=token)[1]
        assert request("/api/share/%2E%2E%2Fpc.txt", token=token)[0] == 404
        for action in ("delete", "telegram"):
            assert request("/api/share/" + action, token=token, body=upload)[0] == 401

        assert request("/api/mobile-pairing/revoke", token="fixture-owner-token", body={})[0] == 200
        assert request("/api/status", token=token)[0] == 401
    finally:
        server.stop()


def test_qr_embeds_only_mobile_relay_settings(monkeypatch):
    from types import SimpleNamespace
    import noah.remote as remote

    monkeypatch.setattr(_RemoteState, "start", lambda self: None)
    monkeypatch.setattr(_RemoteState, "stop", lambda self: None)
    monkeypatch.setattr(remote, "lan_ip_candidates", lambda: ["192.168.17.2"])
    srv = RemoteServer(port=0, token="fixture-owner-token", relay_cfg={"enabled": False})
    srv.start()
    def issue():
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
        try:
            conn.request("POST", "/api/mobile-pairing/issue", "{}", {"X-Noah-Token": "fixture-owner-token"})
            response = conn.getresponse()
            assert response.status == 200
            raw = response.read().decode()
            assert "fixture-owner-token" not in raw and "fixture-tunnel-secret" not in raw
            return parse_qs(urlsplit(json.loads(raw)["uri"]).query)
        finally:
            conn.close()

    try:
        relay = SimpleNamespace(raw_url="wss://relay.example.org/ws/pc", client_key="web-client-key",
                                secret="fixture-tunnel-secret", node_id="living-room", trusted_devices=[],
                                require_trusted_device=False, mobile_pairing=srv.state.mobile_pairing)
        with monkeypatch.context() as m:
            m.setattr(remote, "_ACTIVE_RELAY", relay)
            qr = issue()
            assert qr["relay"] == ["https://relay.example.org"]
            assert qr["node"] == ["living-room"] and qr["rk"] == ["web-client-key"]
            relay.trusted_devices = ["already-trusted"]
            assert set(issue()) == {"lan", "pair"}
            relay.trusted_devices = []
            relay.require_trusted_device = True
            assert set(issue()) == {"lan", "pair"}
            relay.require_trusted_device = False
            relay.raw_url = "ws://relay.example.org/ws/pc"
            assert set(issue()) == {"lan", "pair"}
    finally:
        srv.stop()


def test_paired_page_escapes_transport_data_before_embedding_in_script():
    from noah.remote import _html_page
    page = _html_page("test-token", paired=True, transport={"device": "</script><script>alert(1)</script>"})
    assert "<script>alert(1)</script>" not in page
    assert r'"device": "\u003c/script>\u003cscript>alert(1)\u003c/script>"' in page


def test_paired_poll_reconnect_threshold_and_auth_failure():
    import shutil
    import subprocess
    import pytest
    from noah.remote import _html_page

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js unavailable")
    page = _html_page("fixture", paired=True)
    polling = page.split("let _pollBackoffMs = 4000;", 1)[1].split("</script>", 1)[0]
    harness = '''
const assert = require('node:assert/strict');
const PAIRED = true;
const _authHdr = () => ({});
const classes = new Map();
const connection = [];
function setMobileConnection(connected) { connection.push(connected); }
const document = {
  querySelector: () => null,
  getElementById: id => ({classList: {
    toggle: (_name, hidden) => classes.set(id, hidden),
    add: () => classes.set(id, true),
  }}),
};
let _mobileAccessRequested = 0, accessUpdates = 0;
function applyMobileScreenAccess(_ev, request) { assert.equal(request, _mobileAccessRequested); accessUpdates++; }
let _lastEvTs = 0, reconnects = 0, scheduled = 0, result = 200;
const window = {NoahAndroid: {reconnectPairedTransport: () => reconnects++}};
function setTimeout(_fn, _delay) { scheduled++; }
async function fetch(path) {
  assert.match(path, /^\\/api\\/events/);
  if (result === 0) throw new Error('offline');
  return {ok: result === 200, status: result, json: async () => ({events: []})};
}
let _pollBackoffMs = 4000;
''' + polling + '''
(async () => {
  result = 0;
  await pollEventsLoop();
  assert.equal(reconnects, 0);
  result = 200;
  await pollEventsLoop();
  result = 503;
  await pollEventsLoop();
  assert.equal(reconnects, 0);
  await pollEventsLoop();
  assert.equal(reconnects, 1);
  result = 401;
  await pollEventsLoop();
  assert.equal(classes.get('pairedSessionUnavailable'), false);
  await pollEventsLoop();
  assert.equal(reconnects, 1);
  assert.equal(scheduled, 7);
  assert.equal(connection.filter(Boolean).length, 1);
  assert.equal(connection.at(-1), false);
  assert.equal(accessUpdates, 3);
  assert.equal(classes.get('pairedSessionUnavailable'), false);
})().catch(e => { console.error(e); process.exitCode = 1; });
'''
    subprocess.run([node, "-e", harness], check=True, capture_output=True, text=True)


def test_mobile_chunk_upload_is_scoped_and_never_overwrites(monkeypatch, tmp_path):
    from noah.remote import sync

    monkeypatch.setattr("noah.remote_share.app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(sync, "_MOBILE_SHARE_CHUNKS", {})

    def chunk(scope, seq, data):
        return sync.save_share_chunk(mobile_scope=scope, upload_id="shared-id", name="note.txt",
                                     total=2, seq=seq, data_b64=data)

    assert chunk("first", 0, "YWJj")["partial"]
    assert not chunk("first", 0, "eHl6")["ok"]
    assert chunk("second", 1, "eHl6")["partial"]
    assert chunk("first", 1, "ZGVm")["ok"]
    assert not chunk("second", 0, "eHl6")["ok"]
    assert (tmp_path / "share" / "note.txt").read_bytes() == b"abcdef"


def test_screen_grant_expires_and_pending_permission_can_be_revoked():
    now = [0]
    pairing = MobilePairing(clock=lambda: now[0])
    code, _ = pairing.issue(screen=True)
    token = pairing.exchange(code)
    assert pairing.screen_allowed(token, capture=True)
    assert not pairing.screen_allowed(token, capture=True)
    now[0] += 600
    assert not pairing.screen_allowed(token)
    assert pairing.accepts(token)
    pending, _ = pairing.issue(screen=True)
    pairing.revoke_screen()
    assert not pairing.screen_allowed(pairing.exchange(pending))


def test_mobile_screen_encodes_bounded_jpeg_without_file(monkeypatch):
    import sys
    from io import BytesIO
    from types import SimpleNamespace, ModuleType
    import pytest
    Image = pytest.importorskip("PIL.Image")
    from noah.remote.sync import capture_mobile_screen

    class Grabber:
        monitors = ["all", "first", "second"]

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            pass

        def grab(self, monitor):
            assert monitor == "first"
            return SimpleNamespace(size=(1600, 900), rgb=b"\0" * (1600 * 900 * 3))

    fake = ModuleType("mss")
    fake.mss = Grabber
    monkeypatch.setitem(sys.modules, "mss", fake)
    with Image.open(BytesIO(capture_mobile_screen())) as image:
        assert image.format == "JPEG" and image.size == (1280, 720)


def test_screen_only_and_control_qrs_have_different_permissions():
    pairing = MobilePairing()
    view_code, _ = pairing.issue(screen=True)
    view_token = pairing.exchange(view_code)
    assert pairing.screen_allowed(view_token) and not pairing.screen_allowed(view_token, control=True)
    control_code, _ = pairing.issue(control=True)
    control_token = pairing.exchange(control_code)
    assert pairing.screen_allowed(control_token, control=True)
    pairing.revoke_screen()
    assert not pairing.screen_allowed(control_token, control=True) and pairing.accepts(control_token)
