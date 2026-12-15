"""Регрессионные тесты исправлений критических багов (сеть/голос, шина, UI, навыки, i18n, почта)."""
from __future__ import annotations

import glob
import re
import socket
import threading
import time
from pathlib import Path

import pytest


def test_supervisor_allowed_hosts_and_dns_ip_mapping(monkeypatch, tmp_path):
    from noah import supervisor

    assert supervisor.is_host_allowed("cas-bridge.xethub.hf.co") is True
    assert supervisor.is_host_allowed("hf-mirror.com") is True
    assert supervisor.is_host_allowed("imap.gmail.com") is True

    # Тест связки getaddrinfo -> _lookup_resolved_host -> connect без ложного блока по IP
    fake_ip = "198.51.100.42"
    blocked_ip = "203.0.113.77"
    orig_getaddrinfo = socket.getaddrinfo
    connected_targets: list[tuple] = []

    def fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if host == "cas-bridge.xethub.hf.co":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (fake_ip, port or 443))]
        return orig_getaddrinfo(host, port, family, type, proto, flags)

    def fake_connect(self, addr):
        connected_targets.append(addr)
        return None

    supervisor.uninstall_socket_guard()
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", fake_connect)

    try:
        assert supervisor.install_socket_guard() is True
        res = socket.getaddrinfo("cas-bridge.xethub.hf.co", 443)
        assert res[0][4][0] == fake_ip
        assert supervisor._lookup_resolved_host(fake_ip) == "cas-bridge.xethub.hf.co"

        s1 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s1.connect((fake_ip, 443))
        finally:
            s1.close()
        assert (fake_ip, 443) in connected_targets

        # Прямой неразрешённый IP должен блокироваться
        s2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(supervisor.WhitelistBlockedError):
                s2.connect((blocked_ip, 80))
        finally:
            s2.close()
    finally:
        supervisor.uninstall_socket_guard()


def test_fileindex_status_is_nonblocking_when_lock_busy(tmp_path):
    from noah.fileindex import FileIndex

    db_path = tmp_path / "idx.db"
    fi = FileIndex(db_path=str(db_path), cfg={"fileindex": {"roots": [str(tmp_path)]}})
    try:
        # Удерживаем _lock в другом потоке на 0.4с; status() должен вернуть результат мгновенно (<0.2с)
        entered = threading.Event()
        release = threading.Event()

        def _hold():
            with fi._lock:
                entered.set()
                release.wait(0.6)

        t = threading.Thread(target=_hold, daemon=True)
        t.start()
        assert entered.wait(1.0)
        t0 = time.monotonic()
        st = fi.status()
        dt = time.monotonic() - t0
        release.set()
        t.join(timeout=1.0)
        assert dt < 0.25
        assert "files" in st and "scanned_total" in st
    finally:
        try:
            fi.close()
        except Exception:
            pass


def test_bluemouth_empty_chunks_and_cleanup_status(monkeypatch):
    from noah import voice_engine
    from noah.actions.cleanup import cleanup_status

    bm = voice_engine.BlueMouth()
    monkeypatch.setattr(bm, "ensure", lambda v="maya": None)
    monkeypatch.setattr(bm, "_load_g2p", lambda: None)
    monkeypatch.setattr(bm, "_load_tts", lambda: None)
    monkeypatch.setattr(bm, "_load_style", lambda v="maya": None)
    bm._g2p = lambda txt: ("", set())
    bm._tts = type("FakeTTS", (), {"sample_rate": 44100, "cfgs": {}})()
    bm._style = object()
    wav_path = bm.speak_wav("Привет...", voice_name="maya")
    try:
        raw = Path(wav_path).read_bytes()
        assert raw[:4] == b"RIFF" and len(raw) > 44
    finally:
        try:
            Path(wav_path).unlink(missing_ok=True)
        except Exception:
            pass

    rep = cleanup_status()
    assert "Диск" in rep


def test_core_studio_image_and_page_error_emission(monkeypatch):
    from noah import core as core_mod

    sent: list[dict] = []

    class DummyBus:
        def send(self, msg):
            sent.append(msg)

    class DummyCore:
        _chat_cancel_event = threading.Event()
        _chat_seq = 0

        def handle_message(self, msg):
            raise RuntimeError("boom-llm")

    # 1. studio.action image больше не падает с ImportError(studio_image)
    monkeypatch.setattr("noah.actions.studio._is_up", lambda cfg: False)
    core_mod._process_bus_message(DummyCore(), DummyBus(), {"type": "studio.action", "action": "image", "prompt": "cat"})
    assert any(m.get("type") == "studio.result" and m.get("ok") is True for m in sent)

    # 2a. Несуществующий путь репозитория честно сообщает ошибку (не строит молча карту noah)
    sent.clear()
    core_mod._process_bus_message(
        DummyCore(),
        DummyBus(),
        {"type": "archmap.action", "action": "generate", "repo_path": "/definitely/missing/repo_xyz_123"},
    )
    assert any(m.get("type") == "archmap.result" and "не найден" in m.get("message", "") for m in sent)

    # 2b. Необработанное исключение в обработчике страницы эмитит *.result с ok=False
    sent.clear()
    monkeypatch.setattr("noah.actions.archmap.archmap_generate", lambda **kw: (_ for _ in ()).throw(RuntimeError("boom-arch")))
    core_mod._process_bus_message(
        DummyCore(),
        DummyBus(),
        {"type": "archmap.action", "action": "generate", "repo_path": ""},
    )
    assert any(m.get("type") == "archmap.result" and m.get("ok") is False and "Ошибка:" in m.get("message", "") for m in sent)

    # 3. Ошибка в handle_message при chat.user гарантированно сбрасывает статус на idle
    sent.clear()
    core_mod._process_bus_message(DummyCore(), DummyBus(), {"type": "chat.user", "text": "привет"})
    statuses = [m.get("state") for m in sent if m.get("type") == "chat.status"]
    assert "idle" in statuses
    assert any(m.get("type") == "chat.assistant" for m in sent)


