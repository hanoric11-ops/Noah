"""Тесты внутренней студии (требование №1): ComfyUI-фасад.

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- без ComfyUI — честный пропуск с инструкцией (не ошибка);
- шаблон workflow строится корректно (ComfyUI API).
"""
import os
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


def test_comfy_image_and_video_workflow_required_inputs():
    """Все обязательные входы ComfyUI (denoise, batch_size, LTXVConditioning, SaveAnimatedWEBP) на месте."""
    from noah.actions.studio import _build_video_workflow, _build_workflow

    wf_img = _build_workflow("три медведя", "sd_xl.safetensors", 25, 1024, 1024, seed=42)
    assert wf_img["4"]["inputs"]["batch_size"] == 1
    assert wf_img["5"]["inputs"]["denoise"] == 1.0
    assert wf_img["5"]["inputs"]["seed"] == 42
    assert "high quality" not in wf_img["3"]["inputs"]["text"].lower()

    wf_vid = _build_video_workflow("три медведя в лесу", "ltx.safetensors", 16, 768, 512, seed=7)
    ltx_in = wf_vid["4"]["inputs"]
    assert "positive" in ltx_in and "negative" in ltx_in and "frame_rate" in ltx_in
    assert "positive_prompt" not in ltx_in and "negative_prompt" not in ltx_in
    assert wf_vid["5"]["inputs"]["batch_size"] == 1
    assert wf_vid["6"]["inputs"]["denoise"] == 1.0
    webp_in = wf_vid["8"]["inputs"]
    assert "quality" in webp_in and "method" in webp_in and "lossless" in webp_in


def test_comfy_checkpoint_discovery_and_missing_models(tmp_path, monkeypatch):
    """Пустой список чекпоинтов не шлёт битый /prompt, а доступный чекпоинт подставляется автоматически."""
    from noah.paths import set_data_dir_override
    from noah.actions import studio as studio_mod

    set_data_dir_override(str(tmp_path))
    monkeypatch.setattr(studio_mod, "_is_up", lambda cfg: True)
    monkeypatch.setattr(studio_mod, "_maybe_auto_unload_vram", lambda cfg: "")

    posted = []

    # 1) Пустой список моделей -> без /prompt, честное сообщение
    def fake_api_empty(cfg, method, path, **kw):
        if path == "/models/checkpoints":
            return True, []
        if path == "/prompt":
            posted.append(kw.get("json"))
        return False, {"error": "unexpected"}

    monkeypatch.setattr(studio_mod, "_api", fake_api_empty)
    out_img_empty = studio_mod.studio_generate_image("три медведя")
    assert "нет ни одной модели" in out_img_empty.lower()
    assert not posted

    out_vid_empty = studio_mod.studio_video("три медведя")
    assert "нет ни одной видео-модели" in out_vid_empty.lower()
    assert not posted

    # 2) Доступен обычный фото-чекпоинт -> авто-подстановка в фото, честный пропуск для видео
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda s: None)

    def fake_api_with_sd(cfg, method, path, **kw):
        if path == "/models/checkpoints":
            return True, ["dreamshaper_8.safetensors"]
        if path == "/prompt":
            posted.append(kw.get("json"))
            return True, {"prompt_id": "pid-ok"}
        if path == "/history/pid-ok":
            return True, {"pid-ok": {"outputs": {"7": {"images": [{"filename": "bear.png", "subfolder": ""}]}}}}
        return False, {"error": "unexpected"}

    monkeypatch.setattr(studio_mod, "_api", fake_api_with_sd)
    out_ok = studio_mod.studio_generate_image("три медведя")
    assert "готово" in out_ok.lower() and "pid-ok" in out_ok
    assert posted[0]["prompt"]["1"]["inputs"]["ckpt_name"] == "dreamshaper_8.safetensors"

    out_vid_no_ltx_ckpt = studio_mod.studio_video("три медведя")
    assert "не найден видео-чекпоинт" in out_vid_no_ltx_ckpt.lower()

    # 3) Видео-чекпоинт есть, но в ComfyUI нет ноды LTXVConditioning -> честное сообщение
    def fake_api_no_ltx_node(cfg, method, path, **kw):
        if path == "/models/checkpoints":
            return True, ["ltx-video-2b-v0.9.5.safetensors"]
        if path == "/object_info/LTXVConditioning":
            return False, {"status_code": 404, "error": "HTTP 404"}
        return False, {"error": "unexpected"}

    monkeypatch.setattr(studio_mod, "_api", fake_api_no_ltx_node)
    out_no_node = studio_mod.studio_video("три медведя")
    assert "ltx-video" in out_no_node.lower() and "отсутствуют ноды" in out_no_node.lower()


