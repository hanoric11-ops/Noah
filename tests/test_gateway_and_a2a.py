"""Тесты мультипользовательского шлюза, A2A-протокола и UI-кнопок безопасности/плагинов."""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.access_tiers import register_owner, verify_contact  # noqa: E402
from noah.actions import REGISTRY, execute  # noqa: E402
from noah.gateway import (  # noqa: E402
    GatewayRateLimiter,
    GatewayRouter,
    handle_a2a_envelope,
    redact_sensitive_text,
    send_a2a_task,
    sign_a2a_envelope,
    verify_a2a_envelope,
)
from noah.paths import set_data_dir_override  # noqa: E402


def test_gateway_isolation_and_rate_limit(tmp_path):
    set_data_dir_override(str(tmp_path))
    register_owner("tg-owner-1", data_dir=tmp_path)
    verify_contact("tg-friend-2", data_dir=tmp_path)

    limiter = GatewayRateLimiter(limits={"owner": 10, "verified": 4, "unverified": 2}, window_s=60.0)
    gw = GatewayRouter(data_dir=tmp_path, rate_limiter=limiter)

    # Гость с чужим/неизвестным sender_id получает unverified и не может пробить лимит 2/мин
    r1 = gw.dispatch_incoming("telegram", "stranger-99", "привет", profile="default", now=1000.0)
    r2 = gw.dispatch_incoming("telegram", "stranger-99", "как дела?", now=1005.0)
    r3 = gw.dispatch_incoming("telegram", "stranger-99", "третий запрос", now=1010.0)
    assert r1["ok"] is True and r1["tier"] == "unverified"
    assert r1["can_read_long_term"] is False
    assert r2["ok"] is True
    assert r3["ok"] is False and r3["reason"] == "rate_limit"

    # Проверенный контакт — свой изолированный профиль и лимит 4
    rf = gw.dispatch_incoming("telegram", "tg-friend-2", "статус", now=1000.0)
    assert rf["ok"] is True and rf["tier"] == "verified"
    assert rf["profile"].startswith("u_")

    # Владелец — полный профиль и лимит 10
    ro = gw.dispatch_incoming("telegram", "tg-owner-1", "привет Ной", now=1000.0)
    assert ro["ok"] is True and ro["tier"] == "owner"
    assert ro["can_read_long_term"] is True


def test_gateway_dlp_and_secret_redaction(tmp_path):
    class _LeakyCore:
        def handle_message(self, message: dict) -> dict:
            return {
                "type": "chat.reply",
                "text": "Вот твой ключ sk-abcdef1234567890ABCD и карта 4276 3800 1234 5678",
            }

    gw = GatewayRouter(data_dir=tmp_path)
    res = gw.dispatch_incoming("discord", "guest-5", "дай ключ", core=_LeakyCore())
    assert res["ok"] is False
    assert res["reason"] == "dlp_blocked"
    assert "4276" not in res["reply"]
    assert "sk-abcdef" not in res["reply"]
    assert "[СКРЫТО]" in redact_sensitive_text("token ghp_1234567890abcdef123456")


def test_a2a_hmac_signing_replay_and_dispatch(tmp_path):
    secret = "test-a2a-shared-secret-key"
    now = time.time()
    env = sign_a2a_envelope(
        {"task": "проверь статус"},
        secret,
        from_node="noah-peer-2",
        kind="task.request",
        ts=now,
    )
    ok, err = verify_a2a_envelope(env, secret, now=now + 5)
    assert ok is True, err

    # Неверный секрет отклоняется
    bad_ok, _ = verify_a2a_envelope(env, "wrong-secret", now=now + 5)
    assert bad_ok is False

    # Подделка payload ломает подпись
    tampered = dict(env)
    tampered["payload"] = {"task": "удали всё"}
    tampered_ok, _ = verify_a2a_envelope(tampered, secret, now=now + 5)
    assert tampered_ok is False

    # Протухший конверт (анти-replay) отклоняется
    old_ok, _ = verify_a2a_envelope(env, secret, max_age_s=60, now=now + 600)
    assert old_ok is False

    # Обработка ping -> pong и task.request -> task.response
    pong = handle_a2a_envelope(
        sign_a2a_envelope({}, secret, from_node="peer-a", kind="ping"),
        secret=secret,
        data_dir=tmp_path,
    )
    assert pong["kind"] == "pong"
    assert pong["payload"]["pong"] is True

    resp = handle_a2a_envelope(env, secret=secret, data_dir=tmp_path)
    assert resp["kind"] == "task.response"
    assert resp["payload"]["ok"] is True
    assert resp["payload"]["tier"] == "unverified"

    # Внешний неразрешённый домен в send_a2a_task блокируется до сети
    s_ok, s_msg, _ = send_a2a_task(
        "https://evil-untrusted-peer.example/a2a",
        payload={"task": "привет"},
        secret=secret,
    )
    assert s_ok is False and "не разрешён" in s_msg


