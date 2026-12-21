"""Регрессионные тесты Поддержки ПО («support@example.test»), frozen-safety и graceful stop ядра."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

from noah import config as cfgmod
from noah import core as coremod
from noah import i18n as i18nmod
from noah import journal as journalmod
from noah import paths as pathsmod
from noah import support as supportmod
from noah.ui import icons as iconsmod

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def isolated_support(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NOAH_SUPPORT_EMAIL", "support@example.test")
    monkeypatch.setattr(pathsmod, "_config_override", None)
    monkeypatch.setattr(pathsmod, "_app_data_cache", None)
    monkeypatch.setattr(pathsmod, "_app_data_done", False)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    supportmod._RECENT_ERRORS.clear()
    supportmod._HOUR_TIMESTAMPS.clear()
    cfg = cfgmod.load()
    cfgmod.save(cfg)
    yield tmp_path


def test_support_defaults_icons_and_i18n(monkeypatch):
    monkeypatch.delenv("NOAH_SUPPORT_EMAIL", raising=False)
    assert supportmod.support_recipient() == ""
    assert "developer_email" not in cfgmod.DEFAULTS["support"]
    assert cfgmod.DEFAULTS["support"]["auto_send_errors"] is False
    assert iconsmod.has_icon("lifebuoy")
    for lang in ("ru", "en", "de", "fr", "es", "uk", "kk"):
        assert i18nmod.STRINGS[lang].get("nav.support"), f"missing nav.support in {lang}"


def test_support_sanitize_strips_secrets_and_cards(isolated_support: Path):
    cfg = cfgmod.load()
    cfg["brains"]["cloud"]["api_key"] = "my-super-secret-cloud-key-999"
    cfg["email"]["password"] = "my-mailbox-secret-pw"
    cfgmod.save(cfg)

    raw = (
        "Ошибка API my-super-secret-cloud-key-999; pass=my-mailbox-secret-pw; "
        "token sk-abcdef1234567890abcd; ghp_abcdef1234567890abcdef12; "
        "карта 4111 2222 3333 4444 и Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    )
    cleaned = supportmod.sanitize_report_text(raw, cfg)
    assert "my-super-secret-cloud-key-999" not in cleaned
    assert "my-mailbox-secret-pw" not in cleaned
    assert "sk-abcdef1234567890abcd" not in cleaned
    assert "ghp_abcdef1234567890abcdef12" not in cleaned
    assert "4111 2222 3333 4444" not in cleaned
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in cleaned
    assert "[СКРЫТО]" in cleaned
    assert "[КАРТА СКРЫТА]" in cleaned


def test_support_collect_and_mailto(isolated_support: Path):
    try:
        raise ValueError("тестовая ошибка модуля")
    except ValueError as exc:
        pkg = supportmod.collect_diagnostic_package(
            category="голос",
            summary="Ошибка распознавания речи",
            detail="микрофон отвалился",
            exc=exc,
            contact="user@example.com",
        )
    assert "support@example.test" in pkg
    assert "Ошибка распознавания речи" in pkg
    assert "ValueError: тестовая ошибка модуля" in pkg
    assert "user@example.com" in pkg

    url = supportmod.compose_mailto_url("Тест темы", "Текст обращения")
    assert url.startswith("mailto:support@example.test?subject=")
    assert "body=" in url


def test_support_send_smtp_and_queue_flush(isolated_support: Path, monkeypatch: pytest.MonkeyPatch):
    # 1. Без настроенной почты — сохраняется в queued_outbox + файл outbox
    res_q = supportmod.send_report(
        category="общий",
        subject="Проверка очереди",
        message="Описание ошибки без SMTP",
        include_diag=True,
    )
    assert res_q["ok"] is False
    assert res_q["status"] == "queued_outbox"
    assert Path(res_q["report_file"]).is_file()
    hist = supportmod.list_history(10)
    assert len(hist) == 1 and hist[0]["status"] == "queued_outbox"

    # 2. Настраиваем SMTP и доотправляем очередь (flush_outbox)
    cfg = cfgmod.load()
    cfg["email"] = {
        "enabled": True,
        "preset": "gmail",
        "address": "sender@example.com",
        "password": "app-password-1234",
    }
    cfgmod.save(cfg)

    sent_calls: list[tuple[str, str, str]] = []

    def _fake_mail_send(*, to: str, subject: str, text: str) -> str:
        sent_calls.append((to, subject, text))
        return f"письмо отправлено: {to} ({subject})"

    from noah.actions import email_imap
    monkeypatch.setattr(email_imap, "mail_send", _fake_mail_send)

    fl = supportmod.flush_outbox()
    assert fl["ok"] is True
    assert fl["sent"] == 1
    assert fl["pending"] == 0
    assert sent_calls and sent_calls[0][0] == "support@example.test"

    # 3. Прямая отправка сразу через SMTP
    res_ok = supportmod.send_report(
        category="раздел",
        subject="Падение Студии",
        message="Не хватило VRAM",
    )
    assert res_ok["ok"] is True
    assert res_ok["status"] == "sent_smtp"
    assert len(sent_calls) == 2


def test_support_send_gmail_fallback(isolated_support: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = cfgmod.load()
    cfg["email"] = {"enabled": False}
    cfg["gmail"] = {"access_token": "ya29.fake_oauth_token", "user_email": "me@gmail.com"}
    cfgmod.save(cfg)

    calls: list[tuple[str, str]] = []

    def _fake_gmail_send(*, to: str, subject: str, body: str) -> str:
        calls.append((to, subject))
        assert "ya29.fake_oauth_token" not in body
        return f"Отправлено ({to}, id=msg_123)."

    from noah.actions import gmail
    monkeypatch.setattr(gmail, "gmail_send_message", _fake_gmail_send)

    res = supportmod.send_report(category="голос", subject="Тест Gmail", message="Проверка")
    assert res["ok"] is True
    assert res["status"] == "sent_gmail"
    assert calls == [("support@example.test", "Тест Gmail")]


def test_support_auto_error_dedup_and_journal_hook(isolated_support: Path, monkeypatch: pytest.MonkeyPatch):
    sent: list[dict] = []
    supportmod.save_support_settings(auto_send_errors=True)
    monkeypatch.setattr(
        supportmod,
        "send_report",
        lambda **kw: sent.append(kw) or {"ok": True, "status": "queued_outbox", "message": "ok", "report_file": ""},
    )

    ok1 = supportmod.report_runtime_error(
        "голос", "сбой микрофона", "Device unavailable", force_in_test=True, sync=True
    )
    ok2 = supportmod.report_runtime_error(
        "голос", "сбой микрофона", "Device unavailable", force_in_test=True, sync=True
    )
    # Рекурсия/поддержка должна блокироваться всегда
    ok_self = supportmod.report_runtime_error(
        "поддержка", "внутренняя ошибка", "skip", force_in_test=True, sync=True
    )
    assert ok1 is True
    assert ok2 is False  # дедупликация по (where, action)
    assert ok_self is False
    assert len(sent) == 1
    assert sent[0]["kind"] == "auto_error"

    # Проверка _notify_support при отключённом test-режиме
    called: list[tuple] = []
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delitem(sys.modules, "pytest", raising=False)
    monkeypatch.setattr(
        supportmod,
        "report_runtime_error",
        lambda **kw: called.append((kw["where"], kw["action"], kw["is_crash"])) or True,
    )
    journalmod._notify_support("ядро", "boom", "detail", is_crash=True)
    assert called == [("ядро", "boom", True)]


def test_core_bus_support_handlers_and_graceful_stop(isolated_support: Path):
    outbox: list[dict] = []

    class _FakeBus:
        def send(self, msg: dict) -> None:
            outbox.append(msg)

    class _FakeCore:
        _stopped = False

        def handle_message(self, msg: dict) -> dict:
            return {"ok": True}

    coremod._process_bus_message(_FakeCore(), _FakeBus(), {"type": "support.status"})
    assert outbox and outbox[-1]["type"] == "support.status"
    assert outbox[-1]["developer_email"] == "support@example.test"

    coremod._process_bus_message(
        _FakeCore(),
        _FakeBus(),
        {"type": "support.preview", "category": "чат", "subject": "Т", "message": "М"},
    )
    assert outbox[-1]["type"] == "support.preview"
    assert "Т" in outbox[-1]["text"]

    coremod._process_bus_message(
        _FakeCore(),
        _FakeBus(),
        {
            "type": "support.save_settings",
            "auto_send_errors": False,
            "include_logs": True,
            "sender_contact": "@tester",
        },
    )
    assert outbox[-1]["type"] == "support.status"
    assert outbox[-1]["settings"]["auto_send_errors"] is False
    assert outbox[-1]["settings"]["sender_contact"] == "@tester"

    coremod._process_bus_message(
        _FakeCore(),
        _FakeBus(),
        {
            "type": "support.send",
            "category": "чат",
            "subject": "Письмо через шину",
            "message": "Подробности",
            "open_mailto": False,
        },
    )
    assert outbox[-1]["type"] == "support.sent"
    assert Path(outbox[-1]["report_file"]).is_file()

    # Проверка _dispatch_bus_message при _stopped=True — игнорирует сообщения
    stopped_core = _FakeCore()
    stopped_core._stopped = True
    prev_len = len(outbox)
    coremod._dispatch_bus_message(stopped_core, _FakeBus(), {"type": "support.status"})
    assert len(outbox) == prev_len

    # Проверка _bus_workers join в NoahCore.stop() (без реальных БД)
    joined = threading.Event()
    dummy = coremod.NoahCore.__new__(coremod.NoahCore)
    dummy._stopped = False
    dummy._bus_workers_lock = threading.Lock()
    dummy._bus_workers = set()
    dummy._chat_cancel_event = threading.Event()
    dummy._mind = None
    dummy._journal_file = False

    def _slow_worker():
        time.sleep(0.05)
        joined.set()

    th = threading.Thread(target=_slow_worker, daemon=True)
    dummy._bus_workers.add(th)
    th.start()
    dummy.stop()
    assert dummy._stopped is True
    assert joined.is_set() is True


def test_panel_support_contract_and_frozen_guards(monkeypatch: pytest.MonkeyPatch):
    panel_bytes = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert panel_bytes.replace(b"\r\n", b"").count(b"\n") == 0, "panel.py должен быть строго CRLF"
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    assert "PAGE_SUPPORT = 21" in src
    assert '(21, "lifebuoy", "Поддержка")' in src
    assert '21: "nav.support"' in src
    assert "def _support_page(self)" in src
    assert 'journal.error("голос", "ошибка голосовой подсистемы"' in src
    assert 'getattr(sys, "frozen", False)' in src

    # Frozen safety для sci_packages и appgen
    import shutil
    from noah.actions import sci_packages
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "C:/Noah/Noah.exe")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sci_packages, "_is_installed", lambda mod: False)
    msg = sci_packages.sci_packages_install("sympy")
    assert "Noah.exe" in msg or "Python" in msg

    appgen_src = (ROOT / "noah" / "actions" / "appgen.py").read_text(encoding="utf-8")
    assert "ThreadingHTTPServer" in appgen_src
    assert 'getattr(sys, "frozen", False)' in appgen_src


def test_no_public_recipient_leaves_local_draft_even_with_saved_opt_in(isolated_support, monkeypatch):
    monkeypatch.delenv('NOAH_SUPPORT_EMAIL')
    cfg = cfgmod.load()
    cfg['support'].update(auto_send_errors=True, developer_email='old@example.test')
    cfgmod.save(cfg)
    assert not supportmod.report_runtime_error('fixture', 'error', force_in_test=True, sync=True)
    assert supportmod.compose_mailto_url('test', 'body') == ''
    res = supportmod.send_report(subject='fixture', message='draft', include_diag=False,
                                 open_mailto_if_unconfigured=True)
    assert res['status'] == 'local_draft' and res['to'] == '' and res['mailto_url'] == ''
    assert 'old@example.test' not in Path(res['report_file']).read_text(encoding='utf-8')


def test_support_refuses_mailto_header_injection(monkeypatch):
    monkeypatch.setenv('NOAH_SUPPORT_EMAIL', 'safe@example.test?bcc=other@example.test')
    assert supportmod.support_recipient() == ''
    assert supportmod.compose_mailto_url('fixture', 'body') == ''