def test_moneyprinter_port_separation_and_llama_404_isolation(tmp_path, monkeypatch):
    """MoneyPrinterTurbo по умолчанию не пересекается с llama-server:8080, а HTTP 404 не считается запущенным MP."""
    from noah.actions import studio as studio_mod

    assert ":8080" not in studio_mod.DEFAULT_MONEYPRINTER
    assert ":8085" in studio_mod.DEFAULT_MONEYPRINTER

    class _FakeResp:
        def __init__(self, code, data):
            self.status_code = code
            self._data = data

        def json(self):
            return self._data

    # llama.cpp на /api/v1/config отвечает 404 -> _mp_up обязан вернуть False
    monkeypatch.setattr(
        studio_mod.requests,
        "get",
        lambda *a, **kw: _FakeResp(404, {"error": {"code": 404, "message": "File Not Found"}}),
    )
    assert studio_mod._mp_up({"moneyprinter": "http://127.0.0.1:8080", "timeout": 5}) is False

    # Настоящий MoneyPrinterTurbo отвечает 200 + dict -> True
    monkeypatch.setattr(
        studio_mod.requests,
        "get",
        lambda *a, **kw: _FakeResp(200, {"status": 200, "data": {"app": {}}}),
    )
    assert studio_mod._mp_up({"moneyprinter": "http://127.0.0.1:8085", "timeout": 5}) is True

    # Автонастройка config.toml переносит listen_port на 8085
    mp_dir = tmp_path / "MoneyPrinterTurbo"
    mp_dir.mkdir()
    (mp_dir / "config.example.toml").write_text("[app]\nlisten_port = 8080\n", encoding="utf-8")
    studio_mod._ensure_moneyprinter_port(mp_dir, 8085)
    toml_txt = (mp_dir / "config.toml").read_text(encoding="utf-8")
    assert "listen_port = 8085" in toml_txt

    # _engine_python в frozen режиме не возвращает sys.executable (Noah.exe)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    # Model a packaged launcher, not the real Python running pytest. A verified
    # system Python is a valid fallback, even if it is pytest's own interpreter.
    launcher = tmp_path / "Noah.exe"
    launcher.touch()
    monkeypatch.setattr(sys, "executable", str(launcher))
    assert studio_mod._engine_python(mp_dir) != str(launcher)


def test_moneyprinter_health_check_accepts_modern_ping_endpoint(monkeypatch):
    from noah.actions import studio as studio_mod

    calls = []

    class _PingResp:
        status_code = 200

        @staticmethod
        def json():
            return "pong"

    def fake_get(url, **_kwargs):
        calls.append(url)
        return _PingResp()

    monkeypatch.setattr(studio_mod.requests, "get", fake_get)

    assert studio_mod._mp_up({"moneyprinter": "http://127.0.0.1:8085/", "timeout": 5}) is True
    assert calls == ["http://127.0.0.1:8085/ping"]


