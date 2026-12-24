import json
import shlex
from urllib.parse import parse_qs, urlsplit
import urllib.request

from noah.remote import RemoteServer, _RemoteState
from scripts import check_android_qr_pairing as smoke


def test_script_confirms_one_time_qr_and_requires_scoped_webview(monkeypatch, tmp_path):
    monkeypatch.setattr(_RemoteState, "start", lambda self: None)
    monkeypatch.setattr(_RemoteState, "stop", lambda self: None)
    monkeypatch.setattr("noah.remote.lan_ip_candidates", lambda: ["10.0.2.2"])
    server = RemoteServer(port=0, token="owner-fixture", relay_cfg={"enabled": False})
    server.start()
    base = f"http://127.0.0.1:{server.port}"
    log = tmp_path / "server.log"
    log.write_text("")
    artifact = tmp_path / "ui.xml"
    xml = ('<hierarchy><node text="Подключить этот ПК?"/>'
           '<node text="ПОДКЛЮЧИТЬ" clickable="true" enabled="true" bounds="[10,20][30,60]"/></hierarchy>')
    state = {}

    def fake_adb(command, **_options):
        assert command[:2] == ["fixture-adb", "shell"]
        args = shlex.split(command[2])
        if args[:2] == ["am", "start"]:
            state["code"] = parse_qs(urlsplit(args[args.index("-d") + 1]).query)["pair"][0]
        if args[0] == "cat":
            if args[1].endswith("revoked.xml"):
                assert not server.state.mobile_pairing.accepts(state["token"])
                return '<hierarchy><node text="QR-сессия больше недоступна"/></hierarchy>'
            if args[1].endswith("_connected.xml"):
                assert server.state.mobile_pairing.accepts(state["token"])
                return '<hierarchy><node text="Подключено по QR"/></hierarchy>'
            return xml
        if args[:2] == ["input", "tap"]:
            assert args[2:] == ["20", "40"]
            request = urllib.request.Request(base + "/api/mobile-pairing/exchange",
                      data=json.dumps({"code": state["code"]}).encode())
            with urllib.request.urlopen(request, timeout=5) as received:
                token = state["token"] = json.load(received)["token"]
            for path in ("/api/status", "/"):
                request = urllib.request.Request(base + path, headers={"X-Noah-Token": token})
                with urllib.request.urlopen(request, timeout=5) as received:
                    assert received.status == 200 and b"owner-fixture" not in received.read()
            with log.open("a") as output:
                output.write("APK_QR_EXCHANGE_OK\nAPK_QR_STATUS_OK\nAPK_QR_PAGE_OK\n")
        return ""

    monkeypatch.setattr(smoke.subprocess, "check_output", fake_adb)
    try:
        smoke.check("fixture-adb", log, base, "owner-fixture", artifact)
        assert artifact.read_text(encoding="utf-8") == xml
        assert "QR-сессия больше недоступна" in (tmp_path / "ui-revoked.xml").read_text(encoding="utf-8")
        assert "Подключено по QR" in (tmp_path / "ui-connected.xml").read_text(encoding="utf-8")
        assert log.read_text().count("APK_QR_EXCHANGE_OK") == 2
        assert smoke.button_center(xml.replace("Подключить этот ПК?", "Другое окно"), "Подключить") is None
    finally:
        server.stop()
