"""Generated, scoped credentials for Noah's OpenAI-compatible API."""
import pytest

from noah import api_keys


def test_generated_key_is_one_time_secret_and_only_digest_is_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "private_api_keys.json")
    result = api_keys.create_key("IDE", scopes=["models:read", "chat:complete"], models=["noah-local"], expires_in=3600)
    assert result["key"].startswith("noah_")
    raw = (tmp_path / "private_api_keys.json").read_text(encoding="utf-8")
    assert result["key"] not in raw
    assert api_keys.authenticate(result["key"])["models"] == ["noah-local"]
    listed = api_keys.list_keys()[0]
    assert "key" not in listed and "digest" not in listed


def test_scope_model_revoke_and_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "private_api_keys.json")
    chat = api_keys.create_key("chat", scopes=["chat:complete"], models=["local"])
    ctx = api_keys.authenticate(chat["key"])
    assert ctx and ctx["scopes"] == ["chat:complete"] and ctx["models"] == ["local"]
    assert api_keys.revoke_key(chat["id"])
    assert api_keys.authenticate(chat["key"]) is None
    with pytest.raises(ValueError):
        api_keys.create_key("bad", scopes=["admin:all"])
    with pytest.raises(ValueError):
        api_keys.create_key("expired", expires_in=1)


def test_per_key_rate_limit_uses_rolling_window():
    api_keys._RATE_LIMITS.clear()
    assert api_keys.check_rate_limit("key-a", limit=2, window_seconds=10, now=100.0)
    assert api_keys.check_rate_limit("key-a", limit=2, window_seconds=10, now=101.0)
    assert not api_keys.check_rate_limit("key-a", limit=2, window_seconds=10, now=102.0)
    assert api_keys.check_rate_limit("key-b", limit=2, window_seconds=10, now=102.0)
    assert api_keys.check_rate_limit("key-a", limit=2, window_seconds=10, now=111.0)
    assert not api_keys.check_rate_limit("", limit=2, window_seconds=10, now=112.0)


def test_unknown_and_expired_tokens_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "private_api_keys.json")
    import time
    monkeypatch.setattr(api_keys.time, "time", lambda: 1000)
    result = api_keys.create_key("short", expires_in=60)
    monkeypatch.setattr(api_keys.time, "time", lambda: 1060)
    assert api_keys.authenticate(result["key"]) is None
    assert api_keys.authenticate("noah_not-a-real-token-xxxxxxxxxxxxxxxxxxxxxxxx") is None