def test_studio_text_and_book_cjk_guard_and_pdf_export(tmp_path, monkeypatch):
    """Защита от срыва на китайский язык в studio_text/book, чистые заголовки и гарантированный .pdf экспорт."""
    from noah.paths import set_data_dir_override
    import noah.config as cfg_mod
    import noah.brains as brains_mod
    from noah.actions import studio as studio_mod

    set_data_dir_override(str(tmp_path))
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", tmp_path / "config.json")
    cfg_mod.save({"brains": {"local": {"enabled": True, "provider": "llamacpp"}}})

    # 1) LLM срывается в китайский -> автоматический retry исправляет на чистый русский
    calls = {"n": 0}

    class _LeakThenCleanRouter:
        def __init__(self, *a, **kw):
            pass

        def chat(self, messages, *a, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return (
                    "<think>hmm</think>Медведь замер, 反应过快，我将提供完整、流畅的中文文本。\n**第一章：三只熊**",
                    [],
                    "mock",
                )
            return "Три медведя жили в уютном лесном домике на солнечной поляне.", [], "mock"

    monkeypatch.setattr(brains_mod, "Router", _LeakThenCleanRouter)
    res_txt = execute("studio_text", {"prompt": "3 медведя"})
    assert calls["n"] == 2
    assert not studio_mod._has_cjk(res_txt)
    assert "Три медведя" in res_txt and "<think>" not in res_txt

    # 2) Даже если LLM и на retry оставила китайский блок -> CJK-вычистка удаляет утечку
    class _PersistentLeakRouter:
        def __init__(self, *a, **kw):
            pass

        def chat(self, messages, *a, **kw):
            return (
                "Жили-были три медведя в лесу. Старший медведь оглянулся вокруг反应过快，我将提供完整中文。\n"
                "**第一章：三只熊**\n夕阳西下。",
                [],
                "mock",
            )

    monkeypatch.setattr(brains_mod, "Router", _PersistentLeakRouter)
    res_clean = execute("studio_text", {"prompt": "3 медведя"})
    assert not studio_mod._has_cjk(res_clean)
    assert "Жили-были три медведя" in res_clean

    # 3) Но если сам пользователь просил китайский — CJK не блокируется
    assert studio_mod._detect_target_lang("写一个关于三只熊的故事") == "cjk"

    # 4) Книга с пустым title, сложными символами/markdown и форматом pdf создаёт реальный .pdf
    monkeypatch.setattr(studio_mod, "_books_dir", lambda: str(tmp_path / "studio" / "books"))
    monkeypatch.setattr(studio_mod, "_history_dir", lambda: str(tmp_path / "studio"))

    def _fake_book_chat(prompt, system="", unlimited=True):
        if "план книги" in prompt.lower():
            return True, "**1. Три медведя в чаще** — встреча у лесного ручья"
        return (
            True,
            "Утро началось спокойно 🐻 **Старший медведь** вышел на тропу и увидел " + ("длинныйтокен" * 6),
        )

    monkeypatch.setattr(studio_mod, "_book_chat", _fake_book_chat)
    res_b = studio_mod.generate_book_structured(
        topic="3 медведя",
        title="",
        chapters=1,
        fmt="pdf",
        use_llm=True,
    )
    assert res_b["ok"] is True
    assert res_b["title"] == "3 медведя"
    assert res_b["format"] == "pdf" and res_b["fmt"] == "pdf"
    assert res_b["path"].lower().endswith(".pdf")
    assert os.path.isfile(res_b["path"]) and os.path.getsize(res_b["path"]) > 100
    assert "**" not in res_b["chapters"][0]["title"]
    assert "Развитие темы" not in res_b["chapters"][0]["title"]


def test_core_studio_action_dispatch_book_and_error_flags(tmp_path, monkeypatch):
    """_process_bus_message для studio.action: честный ok=False на сбое и превью/PDF при успехе книги."""
    from types import SimpleNamespace
    from noah.paths import set_data_dir_override
    from noah.actions import studio as studio_mod
    import noah.core as core_mod

    set_data_dir_override(str(tmp_path))
    monkeypatch.setattr(studio_mod, "_books_dir", lambda: str(tmp_path / "studio" / "books"))
    monkeypatch.setattr(studio_mod, "_history_dir", lambda: str(tmp_path / "studio"))
    monkeypatch.setattr(studio_mod, "_is_up", lambda cfg: False)

    sent = []
    bus = SimpleNamespace(send=lambda m: sent.append(m))
    core = SimpleNamespace()

    # 1) Сбой/недоступность image (ComfyUI выключен) -> честный пропуск, прогресс не добегает до 100
    core_mod._process_bus_message(core, bus, {"type": "studio.action", "action": "image", "prompt": "кот"})
    res_err = [m for m in sent if m.get("type") == "studio.result"][-1]
    assert "не доступен" in res_err["message"].lower()
    assert all(m.get("pct") != 100 for m in sent if m.get("type") == "studio.progress")

    # 1b) Реальная ошибка workflow / пустой промпт -> ok=False
    sent.clear()
    core_mod._process_bus_message(core, bus, {"type": "studio.action", "action": "book", "prompt": ""})
    res_book_err = [m for m in sent if m.get("type") == "studio.result"][-1]
    assert res_book_err["ok"] is False

    # 2) Успех book (пустой title, fmt=pdf) -> ok=True, заголовок не "Книга Ноя", файл .pdf в галерее
    sent.clear()
    monkeypatch.setattr(
        studio_mod,
        "_book_chat",
        lambda prompt, system="", unlimited=True: (True, "Трое медведей проснулись ранним утром в сосновом бору."),
    )
    core_mod._process_bus_message(
        core,
        bus,
        {"type": "studio.action", "action": "book", "prompt": "3 медведя", "title": "", "chapters": 1, "fmt": "pdf"},
    )
    res_ok = [m for m in sent if m.get("type") == "studio.result"][-1]
    assert res_ok["ok"] is True
    assert "«3 медведя»" in res_ok["message"]
    assert "Книга Ноя" not in res_ok["message"]
    assert ".pdf" in res_ok["message"].lower()
    assert any(str(item.get("file", "")).endswith(".pdf") for item in (res_ok.get("gallery") or []))


def test_engine_start_waits_for_api_health(tmp_path, monkeypatch):
    """Дочерний процесс считается запущенным только после готовности его API."""
    import subprocess
    import time
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "ComfyUI"
    engine_dir.mkdir()
    (engine_dir / "main.py").write_text("", encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    monkeypatch.setattr(studio_mod, "_engines_dir", lambda: str(log_dir))
    monkeypatch.setattr(studio_mod, "_cfg", lambda: {
        "comfy": "http://127.0.0.1:8188", "moneyprinter": "http://127.0.0.1:8085",
        "timeout": 5, "model": "", "video_model": "", "mp_custom": False,
    })
    monkeypatch.setattr(studio_mod, "_engine_python", lambda _ep: "python")
    monkeypatch.setattr(studio_mod, "discover_studio_engines", lambda: {
        "comfyui": {
            "installed": True, "running": False, "process_alive": False,
            "path": str(engine_dir), "url": "http://127.0.0.1:8188",
        },
        "moneyprinter": {
            "installed": False, "running": False, "process_alive": False,
            "path": "", "url": "http://127.0.0.1:8085",
        },
    })

    class _Proc:
        pid = 12345

        @staticmethod
        def poll():
            return None

        @staticmethod
        def terminate():
            pass

        @staticmethod
        def wait(timeout=None):
            return 0

        @staticmethod
        def kill():
            pass

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _Proc())
    health = iter((False, True))
    monkeypatch.setattr(studio_mod, "_engine_api_ready", lambda *_a: next(health))
    monkeypatch.setattr(studio_mod, "_STUDIO_PROCS", {})
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)

    result = studio_mod.studio_engine_control(
        engine="comfyui", command="start", auto_unload_llm=False,
    )
    assert result["ok"] is True
    assert result["api_ready"] is True
    assert "API готово" in result["message"]
    assert studio_mod._STUDIO_PROCS["comfyui"].pid == 12345