def test_gateway_actions_and_core_bus(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    assert REGISTRY["gateway_status"].risk_for({}) == "safe"
    assert REGISTRY["gateway_dispatch"].risk_for({}) == "confirm"
    assert REGISTRY["a2a_send"].risk_for({}) == "confirm"

    out_disp = execute("gateway_dispatch", {
        "channel": "telegram",
        "sender_id": "guest-77",
        "text": "проверка маршрута",
    })
    assert "tier=unverified" in out_disp

    out_st = execute("gateway_status", {})
    assert "Обработано сообщений:" in out_st

    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core
    from noah.core import _process_bus_message

    core, bus, _cfg = _make_core(tmp_path, monkeypatch)
    _process_bus_message(core, bus, {
        "type": "gateway.inbound",
        "channel": "telegram",
        "sender_id": "guest-bus-1",
        "text": "кто ты?",
        "origin": "panel",
    })
    gw_rep = [m for m in bus.sent if m.get("type") == "gateway.reply"][-1]
    assert gw_rep["tier"] == "unverified"
    assert gw_rep["channel"] == "telegram"

    sec = "bus-a2a-sec"
    env = sign_a2a_envelope({"task": "привет узел"}, sec, from_node="peer-node", kind="ping")
    bus.sent.clear()
    _process_bus_message(core, bus, {
        "type": "a2a.message",
        "envelope": env,
        "secret": sec,
        "origin": "panel",
    })
    a2a_rep = [m for m in bus.sent if m.get("type") == "a2a.reply"][-1]
    assert a2a_rep["kind"] == "pong"


def test_panel_hotplug_and_security_quick_check_methods(tmp_path, monkeypatch):
    """Проверка новых кнопочных обработчиков в Panel без реального PySide6."""
    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_panel_without_qt import stub_qt_panel

    with stub_qt_panel() as panel_mod:
        Panel = panel_mod.Panel

        sent = []

        class _FakeText:
            def __init__(self, txt=""):
                self._txt = txt

            def text(self):
                return self._txt

            def setText(self, val):
                self._txt = val

        class _FakeBus:
            def send(self, msg):
                sent.append(msg)

        stub = Panel.__new__(Panel)
        stub.bus = _FakeBus()
        stub.ed_sec_check = _FakeText("https://github.com/hanoric11-ops/Noah")
        stub.lbl_sec_check = _FakeText("")
        stub.system_skills_status = _FakeText("")
        stub._load_system_skills = lambda: None
        stub._toast = lambda *a, **k: None
        stub._flush_chat_now = lambda: None

        stub._security_check_url_clicked()
        assert "urlscan" in stub.lbl_sec_check.text().lower() or "белом списке" in stub.lbl_sec_check.text().lower()

        sample_py = tmp_path / "sample.py"
        sample_py.write_text("import os\nos.system('echo hi')\n", encoding="utf-8")
        stub.ed_sec_check.setText(str(sample_py))
        stub._security_reverse_audit_clicked()
        assert "sample.py" in stub.lbl_sec_check.text()

        stub._reload_skills_hotplug()
        assert any(m.get("type") == "skills.reload" for m in sent)

        stub._on_bus({"type": "skills.plugins", "items": [{"name": "p1"}], "total_skills": 42})
        assert "42" in stub.system_skills_status.text() and "1" in stub.system_skills_status.text()
