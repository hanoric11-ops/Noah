"""Tests for optional background-service adapters in the core runtime."""
from __future__ import annotations

from types import SimpleNamespace


def test_set_background_active_forwards_services_and_activity(monkeypatch):
    from noah import bgops
    from noah.core_background_runtime import set_background_active

    supervisor = object()
    syswatch = object()
    events = []
    service = SimpleNamespace(set_active=lambda active: events.append(active))
    monkeypatch.setattr(
        bgops,
        "get_bgops",
        lambda **kwargs: events.append(kwargs) or service,
    )
    core = SimpleNamespace(_supervisor=supervisor, _syswatch=syswatch)

    assert set_background_active(core, True) is None
    assert events == [
        {"supervisor": supervisor, "syswatch": syswatch},
        True,
    ]


def test_set_background_active_ignores_optional_service_failures(monkeypatch):
    from noah import bgops
    from noah.core_background_runtime import set_background_active

    def _fail_get_bgops(**_kwargs):
        raise RuntimeError("background services unavailable")

    monkeypatch.setattr(bgops, "get_bgops", _fail_get_bgops)
    assert set_background_active(SimpleNamespace(), False) is None
