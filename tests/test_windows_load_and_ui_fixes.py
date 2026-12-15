"""Регрессионные тесты по оптимизации Windows-производительности, UI-цикла и буфера обмена."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _install_qt_stubs(monkeypatch, *, with_layout_constraints: bool = True):
    """Установить лёгкие заглушки PySide6 для безэкранного теста Островка."""
    for mod in list(sys.modules):
        if mod in ("noah.ui.island",) or mod.startswith("PySide6"):
            monkeypatch.delitem(sys.modules, mod, raising=False)

    ps_mod = types.ModuleType("PySide6")
    qt_core = types.ModuleType("PySide6.QtCore")
    qt_gui = types.ModuleType("PySide6.QtGui")
    qt_widgets = types.ModuleType("PySide6.QtWidgets")

    class _Qt:
        FramelessWindowHint = 1
        WindowStaysOnTopHint = 2
        Tool = 4
        WindowDoesNotAcceptFocus = 8
        WA_TranslucentBackground = 16
        WA_ShowWithoutActivating = 32
        LeftButton = 1
        RightButton = 2
        ShiftModifier = 1
        AlignCenter = 1
        AlignLeft = 2
        AlignVCenter = 4
        PointingHandCursor = 1
        CustomContextMenu = 1
        UserRole = 256
        ItemIsDragEnabled = 1
        ItemIsEnabled = 2
        ItemIsSelectable = 4
        NoPen = 0
        KeepAspectRatio = 1
        SmoothTransformation = 1

    class _Sig:
        def __init__(self, *_a):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def emit(self, *a):
            for cb in list(self._cbs):
                cb(*a)

    class _Timer:
        def __init__(self, *_a):
            self._act = False
            self._iv = 0
            self.timeout = _Sig()

        def setSingleShot(self, _v): pass
        def setInterval(self, ms): self._iv = int(ms)
        def interval(self): return self._iv
        def start(self, ms=None):
            if ms is not None:
                self._iv = int(ms)
            self._act = True
        def stop(self): self._act = False
        def isActive(self): return self._act

    class _Point:
        def __init__(self, x=0, y=0):
            self._x, self._y = int(x), int(y)

        def x(self): return self._x
        def y(self): return self._y
        def __sub__(self, o): return _Point(self._x - o._x, self._y - o._y)

    class _RectF:
        def __init__(self, x=0, y=0, w=200, h=40):
            self._x, self._y, self._w, self._h = float(x), float(y), float(w), float(h)

        def x(self): return int(self._x)
        def y(self): return int(self._y)
        def width(self): return int(self._w)
        def height(self): return int(self._h)
        def right(self): return int(self._x + self._w - 1)
        def bottom(self): return int(self._y + self._h - 1)
        def contains(self, _p): return True

    class _Color:
        def __init__(self, *args):
            self._r, self._g, self._b, self._a = 16, 28, 48, 255
            if len(args) == 1 and isinstance(args[0], _Color):
                c = args[0]
                self._r, self._g, self._b, self._a = c._r, c._g, c._b, c._a
            elif len(args) == 1 and isinstance(args[0], str):
                h = args[0].lstrip("#")
                if len(h) == 6:
                    self._r, self._g, self._b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            elif len(args) >= 3:
                self._r, self._g, self._b = int(args[0]), int(args[1]), int(args[2])

        def red(self): return self._r
        def green(self): return self._g
        def blue(self): return self._b
        def setAlpha(self, a): self._a = int(a)

    class _Widget:
        def __init__(self, *_a):
            self._x, self._y, self._w, self._h = 0, 0, 274, 38
            self._vis = True
            self._txt = ""
            self._tip = ""
            self._min = (0, 0)
            self._sp = None
            self.clicked = _Sig()

        def __getattr__(self, _n):
            return lambda *_a, **_kw: None

        def setWindowFlags(self, *_a): pass
        def setAttribute(self, *_a): pass
        def setFixedSize(self, w, h): self._w, self._h = int(w), int(h)
        def setMinimumSize(self, w, h): self._min = (int(w), int(h))
        def setSizePolicy(self, h, v): self._sp = (h, v)
        def width(self): return self._w
        def height(self): return self._h
        def x(self): return self._x
        def y(self): return self._y
        def rect(self): return _RectF(0, 0, self._w, self._h)
        def geometry(self): return _RectF(self._x, self._y, self._w, self._h)
        def frameGeometry(self): return _RectF(self._x, self._y, self._w, self._h)
        def move(self, x, y): self._x, self._y = int(x), int(y)
        def show(self): self._vis = True
        def hide(self): self._vis = False
        def setVisible(self, v): self._vis = bool(v)
        def isVisible(self): return self._vis
        def setText(self, t): self._txt = str(t)
        def text(self): return self._txt
        def setToolTip(self, t): self._tip = str(t)
        def mapFromGlobal(self, p): return p
        def enterEvent(self, *_a): pass
        def leaveEvent(self, *_a): pass
        def update(self): pass

    class _Layout:
        SetNoConstraint = 0

        def __init__(self, *_a):
            self._constraint = None

        def setSizeConstraint(self, c):
            self._constraint = c

        def __getattr__(self, _n):
            return lambda *_a, **_kw: None

    class _SizePolicy:
        Expanding = 7
        Ignored = 13

    class _Stack(_Widget):
        def __init__(self, *_a):
            super().__init__()
            self._ws, self._idx = [], 0

        def addWidget(self, w): self._ws.append(w)
        def count(self): return len(self._ws)
        def setCurrentIndex(self, i): self._idx = int(i)
        def currentIndex(self): return self._idx

    class _List(_Widget):
        SingleSelection = 1

        def __init__(self, *_a):
            super().__init__()
            self._items = []
            self.itemClicked = _Sig()
            self.itemDoubleClicked = _Sig()
            self.customContextMenuRequested = _Sig()

        def clear(self): self._items.clear()
        def addItem(self, it): self._items.append(it)
        def count(self): return len(self._items)

    class _Spin(_Widget):
        def __init__(self, *_a):
            super().__init__()
            self._val = 10
            self._suf = ""

        def setRange(self, *_a): pass
        def setValue(self, v): self._val = v
        def value(self): return self._val
        def setSuffix(self, s): self._suf = str(s)
        def suffix(self): return self._suf

    class _LineEdit(_Widget):
        def __init__(self, *_a):
            super().__init__()
            self.returnPressed = _Sig()

        def setPlaceholderText(self, _s): pass
        def clear(self): self._txt = ""

    class _Dummy:
        def __init__(self, *_a, **_kw): pass
        def __getattr__(self, _n): return lambda *_a, **_kw: None

    class _Screen:
        def availableGeometry(self): return _RectF(0, 0, 1920, 1080)
        def geometry(self): return _RectF(0, 0, 1920, 1080)

    scr = _Screen()

    class _App:
        _cb = type("_CB", (), {"setText": lambda _s, _t: None})()
        @staticmethod
        def primaryScreen(): return scr
        @staticmethod
        def screenAt(_p): return scr
        @staticmethod
        def clipboard(): return _App._cb

    qt_core.Qt = _Qt
    qt_core.Signal = _Sig
    qt_core.QTimer = _Timer
    qt_core.QPoint = _Point
    qt_core.QRectF = _RectF
    qt_core.QMimeData = _Dummy
    qt_core.QUrl = type("_QUrl", (), {"fromLocalFile": staticmethod(lambda p: p), "__init__": lambda self, *_a: None})

    qt_gui.QColor = _Color
    qt_gui.QCursor = type("_Cursor", (), {"pos": staticmethod(lambda: _Point(100, 100))})
    qt_gui.QDesktopServices = type("_DS", (), {"openUrl": staticmethod(lambda *_a: True)})
    qt_gui.QDrag = _Dummy
    qt_gui.QPainter = type("_Painter", (_Dummy,), {"Antialiasing": 1})
    qt_gui.QPainterPath = _Dummy
    qt_gui.QFont = type("_Font", (_Dummy,), {"Bold": 75})
    qt_gui.QLinearGradient = _Dummy
    qt_gui.QPen = _Dummy
    qt_gui.QRadialGradient = _Dummy

    qt_widgets.QApplication = _App
    qt_widgets.QFileDialog = type("_FD", (), {"getOpenFileNames": staticmethod(lambda *_a: ([], ""))})
    qt_widgets.QFrame = _Widget
    qt_widgets.QHBoxLayout = _Layout
    qt_widgets.QVBoxLayout = _Layout
    if with_layout_constraints:
        qt_widgets.QLayout = _Layout
        qt_widgets.QSizePolicy = _SizePolicy
    qt_widgets.QLabel = _Widget
    qt_widgets.QLineEdit = _LineEdit
    qt_widgets.QListWidget = _List
    qt_widgets.QListWidgetItem = _Dummy
    qt_widgets.QMenu = _Dummy
    qt_widgets.QPushButton = _Widget
    qt_widgets.QSpinBox = _Spin
    qt_widgets.QStackedWidget = _Stack
    qt_widgets.QWidget = _Widget

    ps_mod.QtCore = qt_core
    ps_mod.QtGui = qt_gui
    ps_mod.QtWidgets = qt_widgets
    monkeypatch.setitem(sys.modules, "PySide6", ps_mod)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", qt_core)
    monkeypatch.setitem(sys.modules, "PySide6.QtGui", qt_gui)
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", qt_widgets)

    from noah.ui.island import create_island_widget
    return create_island_widget(), qt_gui


def test_island_collapse_hides_extra_row_before_resize_and_breaks_hover_loop(monkeypatch):
    """Островок скрывает _extra_row ДО setFixedSize, гасит hover-дребезг и доводит цвет без петли."""
    isl, qt_gui = _install_qt_stubs(monkeypatch, with_layout_constraints=True)
    assert isl.layout() is None or getattr(isl._extra_row, "_min", None) == (0, 0)
    assert isl._extra_row._sp == (7, 13)
    assert isl._tabs_stack._sp == (7, 13)

    events: list[tuple] = []
    orig_set_fixed = isl.setFixedSize
    orig_set_vis = isl._extra_row.setVisible

    def _rec_fixed(w, h):
        events.append(("setFixedSize", w, h, isl._extra_row.isVisible()))
        return orig_set_fixed(w, h)

    def _rec_vis(v):
        events.append(("extraVisible", bool(v)))
        return orig_set_vis(v)

    monkeypatch.setattr(isl, "setFixedSize", _rec_fixed)
    monkeypatch.setattr(isl._extra_row, "setVisible", _rec_vis)

    # Полностью раскрытое состояние
    isl._set_expanded(True)
    isl._anim_t = 1.0
    isl._extra_row.show()
    isl.setFixedSize(isl._EXPANDED_W, isl._target_expanded_h())
    events.clear()

    # Сворачивание: _extra_row должен быть скрыт ДО первого setFixedSize (и при _anim_t >= 0.35!)
    isl._set_expanded(False)
    isl._on_anim_step()
    assert isl._extra_row.isVisible() is False
    resize_calls = [e for e in events if e[0] == "setFixedSize"]
    assert resize_calls and all(e[3] is False for e in resize_calls)

    # Hover сразу после сворачивания блокируется cooldown 0.35 c
    isl.enterEvent(None)
    assert isl._expanded is False

    # Доводка цвета должна точно приравнять _cur_accent к целевому и остановить 50 Гц таймер
    isl._anim_t = 0.0
    isl._audio_bars_on = False
    isl._shimmer_on = False
    isl._proactive_beacon = False
    isl._privacy_mic = False
    isl._pet_enabled = False
    isl._accent = "#101C30"
    isl._cur_accent = qt_gui.QColor(18, 30, 50)
    isl._on_anim_step()
    assert (isl._cur_accent.red(), isl._cur_accent.green(), isl._cur_accent.blue()) == (16, 28, 48)
    assert isl._anim_timer.isActive() is False


def test_island_poll_system_hud_throttles_window_enum(monkeypatch):
    """_poll_system_hud опрашивает окна 1 раз в 3 с и сбрасывает fullscreen при выключенной опции."""
    isl, _ = _install_qt_stubs(monkeypatch, with_layout_constraints=False)
    calls = []
    wp_mod = types.ModuleType("noah.ui.window_perch")
    wp_mod.ScreenBounds = lambda *a: a
    wp_mod.enumerate_desktop_windows = lambda **kw: (calls.append(kw) or [])
    wp_mod.is_fullscreen_app_active = lambda *_a: False
    monkeypatch.setitem(sys.modules, "noah.ui.window_perch", wp_mod)

    isl.model.auto_hide_fullscreen = True
    isl._poll_system_hud()
    isl._poll_system_hud()
    isl._poll_system_hud()
    assert len(calls) == 1

    isl.model.set_fullscreen_active(True)
    isl.model.auto_hide_fullscreen = False
    isl._poll_system_hud()
    assert isl.model.fullscreen_suppressed is False
    assert len(calls) == 1


def test_panel_clip_debounce_and_lazy_telemetry():
    """Panel использует debounce + hasText() для буфера и не опрашивает GPU когда Островок свёрнут."""
    import ast

    from tests.panel_source import panel_implementation_source

    src = panel_implementation_source()
    assert "_clip_debounce" in src and "_flush_clip_event" in src

    tree = ast.parse(src)
    panel_cls = tree
    ns: dict = {}
    for fn_name in ("_on_clip", "_flush_clip_event"):
        fn_node = next(m for cls in panel_cls.body if isinstance(cls, ast.ClassDef) for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == fn_name)
        mod = ast.Module(body=[fn_node], type_ignores=[])
        ast.fix_missing_locations(mod)
        exec(compile(mod, "noah/ui/panel.py", "exec"), ns)

    bus_msgs = []
    clip_calls = []

    class _FakeMime:
        def __init__(self, has_txt: bool):
            self._has = has_txt

        def hasText(self):
            return self._has

    class _FakeClip:
        def __init__(self, has_txt: bool, text: str):
            self._mime = _FakeMime(has_txt)
            self._txt = text

        def mimeData(self):
            return self._mime

        def text(self):
            clip_calls.append(1)
            return self._txt

    class _FakeDeb:
        def __init__(self):
            self.starts = 0

        def start(self):
            self.starts += 1

    fake = types.SimpleNamespace(
        cfg={"ui": {"clip_history": True}},
        _clip_last="",
        _clip=_FakeClip(False, "secret"),
        _clip_debounce=_FakeDeb(),
        bus=types.SimpleNamespace(send=lambda m: bus_msgs.append(m)),
        island=None,
    )
    fake._flush_clip_event = lambda: ns["_flush_clip_event"](fake)

    # 1. На сигнале _on_clip только взводит debounce и не читает _clip.text() синхронно
    ns["_on_clip"](fake)
    assert fake._clip_debounce.starts == 1
    assert clip_calls == []

    # 2. Когда mimeData не содержит текста (картинка/файл), text() вообще не вызывается
    ns["_flush_clip_event"](fake)
    assert clip_calls == []
    assert bus_msgs == []

    # 3. При наличии текста _flush_clip_event считывает и отправляет событие в шину
    fake._clip = _FakeClip(True, "hello clip")
    ns["_flush_clip_event"](fake)
    assert clip_calls == [1]
    assert bus_msgs == [{"type": "clip.copied", "text": "hello clip"}]

    # 4. _update_sensors не дёргает get_telemetry_sampler() пока Островок свёрнут
    upd_node = next(m for cls in panel_cls.body if isinstance(cls, ast.ClassDef) for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == "_update_sensors")
    upd_src = ast.get_source_segment(src, upd_node) or ""
    assert 'getattr(self.island, "_expanded", False)' in upd_src
    assert 'active_tab' in upd_src


def test_avatar_and_web3d_idle_rates():
    """Avatar опрашивает курсор реже (>=80 мс, порог >=6 px), а Web3D не уходит в 60 FPS от pointer."""
    av_src = Path("noah/ui/avatar.py").read_text(encoding="utf-8")
    js_src = Path("noah/ui/web3d/scene.js").read_text(encoding="utf-8")

    assert "_cursor_timer.start(90)" in av_src
    assert "_cursor_timer.start(33)" not in av_src
    assert "abs(gx - last[0]) < 6" in av_src

    sp_idx = js_src.index("setPointer(nx, ny)")
    sp_end = js_src.index("setMoving(", sp_idx)
    assert "_markActive()" not in js_src[sp_idx:sp_end]

    t_idx = js_src.index("function _targetIdleFrameMs")
    t_end = js_src.index("function animate", t_idx)
    idle_fn = js_src[t_idx:t_end]
    assert "activeMode = state.speaking" in idle_fn
    assert "(nowS < state.pointerUntil) ? 31 : 45" in idle_fn


def test_fileindex_excludes_windows_system_dirs_and_throttles(tmp_path):
    """FileIndex пропускает системные/кэш каталоги ОС и ограничивает FTS5-чтение."""
    from noah.fileindex import FileIndex, SCAN_PAUSE_S, DEFAULT_MAX_FILES, DEFAULT_DEPTH

    assert DEFAULT_MAX_FILES == 0
    assert DEFAULT_DEPTH >= 16
    assert SCAN_PAUSE_S >= 0.08

    fi = FileIndex(tmp_path / "idx.db", cfg={})
    for bad_dir in (
        "Windows", "ProgramData", "AppData", "Program Files", "Program Files (x86)",
        "Temp", "Cache", "node_modules", ".venv", "site-packages", "steamapps",
    ):
        assert fi._excluded(bad_dir, is_dir=True) is True
    assert fi._excluded("Documents", is_dir=True) is False

    big_txt = tmp_path / "big.txt"
    big_txt.write_text("x" * 70000, encoding="utf-8")
    assert fi._read_snippet_for_fts(str(big_txt), ".txt", big_txt.stat().st_size) == ""

    log_f = tmp_path / "app.log"
    log_f.write_text("error line", encoding="utf-8")
    assert fi._read_snippet_for_fts(str(log_f), ".log", log_f.stat().st_size) == ""

    small_txt = tmp_path / "note.txt"
    small_txt.write_text("Привет Ёлка", encoding="utf-8")
    assert "Елка" in fi._read_snippet_for_fts(str(small_txt), ".txt", small_txt.stat().st_size)
    fi.close()


def test_ort_allow_spinning_off_and_wake_resample_fast_path():
    """ORT во всех движках отключает allow_spinning, а WakeListener._resample имеет быстрый шаг."""
    import numpy as np
    from noah.wake import WakeListener

    for path_str in ("noah/stt_gigaam.py", "noah/_blue_shim.py", "noah/voice_engine.py"):
        src = Path(path_str).read_text(encoding="utf-8")
        assert "session.intra_op.allow_spinning" in src
        assert "session.inter_op.allow_spinning" in src

    wl = WakeListener.__new__(WakeListener)
    a48 = np.arange(480, dtype=np.float32)
    out48 = wl._resample(a48, 48000, 16000)
    assert len(out48) == 160
    assert float(out48[1]) == 3.0

    a44 = np.linspace(0.0, 1.0, 441, dtype=np.float32)
    out44 = wl._resample(a44, 44100, 16000)
    assert len(out44) == 160
    assert (44100, 16000, 441) in wl._resample_cache


def test_llama_server_no_warmup_low_priority_and_cloud_first_defer(tmp_path, monkeypatch):
    """llama-server ставит --no-warmup/BELOW_NORMAL и не прогревает тяжёлые/cloud_first конфиги на старте."""
    import subprocess
    from noah import llama_server as ls

    monkeypatch.setattr(ls, "find_server_binary", lambda: Path("/tmp/fake-llama"))
    monkeypatch.setattr(ls, "_server_help", lambda _p: "--no-webui --no-warmup --flash-attn")
    captured = {}

    def _fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        captured["kw"] = kw
        return object()

    monkeypatch.setattr(ls.subprocess, "Popen", _fake_popen)
    monkeypatch.setattr(ls.sys, "platform", "win32")
    monkeypatch.setattr(ls.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(ls.subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000, raising=False)
    ls._spawn(Path("/tmp/model.gguf"), 8080, "127.0.0.1", 4096)
    assert "--no-warmup" in captured["cmd"]
    assert captured["kw"]["creationflags"] & 0x00004000
    assert captured["kw"]["creationflags"] & subprocess.CREATE_NO_WINDOW

    heavy = tmp_path / "heavy.gguf"
    heavy.write_bytes(b"0" * 1024)
    # Имитируем гибрид или нехватку RAM
    assert ls.should_warmup_on_start(heavy, {"mode": "hybrid"}, {}) is False
    assert ls.should_warmup_on_start(heavy, {"mode": "cpu"}, {}) is False
    assert ls.should_warmup_on_start(heavy, {"mode": "gpu"}, {"warmup_on_start": False}) is False
    assert ls.should_warmup_on_start(heavy, {"mode": "gpu"}, {"warmup_on_start": True}) is True

    service_src = Path("noah/core_service_runtime.py").read_text(encoding="utf-8")
    assert 'route_mode=cloud_first' in service_src
    assert 'os.environ.get("PYTEST_CURRENT_TEST")' in service_src

    tasks_src = Path("noah/tasks.py").read_text(encoding="utf-8")
    assert "30.0" in tasks_src
    assert not os.environ.get("_NEVER_TRUE")
