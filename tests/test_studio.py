"""Тесты внутренней студии (требование №1): ComfyUI-фасад.

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- без ComfyUI — честный пропуск с инструкцией (не ошибка);
- шаблон workflow строится корректно (ComfyUI API).
"""
import sys
import types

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


def test_studio_actions_registered():
    for n in ("studio_status", "studio_generate_image", "studio_text", "studio_video"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"


def test_studio_risk_levels():
    assert A.REGISTRY["studio_status"].risk_for({}) == "safe"
    assert A.REGISTRY["studio_generate_image"].risk_for({}) == "confirm"
    assert A.REGISTRY["studio_video"].risk_for({}) == "confirm"
    assert A.REGISTRY["studio_text"].risk_for({}) == "safe"


def test_studio_status_honest_skip_when_comfy_down():
    out = execute("studio_status", {})
    assert "ComfyUI не доступен" in out or "не доступен" in out


def test_studio_image_skip_when_comfy_down():
    out = execute("studio_generate_image", {"prompt": "кот"})
    assert "не доступен" in out


def test_studio_video_skip_when_down():
    out = execute("studio_video", {"prompt": "ролик"})
    assert "не запущен" in out or "не доступен" in out


def test_workflow_builder_shape():
    from noah.actions.studio import _build_workflow
    wf = _build_workflow("кот", "sd_xl", 20, 1024, 1024)
    assert "1" in wf and "5" in wf and "7" in wf  # checkpoint, sampler, save
    assert wf["2"]["inputs"]["text"] == "кот"
    assert wf["4"]["inputs"]["width"] == 1024
    assert wf["5"]["class_type"] == "KSampler"
