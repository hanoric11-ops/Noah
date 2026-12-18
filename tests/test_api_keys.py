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


def test_unknown_and_expired_tokens_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, "_store_path", lambda: tmp_path / "private_api_keys.json")
    import time
    monkeypatch.setattr(api_keys.time, "time", lambda: 1000)
    result = api_keys.create_key("short", expires_in=60)
    monkeypatch.setattr(api_keys.time, "time", lambda: 1060)
    assert api_keys.authenticate(result["key"]) is None
    assert api_keys.authenticate("noah_not-a-real-token-xxxxxxxxxxxxxxxxxxxxxxxx") is None


@pytest.mark.parametrize("url", [
    "http://relay.example.com", "https://127.0.0.1", "https://192.168.0.2",
    "https://[::1]", "https://pc.local", "https://user:password@relay.example.com",
])
def test_external_key_relay_rejects_obviously_local_or_insecure_urls(url):
    from noah.remote.relay_client import external_api_relay_base

    assert external_api_relay_base(url) == ""


def test_external_key_relay_uses_https_client_base():
    from noah.remote.relay_client import external_api_relay_base

    assert external_api_relay_base("wss://relay.example.com/noah/ws/pc") == "https://relay.example.com/noah"
