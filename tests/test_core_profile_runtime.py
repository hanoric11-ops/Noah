"""Tests for profile resolution in the core profile runtime."""
from __future__ import annotations

from types import SimpleNamespace


def test_get_active_profile_preserves_configured_id_and_default():
    from noah.core_profile_runtime import get_active_profile

    core = SimpleNamespace(_config={"profiles": {"active": "work"}})
    assert get_active_profile(core) == "work"

    core._config = {"profiles": {}}
    assert get_active_profile(core) == "default"

    # Resolution returns the stored identifier verbatim; the safe public alias
    # is responsible for its historical fallback behavior.
    core._config = {"profiles": {"active": ""}}
    assert get_active_profile(core) == ""


def test_active_profile_safe_alias_falls_back_on_invalid_config_shape():
    from noah.core import NoahCore

    core = object.__new__(NoahCore)
    core._config = {"profiles": None}
    core._profile = "work"

    assert core._active_profile() == "work"


def test_active_language_uses_profile_resolution_and_voice_fallback(monkeypatch):
    from noah import i18n
    from noah.core_profile_runtime import active_language

    config = {"voice": {"language": "fr"}}
    core = SimpleNamespace(_config=config, _profile="work")
    calls = []
    monkeypatch.setattr(
        i18n,
        "get_language",
        lambda cfg, profile=None: calls.append((cfg, profile)) or "en",
    )

    assert active_language(core) == "en"
    assert calls == [(config, "work")]

    def _broken_get_language(*_args, **_kwargs):
        raise RuntimeError("language service unavailable")

    monkeypatch.setattr(i18n, "get_language", _broken_get_language)
    assert active_language(core) == "fr"

    core._config = {"voice": {"language": "  "}}
    assert active_language(core) == "ru"
