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


def test_studio_style_save_list_delete(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("studio_style_save", {
        "name": "Кино", "prompt_suffix": "cinematic, film grain",
        "steps": 30, "width": 1280, "height": 720, "frames": 24})
    assert "сохранён" in out
    out = execute("studio_style_list", {})
    assert "Кино" in out and "cinematic" in out
    # удаление
    out = execute("studio_style_delete", {"name": "Кино"})
    assert "удалён" in out
    out = execute("studio_style_list", {})
    assert "стилей пока нет" in out


def test_studio_style_applied_to_workflow(tmp_path, monkeypatch):
    """Стиль применяется к workflow: suffix + настройки."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("studio_style_save", {"name": "Стильный", "prompt_suffix": "smooth, soft",
                                  "steps": 15, "width": 512, "height": 512})
    from noah.actions.studio import _apply_style, _build_workflow
    prompt, steps, width, height, _ = _apply_style(
        "кот", "Стильный", 20, 1024, 1024, 16)
    assert "smooth" in prompt and "кот" in prompt
    assert steps == 15 and width == 512 and height == 512
    wf = _build_workflow(prompt, "sd", steps, width, height)
    assert wf["2"]["inputs"]["text"] == prompt
    assert wf["5"]["inputs"]["steps"] == 15


def test_studio_style_unknown_is_noop(tmp_path, monkeypatch):
    """Несуществующий стиль — без изменений, честно."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    from noah.actions.studio import _apply_style
    prompt, steps, width, height, _ = _apply_style(
        "кот", "нет_такого_стиля", 20, 1024, 1024, 16)
    assert prompt == "кот" and steps == 20


def test_studio_movie_registered_confirm():
    from noah.actions import REGISTRY
    assert "studio_movie" in REGISTRY
    assert REGISTRY["studio_movie"].risk == "confirm"


def test_studio_movie_skip_without_service(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    from noah.actions import studio as studio_mod
    monkeypatch.setattr(studio_mod, "_mp_up", lambda cfg: False)
    out = execute("studio_movie", {"prompt": "ролик о коте"})
    assert "не доступен" in out or "не запущен" in out or "не доступен" in out


def test_studio_movie_generates_and_records(tmp_path, monkeypatch):
    """MoneyPrinterTurbo работает: задача → completed → готово + в истории."""
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    from noah.actions import studio as studio_mod
    monkeypatch.setattr(studio_mod, "_mp_up", lambda cfg: True)

    calls = {"n": 0}

    def fake_mp_api(cfg, method, path, **kw):
        if method == "post" and path.endswith("/video/generate"):
            return True, {"task_id": "task-1"}
        calls["n"] += 1
        return True, {"status": "completed", "video_url": "http://x/out.mp4"}

    monkeypatch.setattr(studio_mod, "_mp_api", fake_mp_api)
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda s: None)
    out = execute("studio_movie", {"prompt": "ролик о коте"})
    assert "готово" in out and "task-1" in out
    out = execute("studio_history", {})
    assert "фильм" in out and "ролик о коте" in out


def test_studio_text_uses_router_and_reports_errors_honestly(tmp_path, monkeypatch):
    """studio_text не запускает повторно NoahCore и не пишет «готово» на ошибке мозга."""
    from noah.paths import set_data_dir_override
    import noah.config as cfg_mod
    import noah.brains as brains_mod
    import noah.core as core_mod

    set_data_dir_override(str(tmp_path))
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", tmp_path / "config.json")
    cfg_mod.save({"brains": {"local": {"enabled": True, "provider": "ollama"}}})

    def _forbid_core(*a, **kw):
        raise AssertionError("studio_text не должен поднимать второй NoahCore")

    monkeypatch.setattr(core_mod, "NoahCore", _forbid_core)

    assert "пустой" in execute("studio_text", {"prompt": "   "}).lower()

    # 1) BrainError -> честный «мозг недоступен», не «готово»
    class _FailingRouter:
        def __init__(self, *a, **kw):
            pass

        def chat(self, *a, **kw):
            raise brains_mod.BrainError("тестовый отказ мозга")

    monkeypatch.setattr(brains_mod, "Router", _FailingRouter)
    err_out = execute("studio_text", {"prompt": "Напиши абзац"})
    assert "готово" not in err_out.lower()
    assert "недоступен" in err_out.lower() and "BrainError" in err_out

    # 2) Ошибка в тексте ответа -> честный «недоступен»
    class _ErrStrRouter:
        def __init__(self, *a, **kw):
            pass

        def chat(self, *a, **kw):
            return "[ОШИБКА] тест", [], "mock"

    monkeypatch.setattr(brains_mod, "Router", _ErrStrRouter)
    err_str_out = execute("studio_text", {"prompt": "Напиши абзац"})
    assert "готово" not in err_str_out.lower()
    assert "недоступен" in err_str_out.lower()

    # 3) Успешный ответ -> готово и соблюдение лимита max_words
    class _OkRouter:
        def __init__(self, *a, **kw):
            pass

        def chat(self, messages, *a, **kw):
            return " ".join(f"слово{i}" for i in range(25)), [], "mock"

    monkeypatch.setattr(brains_mod, "Router", _OkRouter)
    ok_out = execute("studio_text", {"prompt": "Рассказ", "max_words": 12})
    assert ok_out.startswith("Студия-текст: готово")
    assert "слово11" in ok_out and "слово12" not in ok_out
