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


def test_video_workflow_builder():
    from noah.actions.studio import _build_video_workflow
    wf = _build_video_workflow("ролик", "ltx", 16, 768, 512)
    assert "1" in wf and "6" in wf and "8" in wf
    assert wf["5"]["class_type"] == "EmptyLTXVLatentVideo"
    assert wf["5"]["inputs"]["length"] == 16
    assert any("SaveAnimated" in v.get("class_type", "") for v in wf.values())


def test_studio_video_skip_when_comfy_down():
    out = execute("studio_video", {"prompt": "ролик"})
    assert "не доступен" in out or "ComfyUI" in out


def test_studio_history_registered_safe():
    import noah.actions as A
    assert "studio_history" in A.REGISTRY
    assert A.REGISTRY["studio_history"].risk_for({}) == "safe"


def test_studio_history_empty(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("studio_history", {})
    assert "генераций пока нет" in out


def test_studio_history_records_and_lists(tmp_path, monkeypatch):
    """Успешная генерация → попадает в историю; studio_history показывает."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    from noah.actions import studio as studio_mod
    from noah.actions.studio import _record_gen, _history_path

    _record_gen("фото", "кот на диване", "pid-1", "cat.png", "out")
    _record_gen("видео", "ролик", "pid-2", "clip.webp", "")
    out = execute("studio_history", {})
    assert "2 генерации" in out
    assert "кот на диване" in out and "cat.png" in out
    assert "ролик" in out and "clip.webp" in out
    # файл истории есть
    import os
    assert os.path.isfile(_history_path())
