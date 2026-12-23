"""Тесты Этапа 4 (пп. 4.1–4.4):
- минимальный VPS-релей (relay/noah_relay.py) и исходящий туннель (relay_client.py);
- резервный транспорт и приём/отправка файлов через Telegram Bot API;
- PairDrop вне LAN (чанки через релей, многочанковый ответ туннеля, отправка в TG);
- полная синхронизация ПК (сессии, профили, память, напоминания, контакты,
  проекты, привычки, монитор, бэкапы, удалённый confirm, тяжёлые фичи + артефакты);
- упаковка, очистка конфига, контракты UI/ядра и структура NoahMobile (android/).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from noah.access_tiers import register_owner  # noqa: E402
from noah.actions import REGISTRY  # noqa: E402
from noah import config as _noah_cfg  # noqa: E402
from noah.gateway import GatewayRouter  # noqa: E402
from noah.memory import Memory  # noqa: E402
from noah.paths import set_data_dir_override  # noqa: E402
from noah.remote import RemoteServer, configure_relay, get_relay_status  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_stage4_cfg(tmp_path, monkeypatch):
    """Изолировать config.json и data_dir в каждом тесте, чтобы не менять рабочий репозиторий."""
    cfg_copy = tmp_path / "config.json"
    orig_cfg = ROOT / "config.json"
    if orig_cfg.exists():
        cfg_copy.write_text(orig_cfg.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(_noah_cfg, "CONFIG_PATH", cfg_copy)
    yield
    try:
        configure_relay(enabled=False)
    except Exception:
        pass
    set_data_dir_override("")
from noah.remote.relay_client import (  # noqa: E402
    build_auth_frame,
    extract_relay_host,
    relay_http_base_url,
    relay_ws_url,
)
from noah.remote.telegram_bridge import (  # noqa: E402
    handle_owner_command,
    send_telegram_file,
)
from relay.noah_relay import NoahRelayServer, verify_relay_auth_frame  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_req(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None, opener=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with (opener or urllib.request.urlopen)(req, timeout=15) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


class _RelayLoopRunner:
    def __init__(self, srv: NoahRelayServer):
        self.srv = srv
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self.srv.start())
        self.ready.set()
        self.loop.run_forever()

    def start(self) -> int:
        self.thread.start()
        assert self.ready.wait(timeout=5.0)
        return self.srv.actual_port

    def stop(self) -> None:
        if self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.srv.stop(), self.loop).result(timeout=5.0)
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=3.0)


# ------------------------------------------------------------------ 4.1 VPS-релей
def test_relay_url_helpers_and_hmac_replay_protection():
    assert relay_ws_url("relay.local:8780") == "wss://relay.local:8780/ws/pc"
    assert relay_ws_url("https://relay.local") == "wss://relay.local/ws/pc"
    assert relay_ws_url("http://127.0.0.1:8780/ws/pc") == "ws://127.0.0.1:8780/ws/pc"
    assert relay_http_base_url("wss://relay.local/ws/pc") == "https://relay.local"
    assert extract_relay_host("wss://my-vps.net:8443/ws/pc") == "my-vps.net"

    secret = "super-secret-relay-key-123"
    seen: dict[str, float] = {}
    frame = build_auth_frame(secret, node_id="home-pc", challenge="chal-99", ts=1000.0, nonce="n1")

    ok, node, err = verify_relay_auth_frame(
        frame, secret=secret, challenge="chal-99", seen_nonces=seen, now=1005.0,
    )
    assert ok is True and node == "home-pc", err

    # Повтор того же nonce (replay) отклоняется
    ok_rep, _, err_rep = verify_relay_auth_frame(
        frame, secret=secret, challenge="chal-99", seen_nonces=seen, now=1006.0,
    )
    assert ok_rep is False and "replay" in err_rep.lower()

    # Неверный секрет отклоняется
    bad_frame = build_auth_frame("wrong", node_id="home-pc", challenge="chal-99", ts=1000.0, nonce="n2")
    ok_bad, _, _ = verify_relay_auth_frame(
        bad_frame, secret=secret, challenge="chal-99", seen_nonces=seen, now=1005.0,
    )
    assert ok_bad is False


def test_vps_relay_routes_stable_per_key_openai_endpoints(tmp_path, monkeypatch):
    """Публичный stable URL-путь ключа проксируется только для совпадающего Noah API key."""
    from noah import api_keys

    set_data_dir_override(str(tmp_path))
    relay_secret = "per-key-relay-secret"
    noah_token = "local-device-token"
    key = api_keys.create_key(
        "external bot", scopes=["models:read", "chat:complete"], models=["noah-local"]
    )
    relay = NoahRelayServer(
        host="127.0.0.1", port=0, secret=relay_secret, client_key="relay-private-key"
    )
    runner = _RelayLoopRunner(relay)
    relay_port = runner.start()
    srv = RemoteServer(port=_free_port(), token=noah_token, relay_cfg={"enabled": False})
    from types import SimpleNamespace
    from noah.remote import _Handler

    def echo(messages, tools=None, on_delta=None, temperature=None):
        text = "echo:" + "\n".join(message["content"] for message in messages)
        if on_delta:
            on_delta(text)
        return text, []

    monkeypatch.setattr(_Handler, "_openai_local_alias", lambda self: SimpleNamespace(chat=echo))
    def reject_dialogue(*args):
        raise AssertionError("External API must not enter the dialogue bus")

    srv.state.ask_chat = reject_dialogue
    srv.start()
    try:
        status = configure_relay(
            enabled=True,
            url=f"ws://127.0.0.1:{relay_port}/ws/pc",
            secret=relay_secret,
            node_id="pc-per-key",
            local_port=srv.port,
            local_token=noah_token,
        )
        deadline = time.time() + 6.0
        while time.time() < deadline and not get_relay_status().get("connected"):
            time.sleep(0.05)
        assert get_relay_status().get("connected") is True, status

        base = f"http://127.0.0.1:{relay_port}/n/pc-per-key/k/{key['id']}/v1"
        auth = {"Authorization": f"Bearer {key['key']}"}
        code_models, _, raw_models = _http_req(f"{base}/models", headers=auth)
        assert code_models == 200
        assert any(m["id"] == "noah-local" for m in json.loads(raw_models)["data"])

        code_chat, _, raw_chat = _http_req(
            f"{base}/chat/completions", method="POST",
            body={"model": "noah-local", "messages": [{"role": "user", "content": "hello"}]},
            headers=auth,
        )
        assert code_chat == 200
        assert json.loads(raw_chat)["choices"][0]["message"]["content"] == "echo:hello"

        wrong_base = f"http://127.0.0.1:{relay_port}/n/pc-per-key/k/{'0' * 32}/v1"
        code_wrong, _, _ = _http_req(f"{wrong_base}/models", headers=auth)
        assert code_wrong == 401
    finally:
        srv.stop()
        runner.stop()
        set_data_dir_override("")


def test_vps_relay_end_to_end_proxy_auth_and_chunked_pairdrop(tmp_path):
    set_data_dir_override(str(tmp_path))
    relay_secret = "e2e-relay-secret-xyz"
    client_key = "rk-mobile-42"
    noah_token = "noah-local-tok-999"

    relay = NoahRelayServer(
        host="127.0.0.1",
        port=0,
        secret=relay_secret,
        client_key=client_key,
    )
    runner = _RelayLoopRunner(relay)
    relay_port = runner.start()
    srv = RemoteServer(port=_free_port(), token=noah_token, relay_cfg={"enabled": False})
    srv.start()

    try:
        # 1. До подключения ПК релей доступен на /health, но проксирует с 503
        st_h, _, raw_h = _http_req(f"http://127.0.0.1:{relay_port}/health")
        assert st_h == 200
        assert json.loads(raw_h)["nodes_online"] == 0

        st_off, _, _ = _http_req(
            f"http://127.0.0.1:{relay_port}/api/status",
            headers={"X-Relay-Key": client_key, "X-Noah-Token": noah_token},
        )
        assert st_off == 503

        # 2. Запускаем исходящий туннель ПК -> Релей
        st_rel = configure_relay(
            enabled=True,
            url=f"ws://127.0.0.1:{relay_port}/ws/pc",
            secret=relay_secret,
            node_id="pc1",
            trusted_devices=["pixel-8"],
            client_key=client_key,
            local_port=srv.port,
            local_token=noah_token,
        )
        deadline = time.time() + 6.0
        while time.time() < deadline:
            cur = get_relay_status()
            if cur.get("connected"):
                st_rel = cur
                break
            time.sleep(0.08)
        assert st_rel.get("connected") is True, st_rel

        # 3. Защита уровней: без X-Relay-Key -> 401, без токена -> 401, чужое устройство -> 403
        c1, _, _ = _http_req(f"http://127.0.0.1:{relay_port}/n/pc1/api/status")
        assert c1 == 401
        c2, _, _ = _http_req(
            f"http://127.0.0.1:{relay_port}/n/pc1/api/status",
            headers={"X-Relay-Key": client_key},
        )
        assert c2 == 401
        c3, _, _ = _http_req(
            f"http://127.0.0.1:{relay_port}/n/pc1/api/status",
            headers={"X-Relay-Key": client_key, "X-Noah-Token": noah_token, "X-Noah-Device-Id": "evil-phone"},
        )
        assert c3 == 403

        # 4. Валидный запрос от доверенного устройства -> 200
        hdrs_ok = {
            "X-Relay-Key": client_key,
            "X-Noah-Token": noah_token,
            "X-Noah-Device-Id": "pixel-8",
        }
        c_ok, _, raw_ok = _http_req(
            f"http://127.0.0.1:{relay_port}/n/pc1/api/status", headers=hdrs_ok,
        )
        assert c_ok == 200
        assert json.loads(raw_ok)["ok"] is True

        # 5. PairDrop вне LAN: загрузка файла чанками > 500 КБ через релей и многочанковое скачивание обратно
        big_payload = (b"NOAH-STAGE4-PAIRDROP-E2E-" * 24000)  # ~600 KB (> 384 KB chunk threshold)
        b64_full = base64.b64encode(big_payload).decode("ascii")
        chunk_sz = len(b64_full) // 3 + 1
        parts = [b64_full[i:i + chunk_sz] for i in range(0, len(b64_full), chunk_sz)]
        for idx, p in enumerate(parts):
            cc, _, rc = _http_req(
                f"http://127.0.0.1:{relay_port}/n/pc1/api/share/chunk",
                method="POST",
                body={
                    "upload_id": "rel_u1",
                    "name": "big_remote_doc.bin",
                    "seq": idx,
                    "total": len(parts),
                    "data_b64": p,
                },
                headers=hdrs_ok,
            )
            assert cc == 200, rc
        assert json.loads(rc)["partial"] is False

        cd, _, dl_bytes = _http_req(
            f"http://127.0.0.1:{relay_port}/n/pc1/api/share/big_remote_doc.bin",
            headers=hdrs_ok,
        )
        assert cd == 200
        assert dl_bytes == big_payload
    finally:
        srv.stop()
        runner.stop()


# ------------------------------------------------------------------ 4.2 Telegram Bot API мост
def test_telegram_bridge_owner_commands_attachments_and_security(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    register_owner("owner-100", data_dir=tmp_path)

    # 1. Гость не может выполнять команды управления ПК
    guest_res = handle_owner_command("/sys", tier="unverified")
    assert guest_res is not None and "владельцу" in guest_res["reply"].lower()

    # 2. Владелец получает /status, /files, /confirm, /approve
    st_res = handle_owner_command("/status", tier="owner")
    assert st_res is not None and "ПК Ноя" in st_res["reply"]

    class _FakeCore:
        def __init__(self):
            self.resolved = []

        def list_pending_confirms(self):
            return [{"id": "conf_ab12", "action": "cleanup", "args": "{}"}]

        def _resolve_confirm_response(self, msg):
            self.resolved.append(msg)
            return msg.get("id") == "conf_ab12"

    fc = _FakeCore()
    c_list = handle_owner_command("/confirm", tier="owner", core=fc)
    assert "conf_ab12" in c_list["reply"]
    c_app = handle_owner_command("/approve conf_ab12", tier="owner", core=fc)
    assert "Подтверждено" in c_app["reply"] and fc.resolved[0]["approved"] is True

    # 3. Защита send_telegram_file от утечки секретов и БД
    tok_file = tmp_path / "noah.token"
    tok_file.write_text("secret-token-value", encoding="utf-8")
    ok_sec, msg_sec = send_telegram_file(tok_file, chat_id="123")
    assert ok_sec is False and "запрещена" in msg_sec.lower()

    # 4. Приём вложения + слэш-команды через GatewayRouter.poll_telegram_once
    from noah.actions import telegram as tg_mod

    monkeypatch.setattr(tg_mod, "_cfg", lambda: {"token": "123:TEST", "chat_id": "owner-100", "base": "https://api.telegram.org", "timeout": 5})

    sent_msgs = []

    def _fake_api(cfg, method, path, params=None, json=None):
        if path.endswith("/getUpdates"):
            return True, {
                "ok": True,
                "result": [
                    {
                        "update_id": 10,
                        "message": {
                            "message_id": 50,
                            "from": {"id": "owner-100", "first_name": "Alex", "is_bot": False},
                            "chat": {"id": "owner-100"},
                            "document": {"file_id": "fid_doc_1", "file_name": "report.txt"},
                        },
                    },
                    {
                        "update_id": 11,
                        "message": {
                            "message_id": 51,
                            "from": {"id": "owner-100", "first_name": "Alex", "is_bot": False},
                            "chat": {"id": "owner-100"},
                            "text": "/files",
                        },
                    },
                ],
            }
        if path.endswith("/getFile"):
            return True, {"ok": True, "result": {"file_path": "docs/report.txt", "file_size": 12}}
        if path.endswith("/sendMessage"):
            sent_msgs.append(json or {})
            return True, {"ok": True}
        return True, {"ok": True}

    monkeypatch.setattr(tg_mod, "_api", _fake_api)

    import requests as req_mod

    class _Resp:
        ok = True
        status_code = 200
        content = b"hello from tg"

    monkeypatch.setattr(req_mod, "get", lambda url, timeout=20: _Resp())

    gw = GatewayRouter(data_dir=tmp_path)
    out = gw.poll_telegram_once(reply_back=True)
    assert out["ok"] is True and out["processed"] == 2
    assert (tmp_path / "share" / "report.txt").read_bytes() == b"hello from tg"
    assert any("report.txt" in m.get("text", "") for m in sent_msgs)
    assert REGISTRY["telegram"].risk_for({"action": "send_file"}) == "confirm"


# ------------------------------------------------------------------ 4.3-4.4 Синхронизация и тяжёлые фичи
def test_remote_full_sync_and_heavy_features_with_artifacts(tmp_path):
    set_data_dir_override(str(tmp_path))
    mem = Memory(tmp_path / "memory.db", profile="default")
    mem.add("user", "Привет, Ной")
    mem.add("assistant", "Привет! На связи.", brain="main")
    sid = mem.session
    mem.close()

    srv = RemoteServer(port=_free_port(), token="sync-tok-44")
    srv.start()
    hdrs = {"X-Noah-Token": "sync-tok-44"}
    try:
        # 1. Напоминание + память + контакт + проект + профиль
        c_rem, _, r_rem = _http_req(
            f"http://127.0.0.1:{srv.port}/api/reminders",
            method="POST",
            body={"action": "add", "text": "через 30 мин проверить релей"},
            headers=hdrs,
        )
        assert c_rem == 200 and len(json.loads(r_rem)["items"]) == 1

        c_mem, _, r_mem = _http_req(
            f"http://127.0.0.1:{srv.port}/api/memory",
            method="POST",
            body={"action": "remember", "text": "Люблю писать на Python и Rust"},
            headers=hdrs,
        )
        assert c_mem == 200 and json.loads(r_mem)["ok"] is True

        c_con, _, _ = _http_req(
            f"http://127.0.0.1:{srv.port}/api/contacts",
            method="POST",
            body={"action": "add", "name": "Иван", "phone": "+79001234567"},
            headers=hdrs,
        )
        assert c_con == 200

        c_prj, _, _ = _http_req(
            f"http://127.0.0.1:{srv.port}/api/projects",
            method="POST",
            body={"action": "add", "name": "Noah", "path": str(ROOT)},
            headers=hdrs,
        )
        assert c_prj == 200

        # 2. Единый снимок синхронизации /api/sync
        c_sync, _, raw_sync = _http_req(f"http://127.0.0.1:{srv.port}/api/sync", headers=hdrs)
        assert c_sync == 200
        sync = json.loads(raw_sync)
        assert sync["ok"] is True
        assert any(s["session"] == sid for s in sync["sessions"])
        assert len(sync["history"]) == 2
        assert len(sync["reminders"]) == 1
        assert sync["contacts"][0]["name"] == "Иван"
        assert sync["projects"][0]["name"] == "Noah"

        # 3. Симуляция confirm-запроса и удалённого подтверждения с телефона
        sent_bus = []

        class _FakeBus:
            def __init__(self):
                self.connected = False

            def send(self, msg):
                sent_bus.append(msg)
                return True

            def stop(self):
                pass

        srv.state.bus = _FakeBus()
        srv.state._on_bus({
            "type": "action.confirm_request",
            "id": "conf_mob_7",
            "action": "cleanup",
            "title": "Разрешить cleanup?",
            "details": ["Тест"],
        })
        c_cf, _, raw_cf = _http_req(f"http://127.0.0.1:{srv.port}/api/confirms", headers=hdrs)
        assert c_cf == 200 and json.loads(raw_cf)["items"][0]["id"] == "conf_mob_7"

        srv.state.bus.connected = True
        c_res, _, raw_res = _http_req(
            f"http://127.0.0.1:{srv.port}/api/confirm",
            method="POST",
            body={"id": "conf_mob_7", "approved": True},
            headers=hdrs,
        )
        assert c_res == 200 and json.loads(raw_res)["approved"] is True
        assert any(m.get("type") == "action.confirm_response" and m.get("approved") is True for m in sent_bus)

        # 4. Тяжёлая фича (ArchMap -> SVG артефакт, скачиваемый с телефона)
        c_hv, _, raw_hv = _http_req(
            f"http://127.0.0.1:{srv.port}/api/heavy",
            method="POST",
            body={
                "kind": "archmap",
                "params": {"fmt": "svg", "repo_path": str(ROOT / "noah" / "remote")},
                "confirmed": True,
                "sync_wait_s": 10.0,
            },
            headers=hdrs,
        )
        assert c_hv == 200
        job = json.loads(raw_hv)
        assert job["status"] == "done", job
        assert job["artifacts"], f"Ожидался SVG-артефакт: {job}"
        art_url = job["artifacts"][0]["url"]
        c_art, _, raw_art = _http_req(f"http://127.0.0.1:{srv.port}{art_url}", headers=hdrs)
        assert c_art == 200 and b"<svg" in raw_art

        # 5. Бэкап с телефона
        c_bk, _, raw_bk = _http_req(
            f"http://127.0.0.1:{srv.port}/api/backups",
            method="POST",
            body={"tag": "stage4"},
            headers=hdrs,
        )
        assert c_bk == 200 and json.loads(raw_bk)["ok"] is True
    finally:
        srv.stop()


# ------------------------------------------------------------------ Упаковка, UI, Android
def test_stage4_packaging_sanitization_and_android_integrity():
    from scripts.prepare_release import sanitize_commercial_config
    from scripts.build_exe import prepare_build_inputs

    dirty = {
        "remote": {
            "enabled": True,
            "port": 8800,
            "relay": {
                "enabled": True,
                "url": "wss://my-private-relay.net/ws/pc",
                "secret": "top-secret-hmac",
                "client_key": "top-secret-rk",
                "node_id": "home",
                "trusted_devices": ["pixel-8"],
            },
        }
    }
    clean = sanitize_commercial_config(dirty)
    rel = clean["remote"]["relay"]
    assert rel["enabled"] is False
    assert rel["url"] == ""
    assert rel["secret"] == ""
    assert rel["client_key"] == ""
    assert rel["trusted_devices"] == []

    cmd, _, _ = prepare_build_inputs()
    joined = " ".join(cmd)
    for mod in ("noah.remote.relay_client", "noah.remote.telegram_bridge", "noah.remote.sync"):
        assert mod in joined

    # Проверка Android-приложения (XML + R.string + наличие NoahTransport + NoahAndroid мост)
    strings_xml = ROOT / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
    manifest_xml = ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    ET.parse(strings_xml)
    ET.parse(manifest_xml)
    defined = {el.attrib["name"] for el in ET.parse(strings_xml).getroot().findall("string")}
    ma_src = (ROOT / "android" / "app" / "src" / "main" / "java" / "ru" / "noah" / "mobile" / "MainActivity.java").read_text(encoding="utf-8")
    nt_src = (ROOT / "android" / "app" / "src" / "main" / "java" / "ru" / "noah" / "mobile" / "NoahTransport.java").read_text(encoding="utf-8")
    assert "NoahAndroid" in ma_src
    assert "saveBase64File" in ma_src
    assert "onReceivedHttpError" in ma_src
    assert "cleanupTransportViews" in ma_src
    assert "onShowFileChooser" in ma_src
    assert "TextToSpeech" in ma_src
    assert "sendTelegramDocument" in nt_src
    assert "probeStatusDetailed" in nt_src
    assert "parseConnectConfig" in nt_src
    for key in ("hint_relay", "hint_tg_token", "hint_tg_chat", "connecting", "hint_node", "hint_device_id", "paste_config"):
        assert key in defined
    assert (ROOT / "android" / "app" / "src" / "main" / "res" / "drawable" / "ic_noah.xml").is_file()
    assert (ROOT / "android" / "app" / "src" / "test" / "java" / "ru" / "noah" / "mobile" / "NoahTransportTest.java").is_file()

    # Удаляем build/, если prepare_build_inputs оставил временные артефакты (в .gitignore, но чистим)
    assert os.path.isfile(ROOT / "relay" / "Dockerfile")
    assert os.path.isfile(ROOT / "relay" / "docker-compose.yml")
    assert os.path.isfile(ROOT / "relay" / "noah-relay.service")


def test_stage4_ws_push_core_bus_and_sync_mutations(tmp_path, monkeypatch):
    """Push-события через /ws/mobile, сессии/профили/привычки/TG-отправка и шина ядра."""
    from websockets.sync.client import connect as ws_connect
    from noah.remote import push_mobile_event

    set_data_dir_override(str(tmp_path))
    relay_secret = "push-relay-secret"
    client_key = "rk-push"
    noah_token = "tok-push-1"

    relay = NoahRelayServer(host="127.0.0.1", port=0, secret=relay_secret, client_key=client_key)
    runner = _RelayLoopRunner(relay)
    rport = runner.start()
    srv = RemoteServer(port=_free_port(), token=noah_token, relay_cfg={"enabled": False})
    srv.start()

    try:
        configure_relay(
            enabled=True,
            url=f"ws://127.0.0.1:{rport}/ws/pc",
            secret=relay_secret,
            node_id="pc-push",
            client_key=client_key,
            local_port=srv.port,
            local_token=noah_token,
        )
        deadline = time.time() + 5.0
        while time.time() < deadline and not get_relay_status().get("connected"):
            time.sleep(0.05)
        assert get_relay_status().get("connected") is True

        # 1. Подключаемся как мобильный клиент к /ws/mobile и ловим push с ПК
        with ws_connect(
            f"ws://127.0.0.1:{rport}/ws/mobile?node=pc-push&relay_key={client_key}",
            open_timeout=5,
        ) as mws:
            hello = json.loads(mws.recv(timeout=3.0))
            assert hello["type"] == "relay.mobile_hello" and hello["pc_online"] is True
            assert push_mobile_event({"type": "action.confirm_request", "id": "conf_ws_1", "action": "cleanup"}) is True
            ev = json.loads(mws.recv(timeout=3.0))
            assert ev["type"] == "action.confirm_request" and ev["id"] == "conf_ws_1"

        # 2. Мутации сессий, профилей, привычек, монитора и событий через HTTP/релей
        hdrs = {"X-Relay-Key": client_key, "X-Noah-Token": noah_token}
        base = f"http://127.0.0.1:{rport}/n/pc-push"

        c_pr, _, r_pr = _http_req(f"{base}/api/profiles", method="POST", body={"name": "work"}, headers=hdrs)
        assert c_pr == 200 and json.loads(r_pr)["active"] == "work"

        c_hb, _, r_hb = _http_req(f"{base}/api/habits", method="POST", body={"action": "add", "value": "зарядка утром"}, headers=hdrs)
        assert c_hb == 200 and any("зарядка" in h["value"] for h in json.loads(r_hb)["items"])

        c_mon, _, r_mon = _http_req(f"{base}/api/monitor", headers=hdrs)
        assert c_mon == 200 and json.loads(r_mon)["ok"] is True

        c_ev, _, r_ev = _http_req(f"{base}/api/events?since=0", headers=hdrs)
        assert c_ev == 200 and any(e.get("id") == "conf_ws_1" for e in json.loads(r_ev)["events"])

        # 3. Тяжёлая задача Studio book через релей + скачивание .md файла
        c_bk, _, r_bk = _http_req(
            f"{base}/api/heavy",
            method="POST",
            body={
                "kind": "studio",
                "prompt": "Космос и роботы",
                "params": {"mode": "book", "title": "Звёздный Ной", "chapters": 1, "words_per_chapter": 120, "fmt": "md", "use_llm": False},
                "confirmed": True,
                "sync_wait_s": 10.0,
            },
            headers=hdrs,
        )
        assert c_bk == 200
        job = json.loads(r_bk)
        assert job["status"] == "done" and job["artifacts"]
        c_dl, _, raw_book = _http_req(f"{base}{job['artifacts'][0]['url']}", headers=hdrs)
        assert c_dl == 200 and "Звёздный Ной" in raw_book.decode("utf-8", errors="ignore")

        # 4. Шина ядра: action.confirm_list и relay.status
        tests_dir = str(Path(__file__).resolve().parent)
        if tests_dir not in sys.path:
            sys.path.insert(0, tests_dir)
        from test_ui_and_core_fixes import _make_core
        from noah.core import _process_bus_message

        core, bus, _ = _make_core(tmp_path, monkeypatch)
        _process_bus_message(core, bus, {"type": "action.confirm_list", "rid": "r_cl", "origin": "panel"})
        assert any(m.get("type") == "action.confirm_list" and m.get("rid") == "r_cl" for m in bus.sent)
        _process_bus_message(core, bus, {"type": "relay.status", "rid": "r_rs", "origin": "panel"})
        assert any(m.get("type") == "relay.status" and m.get("rid") == "r_rs" for m in bus.sent)
        core.stop()

        # 5. Авто-спаривание /api/pairing и проброс NODE_ID / saveBase64File в мобильный HTML
        from noah.remote import _html_page, build_mobile_connect_uri
        uri = build_mobile_connect_uri(
            lan_host="192.168.1.44",
            port=srv.port,
            token=noah_token,
            relay_url=f"https://127.0.0.1:{rport}",
            relay_key=client_key,
            node_id="pc-push",
            device_id="pixel-8",
        )
        assert uri.startswith("noah://connect?") and "node=pc-push" in uri and "relay_key=" in uri
        c_pr, _, r_pr = _http_req(f"{base}/api/pairing", headers=hdrs)
        assert c_pr == 200 and json.loads(r_pr)["uri"].startswith("noah://connect?")
        page_html = _html_page(noah_token)
        assert "X-Noah-Node" in page_html and "X-Noah-Device-Id" in page_html
        assert "saveBase64File" in page_html and "stopSpeak" in page_html
    finally:
        srv.stop()
        runner.stop()


def test_lan_qr_session_through_tls_relay(tmp_path, monkeypatch):
    import shutil
    import ssl
    import subprocess
    from noah.remote import _RemoteState
    from noah.remote import relay_client

    openssl = shutil.which("openssl")
    if not openssl or relay_client._ws_connect is None:
        pytest.skip("OpenSSL and websockets required")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    client_tls = ssl.create_default_context(cafile=str(cert))
    websocket_connect = relay_client._ws_connect
    monkeypatch.setattr(relay_client, "_ws_connect",
                        lambda url, **kw: websocket_connect(url, ssl=client_tls, **kw))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=client_tls))

    def http_req(url, **kw):
        return _http_req(url, opener=opener.open, **kw)
    monkeypatch.setattr(_RemoteState, "start", lambda self: None)
    monkeypatch.setattr(_RemoteState, "stop", lambda self: None)
    monkeypatch.setattr("noah.remote_share.app_data_dir", lambda: tmp_path)

    class TLSRelay(NoahRelayServer):
        async def start(self):
            self._server = await asyncio.start_server(self._handle_conn, self.host, self.port,
                                                       ssl=tls, limit=self.max_body_bytes + 65536)

    runner = _RelayLoopRunner(TLSRelay(host="127.0.0.1", port=0, secret="test-secret", client_key="test-key"))
    port = runner.start()
    server = RemoteServer(port=0, token="fixture-owner-token", relay_cfg={"enabled": False})
    # Fix only the grant clock so throttling assertions don't depend on CI load.
    server.state.mobile_pairing._clock = lambda: 100.0
    try:
        server.start()
        configure_relay(url=f"wss://127.0.0.1:{port}", secret="test-secret", node_id="qr-pc",
                        trusted_devices=["approved-phone"], require_trusted_device=True)
        deadline = time.monotonic() + 5
        while not get_relay_status().get("connected") and time.monotonic() < deadline:
            time.sleep(.05)
        assert get_relay_status().get("connected"), get_relay_status()
        local = f"http://127.0.0.1:{server.port}"
        public = f"https://127.0.0.1:{port}/n/qr-pc"
        code, _ = server.state.mobile_pairing.issue()
        status, _, payload = http_req(local + "/api/mobile-pairing/exchange", method="POST", body={"code": code})
        assert status == 200
        token = json.loads(payload)["token"]
        headers = {"X-Noah-Token": token, "X-Relay-Key": "test-key", "X-Noah-Device-Id": "approved-phone"}
        assert http_req(public + "/api/status", headers=headers)[0] == 200
        root = f"https://127.0.0.1:{port}/?node=qr-pc&device_id=approved-phone&relay_key=test-key&token={token}"
        status, _, page = http_req(root)
        assert status == 200 and b"tab-btn-share" in page and b"fixture-owner-token" not in page
        status, _, page = http_req(f"https://127.0.0.1:{port}/", headers={**headers, "X-Noah-Node": "qr-pc"})
        assert status == 200 and token.encode() in page and b"fixture-owner-token" not in page
        assert b'const _transport = {"relayKey": "test-key", "node": "qr-pc", "device": "approved-phone"};' in page
        assert http_req(public + "/api/status?token=" + token,
                         headers={k: v for k, v in headers.items() if k != "X-Noah-Token"})[0] == 401
        assert http_req(public + "/api/status", headers={**headers, "X-Relay-Key": ""})[0] == 401
        assert http_req(public + "/api/status", headers={**headers, "X-Noah-Device-Id": "unapproved"})[0] == 403
        assert http_req(public + "/api/pairing", headers=headers)[0] == 401
        assert http_req(public + "/api/share/upload", method="POST", headers=headers,
                         body={"name": "test.txt", "text": "relay file"})[0] == 200
        assert http_req(public + "/api/share/test.txt", headers=headers)[2] == b"relay file"
        binary = bytes(range(256)) * 2048
        encoded = base64.b64encode(binary).decode("ascii")
        chunks = [encoded[:480 * 1024], encoded[480 * 1024:]]
        for seq, data in enumerate(chunks):
            status, _, raw = http_req(public + "/api/share/chunk", method="POST", headers=headers,
                                       body={"name": "large.bin", "upload_id": "test-large",
                                             "seq": seq, "total": len(chunks), "data_b64": data})
            assert status == 200, raw
            assert json.loads(raw)["partial"] == (seq == 0)
        assert http_req(public + "/api/share/large.bin", headers=headers)[2] == binary
        owner = {**headers, "X-Noah-Token": "fixture-owner-token"}
        for op in ("issue", "revoke", "revoke-screen", "exchange"):
            assert http_req(public + "/api/mobile-pairing/" + op, headers=owner, method="POST", body={})[0] == 403
        assert http_req(public + "/api/mobile-screen", headers=headers)[0] == 403
        monkeypatch.setattr("noah.remote.capture_mobile_screen", lambda: b"test-jpeg")
        monkeypatch.setattr("noah.remote.lan_ip_candidates", lambda: ["192.168.17.2"])
        from urllib.parse import parse_qs, urlsplit
        status, _, raw = http_req(local + "/api/mobile-pairing/issue", headers=owner,
                                   method="POST", body={"screen": True})
        assert status == 200 and json.loads(raw)["screen"] is True
        screen_code = parse_qs(urlsplit(json.loads(raw)["uri"]).query)["pair"][0]
        status, _, raw = http_req(local + "/api/mobile-pairing/exchange", method="POST", body={"code": screen_code})
        assert status == 200
        screen_headers = {**headers, "X-Noah-Token": json.loads(raw)["token"]}
        assert http_req(public + "/api/mobile-screen?file=old.jpg", headers=screen_headers)[0] == 400
        assert http_req(public + "/api/mobile-screen", headers=screen_headers) == (200, "image/jpeg", b"test-jpeg")
        assert http_req(public + "/api/mobile-screen", headers=screen_headers)[0] == 429
        assert http_req(public + "/api/mobile-screen/offer", method="POST", headers=screen_headers,
                         body={"sdp": "test"})[0] == 409
        assert http_req(public + "/api/mobile-screen/ice", headers=screen_headers)[0] == 409
        monkeypatch.setenv("NOAH_SCREEN_TURN_IP", "8.8.8.8")
        monkeypatch.setenv("NOAH_SCREEN_TURN_SECRET", "fixture-turn-secret-not-for-mobile-123")
        assert http_req(public + "/api/mobile-screen/ice", headers=headers)[0] == 403
        status, _, raw = http_req(public + "/api/mobile-screen/ice", headers=screen_headers)
        assert status == 200
        ice = json.loads(raw)
        assert ice["iceTransportPolicy"] == "relay" and ice["iceServers"][0]["username"].split(":")[0].isdigit()
        assert b"fixture-turn-secret" not in raw
        status, _, raw = http_req(local + "/api/mobile-screen/ice", headers=screen_headers)
        assert status == 200 and json.loads(raw)["iceServers"] == []
        from noah.remote.screen_turn import ScreenTurn
        dispatched = []
        def mock_answer(sdp, peer, allowed, control_allowed, *, turn):
            assert isinstance(turn, ScreenTurn) and allowed() and control_allowed is None
            dispatched.append(turn.relay_sdp(sdp, control=False))
            return {"type": "answer", "sdp": "fixture-answer"}
        monkeypatch.setattr(server.state.screen_rtc, "answer", mock_answer)
        sdp = "m=video 9 UDP/TLS/RTP/SAVPF 96\r\na=candidate:1 1 udp 1 8.8.8.8 49160 typ relay\r\n"
        assert http_req(public + "/api/mobile-screen/offer", method="POST", headers=screen_headers,
                         body={"sdp": sdp, "control": True})[0] == 403
        status, _, raw = http_req(public + "/api/mobile-screen/offer", method="POST", headers=screen_headers,
                                   body={"sdp": sdp})
        assert status == 200 and json.loads(raw)["sdp"] == "fixture-answer" and len(dispatched) == 1
        assert http_req(local + "/api/mobile-pairing/revoke-screen", headers=owner, method="POST", body={})[0] == 200
        assert http_req(public + "/api/mobile-screen", headers=screen_headers)[0] == 403
        assert http_req(public + "/api/mobile-screen/ice", headers=screen_headers)[0] == 403
        assert http_req(public + "/api/status", headers=screen_headers)[0] == 200
        assert http_req(local + "/api/mobile-pairing/revoke", headers=owner, method="POST", body={})[0] == 200
        assert http_req(public + "/api/status", headers=headers)[0] == 401
    finally:
        server.stop()
        runner.stop()
