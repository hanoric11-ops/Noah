"""Тесты интеграций обмена сообщениями (фаза 8): Telegram/Discord/Gmail.

Проверяем:
- все действия зарегистрированы в реестре с правильным уровнем риска;
- без токена — честный пропуск с инструкцией (не ошибка);
- DLP-страж блокирует секреты в отправляемом тексте ДО сети;
- whitelist надзирателя содержит хосты интеграций.
"""
import sys
import types

# песочница: stub requests (не installed в CI без реальных ключей)
if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc

    class _ConnErr(_Exc):
        pass

    req.exceptions.ConnectionError = _ConnErr

    def _boom(*a, **k):
        raise _ConnErr("connection refused")

    req.get = _boom
    req.post = _boom
    req.request = _boom
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402


def test_integration_actions_registered():
    for n in ("telegram", "discord", "gmail"):
        assert n in A.REGISTRY, f"не зарегистрировано действие {n}"


def test_send_is_confirm_risk():
    for name in ("telegram", "discord", "gmail"):
        assert A.REGISTRY[name].risk_for({"action": "send"}) == "confirm"


def test_status_and_read_are_safe():
    for name in ("telegram", "discord", "gmail"):
        assert A.REGISTRY[name].risk_for({"action": "status"}) == "safe"
        assert A.REGISTRY[name].risk_for({"action": "messages" if name == "discord" else "updates" if name == "telegram" else "list"}) == "safe"


def test_no_token_honest_message(monkeypatch):
    monkeypatch.setattr("noah.config.load", lambda **kwargs: {})
    # без токена в конфиге — честный пропуск, не ошибка
    for name, act in (("telegram", "status"), ("discord", "status"), ("gmail", "status")):
        out = execute(name, {"action": act})
        assert "не задан" in out or "токен" in out.lower()


def test_dlp_blocks_secret_in_send():
    from noah.actions.telegram import _dlp_guard_text
    assert _dlp_guard_text("привет, как дела") is None
    assert _dlp_guard_text("моя карта 4111 1111 1111 1111") is not None
    assert _dlp_guard_text("токен sk-or-v1-abcdefghijklmnopqrstuvwxyz") is not None


def test_integration_hosts_in_whitelist():
    from noah.supervisor import ALLOWED_HOSTS
    hosts = {h for h, _ in ALLOWED_HOSTS}
    for needed in ("api.telegram.org", "discord.com",
                   "api.discord.com", "gmail.googleapis.com",
                   "oauth2.googleapis.com"):
        assert needed in hosts, f"хост {needed} не в whitelist"


def test_send_without_token_does_not_call_network(monkeypatch):
    monkeypatch.setattr("noah.config.load", lambda **kwargs: {})
    # даже с секретом в тексте — отсутствие токена даёт честный пропуск
    out = execute("telegram", {"action": "send", "text": "карта 4111 1111 1111 1111"}, confirmed=True)
    assert "не задан" in out or "токен" in out.lower()
