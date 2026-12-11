import os

import pytest

from scripts.windows_visual_bench.windows_agent import (
    WindowsVisualQAAgent,
    _confirm_on_this_pc,
    _matches_noah_window_target,
    _matches_noah_window_title,
    _normalize_bench_url,
    _normalize_local_noah_url,
)


def test_remote_agent_requires_https_but_loopback_http_is_permitted():
    assert _normalize_bench_url("https://preview.example/") == "https://preview.example"
    assert _normalize_bench_url("http://127.0.0.1:8891") == "http://127.0.0.1:8891"
    with pytest.raises(ValueError, match="HTTPS"):
        _normalize_bench_url("http://preview.example")
    with pytest.raises(ValueError, match="query"):
        _normalize_bench_url("https://preview.example/?token=secret")


def test_default_agent_window_filter_accepts_russian_localized_noah_title():
    assert _matches_noah_window_title("Ной — голосовой ИИ-помощник")
    assert _matches_noah_window_title("Noah — Voice AI Assistant")
    assert _matches_noah_window_title("Administrator: Noah - GUI")
    assert not _matches_noah_window_title("NOAH v1.0 — Windows-style visual bench")
    assert not _matches_noah_window_title("Ной — командный центр", "other")


def test_agent_capture_requires_a_qt_noah_window_not_console_or_browser():
    assert _matches_noah_window_target("Ной — голосовой ИИ-помощник", "Qt6QWindowIcon")
    assert _matches_noah_window_target("Noah — Voice AI Assistant", "Qt5152QWindowIcon")
    assert not _matches_noah_window_target("Administrator: Noah - GUI", "ConsoleWindowClass")
    assert not _matches_noah_window_target("Noah", "Chrome_WidgetWin_1")
    assert not _matches_noah_window_target("Noah", "Qt6QWindowIcon", "other")


@pytest.mark.skipif(os.name != "nt", reason="Windows Qt HWND class check")
def test_agent_target_filter_accepts_native_qt_window_class():
    import ctypes
    from ctypes import wintypes

    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    window = QWidget()
    window.setWindowTitle("Ной — голосовой ИИ-помощник")
    window.resize(320, 240)
    window.show()
    app.processEvents()

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    class_buf = ctypes.create_unicode_buffer(256)
    hwnd = wintypes.HWND(int(window.winId()))
    try:
        if user32.GetClassNameW(hwnd, class_buf, len(class_buf)) <= 0:
            pytest.skip("This Qt platform did not expose a native HWND to the test.")
        assert class_buf.value.casefold().startswith("qt"), class_buf.value
        assert _matches_noah_window_target(window.windowTitle(), class_buf.value)
    finally:
        window.close()
        app.processEvents()


def test_noah_master_token_is_restricted_to_loopback_api():
    assert _normalize_local_noah_url("http://localhost:8800/") == "http://localhost:8800"
    with pytest.raises(ValueError, match="loopback"):
        _normalize_local_noah_url("http://remote.example:8800")
    with pytest.raises(ValueError, match="http://localhost"):
        _normalize_local_noah_url("https://remote.example")


def test_confirmation_fails_closed_outside_windows(monkeypatch):
    from scripts.windows_visual_bench import windows_agent as agent_module

    # This test also runs on the Windows hardware runner. Force the non-Windows
    # branch so it never opens a real confirmation dialog or blocks CI.
    from types import SimpleNamespace

    monkeypatch.setattr(agent_module, "os", SimpleNamespace(name="posix"))
    assert _confirm_on_this_pc("start_program", {"program": "notepad"}) is False


def test_agent_heartbeat_preflight_uses_agent_token_and_fails_closed(monkeypatch):
    from scripts.windows_visual_bench import windows_agent as agent_module

    agent = WindowsVisualQAAgent(
        "https://preview.example", "A" * 12, noah_url="http://127.0.0.1:8800",
    )
    agent.bridge_token = "agent-secret"
    requests = []

    def heartbeat(url, **kwargs):
        requests.append((url, kwargs))
        return {"ok": True}

    monkeypatch.setattr(agent_module, "_http_json", heartbeat)
    agent._ensure_agent_session()
    assert requests[-1][0].endswith("/api/bridge/agent/heartbeat")
    assert requests[-1][1]["headers"]["X-Bridge-Token"] == "agent-secret"

    monkeypatch.setattr(agent_module, "_http_json", lambda *_args, **_kwargs: {"ok": False})
    with pytest.raises(RuntimeError, match="отозвал"):
        agent._ensure_agent_session()


def test_agent_tags_local_chat_as_visual_qa_channel(monkeypatch):
    agent = WindowsVisualQAAgent(
        "https://preview.example", "A" * 12, noah_url="http://127.0.0.1:8800",
    )
    posted = {}
    monkeypatch.setattr(agent, "_ensure_agent_session", lambda: None)

    def post(path, payload, *, timeout):
        posted.update(path=path, payload=payload, timeout=timeout)
        return {"ok": True, "answer": "Hello from Noah"}

    monkeypatch.setattr(agent.noah_api, "post", post)
    status, message, output = agent._execute({"type": "chat.send", "text": "Say hello"})

    assert status == "ok"
    assert message == "Ответ Noah получен."
    assert output == "Hello from Noah"
    assert posted["path"] == "/api/chat"
    assert posted["payload"]["channel"] == "visual_qa"