def test_engine_start_timeout_is_not_reported_as_success(tmp_path, monkeypatch):
    """Живой, но не отвечающий процесс даёт явную ошибку API-ready, а не ложный успех."""
    import subprocess
    import time
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "ComfyUI"
    engine_dir.mkdir()
    (engine_dir / "main.py").write_text("", encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    monkeypatch.setattr(studio_mod, "_engines_dir", lambda: str(log_dir))
    monkeypatch.setattr(studio_mod, "_cfg", lambda: {
        "comfy": "http://127.0.0.1:8188", "moneyprinter": "http://127.0.0.1:8085",
        "timeout": 5, "model": "", "video_model": "", "mp_custom": False,
    })
    monkeypatch.setattr(studio_mod, "_engine_python", lambda _ep: "python")
    monkeypatch.setattr(studio_mod, "discover_studio_engines", lambda: {
        "comfyui": {
            "installed": True, "running": False, "process_alive": False,
            "path": str(engine_dir), "url": "http://127.0.0.1:8188",
        },
        "moneyprinter": {
            "installed": False, "running": False, "process_alive": False,
            "path": "", "url": "http://127.0.0.1:8085",
        },
    })

    class _Proc:
        pid = 12346

        @staticmethod
        def poll():
            return None

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _Proc())
    monkeypatch.setattr(studio_mod, "_engine_api_ready", lambda *_a: False)
    monkeypatch.setattr(studio_mod, "_STUDIO_PROCS", {})
    monkeypatch.setattr(studio_mod, "STUDIO_ENGINE_STARTUP_TIMEOUT_SECONDS", 1)
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    result = studio_mod.studio_engine_control(
        engine="comfyui", command="start", auto_unload_llm=False,
    )
    assert result["ok"] is False
    assert result["api_ready"] is False
    assert result["process_alive"] is True
    assert "не стало доступно" in result["message"]
    assert studio_mod._STUDIO_PROCS["comfyui"].pid == 12346


