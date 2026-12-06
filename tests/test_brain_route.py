"""Тесты адаптивного мозга (оптимизация §6): выбор модели по задаче."""
import sys
import types

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    req.exceptions.ConnectionError = _Exc
    req.exceptions.Timeout = _Exc
    req.get = lambda *a, **k: None
    req.post = lambda *a, **k: None
    req.request = lambda *a, **k: None
    sys.modules["requests"] = req

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_ollama(monkeypatch):
    """OllamaProvider не пытается пинговать Ollama, а маршрутизация не зависит от занятости VRAM на хосте."""
    from noah import ipw
    from noah.brains import ollama_local
    monkeypatch.setattr(ollama_local, "_try_boot_ollama", lambda *a, **k: False)
    monkeypatch.setattr(
        ipw,
        "probe_gpu_vram",
        lambda: {"gpu_present": False, "gpu_pct": 0.0, "vram_used_gb": 0.0, "vram_total_gb": 0.0},
    )


def _router(routes=None):
    from noah.brains import Router
    cfg = {"local": {"enabled": True}, "routes": routes or {}}
    return Router(brains_cfg=cfg)


def test_classify_task():
    assert _router().classify_task("почему нет связи") == "simple"
    assert _router().classify_task("посмотри проект и архитектуру") == "complex"
    assert _router().classify_task("почему падает функция на Python") == "code"


def test_model_for_task_without_routes():
    r = _router()
    sel = r.model_for_task("код на python")
    assert sel["task"] == "code"
    assert sel["source"] == "local"


def test_model_for_task_with_routes():
    r = _router({"simple": "glm", "complex": "qwen", "code": "llama3"})
    assert r.model_for_task("просто привет")["model"] == "glm"
    assert r.model_for_task("разбери сложную архитектуру")["model"] == "qwen"
    assert r.model_for_task("почини код")["model"] == "llama3"
    assert all(s["source"] == "routes"
               for s in (r.model_for_task("a"), r.model_for_task("b"), r.model_for_task("c")))


def test_info_includes_routes():
    r = _router({"code": "llama3"})
    assert r.info()["routes"] == {"code": "llama3"}


def test_brain_actions_registered():
    from noah.actions import REGISTRY
    assert "brain_route" in REGISTRY and REGISTRY["brain_route"].risk == "safe"
    assert "brain_info" in REGISTRY and REGISTRY["brain_info"].risk == "safe"


def test_brain_route_action():
    from noah.actions.brain import brain_route
    out = brain_route("почини код на python")
    assert "code" in out or "модель" in out
    out = brain_route("почини код на python", apply=True)
    assert "Ротация" in out or "адаптив" in out or "модель" in out


class _FakeRouter:
    def __init__(self, routes=None):
        self.routes = routes or {}
        self.route_calls = []
        self.chat_calls = []

    def route_task(self, text):
        self.route_calls.append(text)
        return "Ротация"

    def chat(self, messages, tools=None, role=None, on_delta=None):
        self.chat_calls.append(role)
        return ("ответ", [])


def test_core_chat_applies_adaptive_routing(tmp_path, monkeypatch):
    """В чате ядра route_task применяется перед вызовом мозга."""
    from noah import paths as _paths_mod
    monkeypatch.setattr(_paths_mod, "_config_override", str(tmp_path))
    monkeypatch.setattr(_paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(_paths_mod, "_app_data_done", False)
    from noah.core import NoahCore
    core = NoahCore()
    router = _FakeRouter(routes={"code": "llama3"})
    core._router = router
    out = core._do_chat([{"role": "user", "content": "почини код на python"}])
    assert out["content"] == "ответ"
    assert router.route_calls, "роутинг задачи вызван перед мозгом"
    assert "python" in router.route_calls[0]
    assert router.chat_calls == ["main"]


def test_core_chat_no_routes_no_switch(tmp_path, monkeypatch):
    """Без routes роутинг не вызывается (но мозг вызывается)."""
    from noah import paths as _paths_mod
    monkeypatch.setattr(_paths_mod, "_config_override", str(tmp_path))
    monkeypatch.setattr(_paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(_paths_mod, "_app_data_done", False)
    from noah.core import NoahCore
    core = NoahCore()
    router = _FakeRouter(routes={})
    core._router = router
    out = core._do_chat([{"role": "user",
                          "content": "расскажи про исторические события Древнего Рима"}])
    assert out["content"] == "ответ"
    assert router.route_calls == []
    assert router.chat_calls == ["main"]
