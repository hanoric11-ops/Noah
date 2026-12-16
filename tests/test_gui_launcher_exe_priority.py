import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_gui_bat_prefers_packaged_executable_and_logs_exit_code():
    raw = (ROOT / "Noah_GUI.bat").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert all(byte < 128 for byte in raw)
    source = raw.decode("ascii")
    assert 'if exist "%~dp0dist\\Noah\\Noah.exe"' in source
    assert 'if exist "%~dp0Noah.exe"' in source
    assert 'if defined NOAH_EXE goto run_exe' in source
    assert source.index('if defined NOAH_EXE goto run_exe') < source.index(":pick_tk")
    assert '"%NOAH_EXE%"' in source
    assert "Noah.exe exit code" in source


def test_panel_helpers_imports_qsize_from_qtcore():
    path = ROOT / "noah" / "ui" / "panel_helpers.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported_from_widgets = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "PySide6.QtWidgets"
        for alias in node.names
    }
    imported_from_core = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "PySide6.QtCore"
        for alias in node.names
    }
    assert "QSize" not in imported_from_widgets
    assert "QSize" in imported_from_core


def test_voice_startup_warmup_defers_native_onnx_session(monkeypatch):
    import threading
    import noah.voice_engine as voice_engine

    calls = []

    class ImmediateThread:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    class FakeMouth:
        ready = True
        _tts = None
        _voice = "maya"
        _active_provider = "CPUExecutionProvider"
        _failed = None
        _warmed = False
        _lock = threading.Lock()

        def ensure(self):
            calls.append("ensure")

        def _load_g2p(self):
            calls.append("g2p")

        def _load_tts(self):
            calls.append("onnx")

        def _load_style(self):
            calls.append("style")

        ensure_async = voice_engine.BlueMouth.ensure_async

    monkeypatch.setattr(voice_engine, "_WARM_STARTED", threading.Event())
    monkeypatch.setattr(voice_engine.threading, "Thread", ImmediateThread)
    FakeMouth().ensure_async(all_voices=False)
    assert calls == ["ensure"]


def test_home_dashboard_retains_cards_used_by_tile_registry():

    source = (ROOT / "noah" / "ui" / "panel_home_dashboard_mixin.py").read_text(encoding="utf-8")
    assert "vis_card = self._build_home_vision_card()" in source
    assert "know_card = self._build_home_knowledge_card()" in source
