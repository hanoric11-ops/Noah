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