def test_engine_python_finds_noah_runtime_for_nested_engine(tmp_path, monkeypatch):
    from noah.actions import studio as studio_mod

    app_root = tmp_path / "Noah"
    engine_dir = app_root / "data" / "studio" / "engines" / "MoneyPrinterTurbo"
    engine_dir.mkdir(parents=True)
    python = app_root / "runtime" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"runtime fixture")
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    assert studio_mod._engine_python(engine_dir) == str(python)


def test_engine_python_honors_explicit_override(tmp_path, monkeypatch):
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    python = tmp_path / "selected-python.exe"
    python.write_bytes(b"runtime fixture")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("NOAH_ENGINE_PYTHON", str(python))

    assert studio_mod._engine_python(engine_dir) == str(python)


def test_engine_python_probes_system_python_before_returning_it(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from types import SimpleNamespace
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    python = tmp_path / "system-python.exe"
    python.write_bytes(b"runtime fixture")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("NOAH_ENGINE_PYTHON", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: "C:/Python/python.exe" if name == "python" else None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=f"{python}\n", stderr="",
    ))

    assert studio_mod._engine_python(engine_dir) == str(python)


def test_engine_python_resolves_a_working_py_launcher(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from types import SimpleNamespace
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    python = tmp_path / "installed-python.exe"
    python.write_bytes(b"runtime fixture")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("NOAH_ENGINE_PYTHON", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: "C:/Windows/py.exe" if name == "py" else None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=f"{python}\n", stderr="",
    ))

    assert studio_mod._engine_python(engine_dir) == str(python)


def test_engine_python_rejects_py_launcher_without_registered_runtime(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from types import SimpleNamespace
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("NOAH_ENGINE_PYTHON", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: "C:/Windows/py.exe" if name == "py" else None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=112, stdout="No installed Python found!\n", stderr="",
    ))

    assert studio_mod._engine_python(engine_dir) == ""


def test_engine_install_uses_resolved_python_for_moneyprinter_dependencies(tmp_path, monkeypatch):
    import os
    import shutil
    import subprocess
    from types import SimpleNamespace
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    requirements = engine_dir / "requirements.txt"
    requirements.write_text("uvicorn==0.32.1\n", encoding="utf-8")
    python = tmp_path / "selected-python.exe"
    python.write_bytes(b"runtime fixture")
    calls = []
    venv_python = (
        engine_dir / ".venv" / "Scripts" / "python.exe" if os.name == "nt"
        else engine_dir / ".venv" / "bin" / "python"
    )
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("NOAH_ENGINE_PYTHON", str(python))
    monkeypatch.setattr(shutil, "which", lambda name: "git.exe" if name == "git" else None)

    def run(command, **_kw):
        calls.append(command)
        if "venv" in command:
            venv_python.parent.mkdir(parents=True, exist_ok=True)
            venv_python.write_bytes(b"venv fixture")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr("noah.supervisor.guard_outbound_url", lambda *_a, **_kw: (True, "allowed"))

    result = studio_mod.studio_engine_install("moneyprinter", target_dir=str(engine_dir))

    assert result["ok"] is True
    assert calls == [
        [str(python), "-m", "venv", "--clear", str(engine_dir / ".venv")],
        [str(venv_python), "-m", "pip", "install", "-r", str(requirements)],
    ]