def test_appgen_llm_fast_skip_and_archmap_git_url_detection(monkeypatch):
    from noah.actions import appgen, archmap
    from noah import config as cfgmod

    # Гарантируем, что на живом ПК с запущенной моделью/облаком тест проверяет быстрый пропуск
    monkeypatch.setattr(
        cfgmod,
        "load",
        lambda: {"brains": {"local": {"enabled": False}, "cloud": {"enabled": False}}},
    )
    t0 = time.monotonic()
    res = appgen._try_llm_generate("demo", "Demo", "desc", "web", "default")
    assert res is None
    assert (time.monotonic() - t0) < 3.0

    assert archmap._is_git_url("https://github.com/hanoric11-ops/Noah") is True
    assert archmap._is_git_url("C:\\Projects\\Noah") is False


def test_email_imap_gmail_and_multi_accounts(monkeypatch):
    from noah.actions import email_imap

    assert "gmail" in email_imap.MAIL_PRESETS
    assert email_imap.MAIL_PRESETS["gmail"]["imap_host"] == "imap.gmail.com"
    assert email_imap.MAIL_PRESETS["gmail"]["smtp_host"] == "smtp.gmail.com"

    fake_cfg = {
        "email": {
            "enabled": True,
            "preset": "yandex",
            "address": "main@yandex.ru",
            "password": "p1",
            "active_account": "work@gmail.com",
            "accounts": [
                {"id": "main", "preset": "yandex", "address": "main@yandex.ru", "password": "p1"},
                {"id": "work", "preset": "gmail", "address": "work@gmail.com", "password": "p2"},
            ],
        }
    }
    monkeypatch.setattr("noah.config.load", lambda: fake_cfg)
    accs = email_imap.list_accounts()
    assert len(accs) == 2
    assert email_imap._cfg()["imap_host"] == "imap.gmail.com"
    assert email_imap._cfg("main@yandex.ru")["imap_host"] == "imap.yandex.ru"
    txt = email_imap.mail(action="accounts")
    assert "work@gmail.com" in txt and "main@yandex.ru" in txt


def test_all_skill_descriptions_are_russian():
    cyr_re = re.compile(r"[А-Яа-яЁё]")
    lat_re = re.compile(r"[A-Za-z]")
    english_left = []
    files = sorted(glob.glob("docs/skills/*/SKILL.md"))
    assert len(files) >= 350
    for p in files:
        txt = Path(p).read_text(encoding="utf-8")
        m_d = re.search(r"^description:\s*(.+)$", txt, re.M)
        d = m_d.group(1).strip().strip("\"'") if m_d else ""
        if d and not cyr_re.search(d) and lat_re.search(d):
            english_left.append(p)
    assert english_left == []


def test_i18n_all_7_languages_complete():
    from noah import i18n

    required_keys = (
        "app.title", "nav.home", "nav.chat", "nav.studio", "nav.appgen",
        "nav.archmap", "nav.security", "nav.automation", "nav.search_agents",
        "nav.mind_pro", "btn.send", "btn.speak", "btn.stop", "status.ready", "status.thinking",
    )
    for code in i18n.SUPPORTED_LANGUAGES:
        for k in required_keys:
            val = i18n.tr(k, code)
            assert val and val != k, f"Missing i18n key {k} for {code}"


def test_avatar_ui_and_build_config_markers():
    scene_js = Path("noah/ui/web3d/scene.js").read_text(encoding="utf-8")
    assert "haloRing" not in scene_js
    assert "bindGlbSkeleton" in scene_js
    assert "BUILTIN_MODEL_URLS" in scene_js
    assert "buildClipController" in scene_js
    assert "autoRigStaticHumanoid" in scene_js

    avatar_py = Path("noah/ui/avatar.py").read_text(encoding="utf-8")
    assert "Qt.DashLine" not in avatar_py

    panel_bytes = Path("noah/ui/panel.py").read_bytes()
    assert b"\r\n" in panel_bytes
    assert (panel_bytes.count(b"\n") - panel_bytes.count(b"\r\n")) == 0
    from tests.panel_source import panel_implementation_source
    panel_txt = panel_implementation_source()
    for marker in ("studio_prog", "setTextVisible(False)", "home_quick_out", "cmb_email_accounts", '"gmail"'):
        assert marker in panel_txt

    build_txt = Path("scripts/build_exe.py").read_text(encoding="utf-8")
    for mod in ("noah.voice_engine", "noah.g2p_ru", "noah._blue_shim", "faster_whisper", "ctranslate2"):
        assert mod in build_txt
