"""Тесты расширенного белого списка, понятных блокировок, самоадаптации и UI/Remote API."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah import config as cfgmod
from noah import supervisor as sup
from noah.actions import REGISTRY, execute as execute_action
from noah.gateway import _is_a2a_url_allowed
from noah.remote import RemoteServer, _html_page


@pytest.fixture(autouse=True)
def _isolated_cfg(tmp_path, monkeypatch):
    """Изолировать config.json и data/ для чистоты каждого теста."""
    from noah.paths import set_data_dir_override
    cfg_path = tmp_path / "config.json"
    base_cfg = json.loads(json.dumps(cfgmod.DEFAULTS))
    cfg_path.write_text(json.dumps(base_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_path)
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    set_data_dir_override(str(tmp_path / "data"))
    with sup._RECENT_BLOCKS_LOCK:
        sup._RECENT_BLOCKS.clear()
    yield tmp_path
    with sup._RECENT_BLOCKS_LOCK:
        sup._RECENT_BLOCKS.clear()
    set_data_dir_override("")


def _http_call(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


# ------------------------------------------------------------------ 1. Белые списки и блокировки
def test_expanded_allowed_hosts_cover_services_and_apis():
    allowed = {h.lower() for h, _ in sup.get_allowed_hosts()}
    for required in (
        "t.me", "boosty.to", "pay.cloudtips.ru", "api.hh.ru",
        "pypi.org", "files.pythonhosted.org", "en.wikipedia.org",
        "hf.co", "api.anthropic.com", "generativelanguage.googleapis.com",
        "api.mistral.ai", "api.x.ai", "api.together.xyz", "api.cerebras.ai",
        "imap.gmail.com", "smtp.gmail.com", "api.platega.com",
    ):
        assert required in allowed, f"обязательный домен отсутствует в whitelist: {required}"


def test_guard_outbound_url_and_clear_rejection_message():
    ok, msg = sup.guard_outbound_url("https://api.github.com/repos/hanoric11-ops/Noah")
    assert ok is True and msg == ""

    ok2, msg2 = sup.guard_outbound_url("https://unknown-service-example.org/v1/test", service="UnknownTest")
    assert ok2 is False
    assert "белые списки" in msg2.lower()
    assert "unknown-service-example.org" in msg2.lower()
    assert "надзирател" in msg2.lower()

    popped = sup.pop_recent_whitelist_block()
    assert popped is not None
    assert popped["host"] == "unknown-service-example.org"


def test_action_open_url_and_execute_block_unlisted_host():
    res = execute_action("open_url", {"url": "https://not-in-whitelist-xyz.org/page"})
    low = res.lower()
    assert "не внесён в белые списки" in low
    assert "not-in-whitelist-xyz.org" in low


def test_gateway_a2a_url_check_blocks_unlisted_and_allows_local():
    ok_local, _, host_local = _is_a2a_url_allowed("http://127.0.0.1:9000/a2a")
    assert ok_local is True and host_local == "127.0.0.1"

    ok_bad, msg_bad, host_bad = _is_a2a_url_allowed("https://rogue-a2a-node.org/rpc")
    assert ok_bad is False and host_bad == "rogue-a2a-node.org"
    assert "не разрешён" in msg_bad.lower()
    assert "белые списки" in msg_bad.lower()


def test_openai_cloud_and_dlman_and_speaches_block_unlisted(tmp_path):
    from noah.brains.openai_cloud import _ping, fetch_models
    from noah.dlman import download
    from noah.speaches_client import SpeachesClient

    code, msg, _url = _ping("custom", "sk-test", "gpt-test", base_url="https://unlisted-llm.example.org/v1")
    assert code == -2
    assert "не внесён в белые списки" in msg.lower()

    models, ferr = fetch_models("custom", "sk-test", base_url="https://unlisted-llm.example.org/v1")
    assert models is None
    assert "не внесён в белые списки" in ferr.lower()

    with pytest.raises(RuntimeError) as dl_exc:
        download("test-dl", "https://unlisted-cdn.example.org/file.bin", tmp_path / "file.bin")
    assert "не внесён в белые списки" in str(dl_exc.value).lower()
    assert "unlisted-cdn.example.org" in str(dl_exc.value).lower()

    sc = SpeachesClient(base_url="https://unlisted-tts.example.org")
    hc = sc.check_health()
    assert hc["ok"] is False
    assert "не внесён в белые списки" in hc["error"].lower()


def test_router_surfaces_whitelist_blocked_error():
    from noah.brains import Router
    from noah.supervisor import WhitelistBlockedError

    class _FakeBlockedCloud:
        requires_api_key = True
        supports_streaming = False

        @staticmethod
        def label():
            return "FakeCloud"

        @staticmethod
        def chat(messages, tools=None, **kw):
            raise WhitelistBlockedError("https://blocked-cloud.example.org/v1")

    r = Router.__new__(Router)
    r.local = None
    r.cloud = _FakeBlockedCloud()
    r.specialists = {}
    r.route_mode = "cloud_first"
    r.unlimited_heavy_mode = False
    r.task_models = {}
    r._brains_cfg = {}
    r._local_cfg = {}
    r.privacy_block_cards = False

    with pytest.raises(WhitelistBlockedError) as exc_info:
        r.chat([{"role": "user", "content": "привет"}], tools=None)
    assert "не внесён в белые списки" in str(exc_info.value).lower()


# ------------------------------------------------------------------ 2. Самостоятельная адаптация whitelist
def test_assess_host_safety_allows_safe_and_rejects_dangerous():
    # Опасные случаи всегда отклоняются
    for bad in (
        "https://clck.ru/abc",
        "https://tinyurl.com/test",
        "https://bad-phishing.tk/login",
        "https://githuh.com/fake",
        "https://xn--80ak6aa92e.com/login",
        "http://8.8.8.8/dns",
        "http://169.254.169.254/latest/meta-data",
        "*.example.com",
    ):
        v = sup.assess_host_safety(bad)
        assert v["allowed"] is False, f"опасный хост не отклонён: {bad}"
        assert v["safe"] is False

    # Официальные поддомены доверенных семейств (не входящие в базу) безопасны и автоадаптируются
    good = sup.assess_host_safety("https://custom-edge.googleapis.com/v1/models")
    assert good["allowed"] is True
    assert good["safe"] is True
    assert good["auto_add"] is True
    assert good["score"] >= 80


def test_adapt_whitelist_from_config_adds_safe_and_skips_unsafe():
    cfg = cfgmod.load()
    cfg["brains"]["cloud"]["base_url"] = "https://custom.googleapis.com/v1"
    cfg["speaches"] = {"base_url": "http://192.168.1.55:8000"}
    cfg["n8n"] = {"base_url": "https://evil-phish.tk/webhook"}
    cfgmod.save(cfg)

    rep = sup.adapt_whitelist_from_config(cfg, who="test_suite")
    assert rep["ok"] is True
    added_hosts = {x["host"] for x in rep["added"]}
    rejected_hosts = {x["host"] for x in rep["rejected"]}

    assert "custom.googleapis.com" in added_hosts
    assert "192.168.1.55" in added_hosts
    assert "evil-phish.tk" in rejected_hosts
    assert sup.is_host_allowed("custom.googleapis.com")
    assert sup.is_host_allowed("192.168.1.55")
    assert not sup.is_host_allowed("evil-phish.tk")


def test_adapt_respects_disabled_and_locked_policies():
    # Выключена автоадаптация
    r_off = sup.set_auto_adapt_enabled(False, who="test")
    assert r_off["ok"] is True
    cfg = cfgmod.load()
    cfg["brains"]["cloud"]["base_url"] = "https://sub.openai.com/v1"
    cfgmod.save(cfg)
    rep = sup.adapt_whitelist_from_config(cfg, who="test")
    assert rep["ok"] is False
    assert not sup.is_host_allowed("sub.openai.com")

    # Включили обратно, но заморозили whitelist
    sup.set_auto_adapt_enabled(True, who="test")
    cfg = cfgmod.load()
    cfg.setdefault("security", {})["lock_whitelist"] = True
    cfgmod.save(cfg)
    assert sup.is_whitelist_locked() is True
    rep_locked = sup.adapt_whitelist_from_config(cfg, who="test")
    assert rep_locked["ok"] is False


def test_supervisor_adapt_whitelist_action_registered():
    assert "supervisor_adapt_whitelist" in REGISTRY
    out = execute_action("supervisor_adapt_whitelist", {"action": "check", "host": "clck.ru"})
    assert "нельзя" in out.lower() or "сокращ" in out.lower() or "запрещ" in out.lower()

    out_ok = execute_action("supervisor_adapt_whitelist", {"action": "check", "host": "edge.googleapis.com"})
    assert "можно" in out_ok.lower()


def test_core_bus_supervisor_adapt_and_assess_handlers(tmp_path):
    from noah.core import NoahCore, _KNOWN_TYPES
    for t in ("supervisor.adapt", "supervisor.set_auto_adapt", "supervisor.assess_host"):
        assert t in _KNOWN_TYPES

    core = NoahCore.__new__(NoahCore)
    core._config = cfgmod.load()
    core._supervisor = sup.Supervisor(tmp_path / "data")
    core._profile = "default"
    core._profiles = None
    core._memory = type("_Mem", (), {"add": lambda *a, **k: None})()
    core._scoped_mgr = None
    core._journal_file = None
    core._set_bg_active = lambda _v: None

    r_assess = core.handle_message({"type": "supervisor.assess_host", "host": "clck.ru"})
    assert r_assess["status"] == "ok" and r_assess["verdict"]["allowed"] is False

    r_adapt = core.handle_message({"type": "supervisor.adapt", "who": "test"})
    assert r_adapt["status"] == "ok" and isinstance(r_adapt["hosts"], list)

    r_off = core.handle_message({"type": "supervisor.set_auto_adapt", "enabled": False, "who": "test"})
    assert r_off["status"] == "ok" and r_off["auto_adapt"] is False
    assert sup.is_auto_adapt_enabled() is False

    r_on = core.handle_message({"type": "supervisor.set_auto_adapt", "enabled": True, "who": "test"})
    assert r_on["status"] == "ok" and r_on["auto_adapt"] is True
    assert sup.is_auto_adapt_enabled() is True


# ------------------------------------------------------------------ 3. Remote API + UI маркеры
def test_remote_whitelist_endpoints_roundtrip():
    srv = RemoteServer(port=0, token="wl-secret-tok")
    srv.start()
    try:
        base = f"http://127.0.0.1:{srv.port}"
        hdr = {"X-Noah-Token": "wl-secret-tok"}

        # Без токена -> 401
        code401, _ = _http_call(f"{base}/api/whitelist")
        assert code401 == 401

        # GET /api/whitelist -> список, автоадаптация и метаданные
        code, data = _http_call(f"{base}/api/whitelist", headers=hdr)
        assert code == 200 and data["ok"] is True
        assert isinstance(data["hosts"], list) and len(data["hosts"]) > 40
        assert "auto_adapt" in data and "integrity" in data

        # POST /api/whitelist/assess -> опасный хост отклоняется
        code, av = _http_call(f"{base}/api/whitelist/assess", method="POST", body={"host": "clck.ru"}, headers=hdr)
        assert code == 200 and av["verdict"]["allowed"] is False

        # POST /api/whitelist/add -> опасный домен не принимается
        code, add_bad = _http_call(f"{base}/api/whitelist/add", method="POST", body={"host": "bad-domain.tk"}, headers=hdr)
        assert code == 400 and add_bad["ok"] is False

        # POST /api/whitelist/add + /remove для безопасного поддомена
        code, add_ok = _http_call(f"{base}/api/whitelist/add", method="POST", body={"host": "api.eu.anthropic.com"}, headers=hdr)
        assert code == 200 and add_ok["ok"] is True
        assert sup.is_host_allowed("api.eu.anthropic.com")

        code, rm_ok = _http_call(f"{base}/api/whitelist/remove", method="POST", body={"host": "api.eu.anthropic.com"}, headers=hdr)
        assert code == 200 and rm_ok["ok"] is True

        # POST /api/whitelist/auto toggle + adapt
        code, tog = _http_call(f"{base}/api/whitelist/auto", method="POST", body={"enabled": False}, headers=hdr)
        assert code == 200 and tog["ok"] is True and tog["enabled"] is False
        code, tog2 = _http_call(f"{base}/api/whitelist/auto", method="POST", body={"enabled": True}, headers=hdr)
        assert code == 200 and tog2["ok"] is True and tog2["enabled"] is True
    finally:
        srv.stop()


def test_desktop_and_remote_ui_whitelist_markers_and_crlf():
    panel_bytes = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert panel_bytes.count(b"\r\n") == panel_bytes.count(b"\n"), "noah/ui/panel.py должен сохранять строгий CRLF"
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert "нечитаемый" not in panel_src
    for marker in ("cb_auto_adapt", "cb_sec_auto_adapt", "ed_host_filter", "guard_btn", "_adapt_hosts_clicked"):
        assert marker in panel_src, f"отсутствует маркер UI: {marker}"

    html = _html_page("TOKEN-CHECK")
    for marker in ("guard-tab", "/api/whitelist", "toggleRemoteLang", "X-Noah-Node", "X-Noah-Device-Id", "saveBase64File", "stopSpeak"):
        assert marker in html, f"отсутствует маркер Web/Mobile UI: {marker}"