def test_engine_install_falls_back_if_moneyprinter_venv_creation_fails(tmp_path, monkeypatch):
    import os
    import shutil
    import subprocess
    from types import SimpleNamespace
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    requirements = engine_dir / "requirements.txt"
    requirements.write_text("uvicorn\n", encoding="utf-8")
    python = tmp_path / "selected-python.exe"
    python.write_bytes(b"runtime fixture")
    venv_python = (
        engine_dir / ".venv" / "Scripts" / "python.exe" if os.name == "nt"
        else engine_dir / ".venv" / "bin" / "python"
    )
    calls = []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("NOAH_ENGINE_PYTHON", str(python))
    monkeypatch.setattr(shutil, "which", lambda name: "git.exe" if name == "git" else None)

    def run(command, **_kw):
        calls.append(command)
        if "venv" in command:
            venv_python.parent.mkdir(parents=True, exist_ok=True)
            venv_python.write_bytes(b"partial venv")
            return SimpleNamespace(returncode=1, stdout="", stderr="venv unavailable")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr("noah.supervisor.guard_outbound_url", lambda *_a, **_kw: (True, "allowed"))

    result = studio_mod.studio_engine_install("moneyprinter", target_dir=str(engine_dir))

    assert result["ok"] is True
    assert result["message"].endswith(".venv недоступно; зависимости установлены в Python приложения.")
    assert calls[-1] == [str(python), "-m", "pip", "install", "-r", str(requirements)]
    assert not (engine_dir / ".venv").exists()


def test_engine_install_does_not_use_py_launcher_without_a_runtime(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from types import SimpleNamespace
    from noah.actions import studio as studio_mod

    engine_dir = tmp_path / "MoneyPrinterTurbo"
    engine_dir.mkdir()
    (engine_dir / "requirements.txt").write_text("uvicorn\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("NOAH_ENGINE_PYTHON", raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: {
        "git": "git.exe", "py": "C:/Windows/py.exe",
    }.get(name))
    monkeypatch.setattr(subprocess, "run", lambda command, **_kw: (
        calls.append(command) or SimpleNamespace(
            returncode=112, stdout="No installed Python found!\n", stderr="",
        )
    ))
    monkeypatch.setattr("noah.supervisor.guard_outbound_url", lambda *_a, **_kw: (True, "allowed"))

    result = studio_mod.studio_engine_install("moneyprinter", target_dir=str(engine_dir))

    assert result["ok"] is False
    assert "NOAH_ENGINE_PYTHON" in result["message"]
    assert calls and all("pip" not in command for command in calls)


def test_discovery_distinguishes_live_process_from_ready_api(tmp_path, monkeypatch):
    """Доступность сервиса не выводится только из того, что его PID ещё жив."""
    from noah.actions import studio as studio_mod

    class _Proc:
        pid = 54321

        @staticmethod
        def poll():
            return None

    monkeypatch.setattr(studio_mod, "_engines_dir", lambda: str(tmp_path))
    monkeypatch.setattr(studio_mod, "_cfg", lambda: {
        "comfy": "http://127.0.0.1:8188", "moneyprinter": "http://127.0.0.1:8085",
        "timeout": 5, "model": "", "video_model": "", "mp_custom": False,
    })
    monkeypatch.setattr(studio_mod, "_find_installed_engine_dir", lambda _engine: "")
    monkeypatch.setattr(studio_mod, "_engine_api_ready", lambda *_args: False)
    monkeypatch.setattr(studio_mod, "_STUDIO_PROCS", {"comfyui": _Proc()})

    result = studio_mod.discover_studio_engines()
    assert result["comfyui"]["running"] is False
    assert result["comfyui"]["api_ready"] is False
    assert result["comfyui"]["process_alive"] is True
    assert result["comfyui"]["pid"] == 54321
