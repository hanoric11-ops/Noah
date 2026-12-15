"""Тесты апгрейда «Островок Ноя Studio» и новых утилит Ноя (100% clean-room)."""
from __future__ import annotations

import ast
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_timer_manager_multi_timers_and_stopwatch():
    from noah.island_tools import TimerManager

    mgr = TimerManager()
    t1 = mgr.start_timer(minutes=5, label="Чай", now=100.0, timer_id="t1")
    t2 = mgr.start_timer(minutes=15, label="Созвон", now=100.0, timer_id="t2")
    assert t1["remaining_sec"] == 300
    assert t2["remaining_sec"] == 900

    # Пауза и возобновление t1
    p1 = mgr.pause_timer("t1", now=160.0)
    assert p1 is not None and p1["paused"] is True and p1["remaining_sec"] == 240
    active, fin = mgr.snapshot(now=220.0)
    assert fin == []
    assert len(active) == 2

    r1 = mgr.resume_timer("t1", now=220.0)
    assert r1 is not None and r1["paused"] is False

    # Завершение t1, пока t2 ещё идёт
    active2, fin2 = mgr.snapshot(now=500.0)
    assert len(fin2) == 1 and fin2[0]["id"] == "t1" and fin2[0]["finished"] is True
    assert len(active2) == 1 and active2[0]["id"] == "t2"

    # Секундомер + круги
    sw0 = mgr.start_stopwatch(now=1000.0)
    assert sw0["running"] is True
    sw1 = mgr.lap_stopwatch(now=1042.0)
    assert sw1["elapsed_sec"] == 42.0 and len(sw1["laps"]) == 1
    sw2 = mgr.pause_stopwatch(now=1050.0)
    assert sw2["running"] is False and sw2["elapsed_sec"] == 50.0
    sw3 = mgr.reset_stopwatch()
    assert sw3["elapsed_sec"] == 0.0 and sw3["laps"] == []


def test_keep_awake_controller_and_telemetry_and_color():
    from noah.island_tools import (
        KeepAwakeController,
        TelemetrySampler,
        detect_meeting_url,
        format_color_info,
    )

    ka = KeepAwakeController(spawn_inhibit_process=False)
    assert ka.status(now=10.0)["enabled"] is False

    s1 = ka.enable(duration_min=30, keep_display=True, now=100.0)
    assert s1["enabled"] is True
    assert s1["remaining_sec"] == 1800

    s_mid = ka.status(now=1000.0)
    assert s_mid["enabled"] is True and s_mid["remaining_sec"] == 900

    # По истечении таймера автоотключается
    s_exp = ka.status(now=2000.0)
    assert s_exp["enabled"] is False

    # Telemetry sparkline ring buffer
    ts = TelemetrySampler(max_points=4)
    for i in range(6):
        snap = ts.push_values(cpu_pct=10 + i * 10, ram_pct=40 + i, gpu_util_pct=20 + i, net_rx_kbps=12.5, net_tx_kbps=3.2)
    assert len(snap["cpu_history"]) == 4
    assert snap["cpu_history"] == [30.0, 40.0, 50.0, 60.0]
    assert snap["net_rx_kbps"] == 12.5

    live = ts.sample(include_gpu=False)
    assert "cpu_history" in live and "ram_history" in live

    # Meeting link detector
    assert detect_meeting_url("Созвон в 15:00 https://meet.google.com/abc-defg-hij!") == "https://meet.google.com/abc-defg-hij"
    assert detect_meeting_url("Зум: https://us05web.zoom.us/j/123456789?pwd=abc.") == "https://us05web.zoom.us/j/123456789?pwd=abc"
    assert detect_meeting_url("Телемост https://telemost.yandex.ru/j/998877") == "https://telemost.yandex.ru/j/998877"
    assert detect_meeting_url("Обычный сайт https://example.com/news") == ""

    # Color formatter
    col = format_color_info(56, 189, 248)
    assert col["hex"] == "#38BDF8"
    assert col["rgb"] == "rgb(56, 189, 248)"
    assert col["hsl"].startswith("hsl(")


def test_island_model_studio_tabs_pin_timers_meeting_clipboard_and_mixer():
    from noah.ui.island import IslandModel

    m = IslandModel()
    assert m.active_tab == "home"
    assert m.cycle_tab(1) == "shelf"
    assert m.cycle_tab(1) == "timers"
    assert m.cycle_tab(-1) == "shelf"
    assert m.set_active_tab("stats") == "stats"
    assert m.set_active_tab("unknown_tab") == "stats"

    m.set_pinned(True)
    m.set_minimal_mode(True)
    m.set_screen_mode("cursor")
    m.set_keep_awake(True, "30:00")
    m.set_privacy_indicators(mic=True, cam=False)
    m.set_telemetry({"cpu_pct": 22.0, "ram_pct": 54.0, "battery_pct": 14, "battery_plugged": False})
    m.set_audio_sessions([{"id": 1, "name": "Firefox", "volume_pct": 60, "muted": False}])
    m.set_clipboard_items([{"id": 1, "text": "первый фрагмент"}])
    m.prepend_clipboard_text("второй фрагмент")
    assert len(m.clipboard_items) == 2
    assert m.clipboard_items[0]["text"] == "второй фрагмент"

    # Meeting reminder surface
    m.set_reminders([{"id": 5, "text": "Дейли https://meet.google.com/abc-defg-hij", "due_ts": 1000.0}])
    d_rem = m.compute_display(now=100.0)
    assert d_rem["mode"] == "reminder"
    assert d_rem["meeting_url"] == "https://meet.google.com/abc-defg-hij"
    assert d_rem["badge"] == "📹"
    assert "☕" in d_rem["right_wing"]
    assert "🪫 14%" in d_rem["right_wing"]
    assert d_rem["privacy_mic"] is True
    assert d_rem["pinned"] is True
    assert d_rem["minimal_mode"] is True

    # Named timer beats media & idle when pomodoro is off
    m.set_media({"playing": True, "title": "Nightcall", "artist": "Kavinsky", "position_sec": 60, "duration_sec": 240})
    tm = m.start_timer(minutes=10, label="Чай", now=100.0)
    d_tmr = m.compute_display(now=220.0)
    assert d_tmr["mode"] == "timer"
    assert "08:00" in d_tmr["title"]
    assert d_tmr["media_progress"] == pytest.approx(0.25, rel=0.01)

    # When timer finishes, alert fires
    d_fin = m.compute_display(now=800.0)
    assert d_fin["mode"] == "alert"
    assert "Чай" in d_fin["subtitle"]
    m.clear_alert()
    assert m.compute_display(now=805.0)["mode"] == "media"
    assert tm["id"]


def test_core_home_action_studio_endpoints(tmp_path, monkeypatch):
    from noah.cliplog import ClipStore
    from noah.core import NoahCore, _process_bus_message
    from noah import island_tools as itools
    from noah import remote

    share_dir = tmp_path / "share"
    share_dir.mkdir(parents=True)
    monkeypatch.setattr(remote, "_share_dir", lambda: share_dir)
    monkeypatch.setattr(itools, "_KEEP_AWAKE_SINGLETON", itools.KeepAwakeController(spawn_inhibit_process=False))

    cpath = tmp_path / "cliplog.db"
    cs = ClipStore(str(cpath))
    cs.add("фрагмент из тестов")
    cs.close()

    f1 = tmp_path / "doc1.txt"
    f1.write_text("hello", encoding="utf-8")

    fake_core = object.__new__(NoahCore)
    fake_core._profile = "default"
    fake_core._config = {}
    fake_core._reminders = None
    fake_core._home_widgets_dir = tmp_path / "hw"
    fake_core._cliplog_path = cpath

    sent = []

    class _Bus:
        def send(self, m):
            sent.append(m)

    bus = _Bus()

    # Keep Awake
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "keep_awake", "enabled": True, "duration_min": 45})
    assert sent[-1]["type"] == "home.widgets" and sent[-1]["enabled"] is True

    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "keep_awake", "enabled": False})
    assert sent[-1]["enabled"] is False

    # Telemetry sample
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "telemetry_sample", "include_gpu": False})
    assert sent[-1]["ok"] is True and isinstance(sent[-1]["telemetry"], dict)

    # Clipboard list + copy
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "clipboard_list"})
    assert len(sent[-1]["clipboard_items"]) == 1
    assert sent[-1]["clipboard_items"][0]["text"] == "фрагмент из тестов"

    with patch("noah.actions.clip._clipboard_write", return_value="OK"):
        _process_bus_message(fake_core, bus, {"type": "home.action", "action": "clipboard_copy", "text": "скопировано"})
        assert sent[-1]["ok"] is True and sent[-1]["hud"]["badge"] == "📋"

    # Shelf add & single item remove
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "shelf_add", "paths": [str(f1)]})
    assert len(sent[-1]["shelf"]) == 1
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "shelf_remove", "name": "doc1.txt"})
    assert sent[-1]["ok"] is True and sent[-1]["shelf"] == []

    # Timers via bus
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "timer_start", "minutes": 5, "label": "Чай"})
    assert sent[-1]["ok"] is True and len(sent[-1]["timers"]) == 1
    tid = sent[-1]["timers"][0]["id"]
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "timer_toggle", "id": tid})
    assert sent[-1]["timers"][0]["paused"] is True
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "timer_delete", "id": tid})
    assert sent[-1]["timers"] == []

    # Park current context
    _process_bus_message(fake_core, bus, {"type": "home.action", "action": "park_current", "title": "Работа над Островком"})
    assert sent[-1]["ok"] is True and sent[-1]["hud"]["badge"] == "📌"


def test_registry_offline_and_palette_clean_room_upgrade(monkeypatch):
    from noah.actions import REGISTRY
    from noah import island_tools as itools
    from noah.offline_commands import match_and_execute_offline
    from noah.quick_palette import search_palette_commands

    assert "keep_awake" in REGISTRY and REGISTRY["keep_awake"].risk == "safe"
    assert "island_timer" in REGISTRY and REGISTRY["island_timer"].risk == "safe"

    monkeypatch.setattr(itools, "_KEEP_AWAKE_SINGLETON", itools.KeepAwakeController(spawn_inhibit_process=False))
    assert "включён" in REGISTRY["keep_awake"].func(action="on", duration_min=15).lower() or "активен" in REGISTRY["keep_awake"].func(action="status").lower()
    assert "выключен" in REGISTRY["keep_awake"].func(action="off").lower()

    st_tmr = REGISTRY["island_timer"].func(action="start", minutes=10, label="Билд")
    assert "Билд" in st_tmr
    assert "Билд" in REGISTRY["island_timer"].func(action="list")
    assert "Очищено" in REGISTRY["island_timer"].func(action="clear")

    # Оффлайн-команды
    r_ka = match_and_execute_offline("не спи")
    assert r_ka is not None and r_ka.action == "offline_keep_awake_on"
    r_ka_off = match_and_execute_offline("выключи кофе")
    assert r_ka_off is not None and r_ka_off.action == "offline_keep_awake_off"
    r_tm = match_and_execute_offline("поставь таймер на 12 минут")
    assert r_tm is not None and r_tm.action == "offline_timer_start"

    # Командная палитра
    ids_pin = [c["id"] for c in search_palette_commands("закрепить")]
    assert "island.pin" in ids_pin
    ids_col = [c["id"] for c in search_palette_commands("пипетка")]
    assert "tools.color_picker" in ids_col
    ids_ka = [c["id"] for c in search_palette_commands("не спать")]
    assert "system.keep_awake" in ids_ka


def test_clean_room_no_third_party_island_license_and_panel_crlf():
    # Ни в новых/обновлённых модулях нет чужих лицензий или зависимостей от сторонних проектов Островка
    for rel in ("noah/island_tools.py", "noah/ui/island.py"):
        txt = (ROOT / rel).read_text(encoding="utf-8")
        for forbidden in ("GPL", "boring.notch", "AtollRPC", "atoll-js", "AtollExtensionKit"):
            assert forbidden not in txt, f"Найден маркер {forbidden} в {rel}"

    # panel.py сохраняет строгий CRLF и все новые подключения сигналов
    raw = (ROOT / "noah/ui/panel.py").read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0
    from tests.panel_source import panel_implementation_source
    panel_txt = panel_implementation_source()
    for marker in (
        "cb_island_minimal",
        "cb_island_fs_hide",
        "cmb_island_screen",
        "keep_awake_toggled",
        "clipboard_copy_requested",
        "app_mixer_refresh_requested",
        "color_pick_requested",
        "_island_pick_color",
    ):
        assert marker in panel_txt

    # Нет неиспользуемых или невалидных JSON/синтаксисов
    ast.parse((ROOT / "noah/island_tools.py").read_text(encoding="utf-8"))
    ast.parse((ROOT / "noah/ui/island.py").read_text(encoding="utf-8"))


def test_island_widget_studio_qt(monkeypatch, tmp_path):
    try:
        from PySide6 import QtWidgets as qt_widgets
    except ImportError as exc:
        pytest.skip(f"PySide6 QtWidgets недоступен без системного libGL: {exc}")

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    assert app is not None

    from noah.ui.island import create_island_widget

    isl = create_island_widget()
    try:
        # 5 вкладок + переключение
        assert isl._tabs_stack.count() == 5
        isl.set_active_tab("shelf")
        assert isl._tabs_stack.currentIndex() == 1
        isl.set_active_tab("timers")
        assert isl._tabs_stack.currentIndex() == 2
        isl.set_active_tab("stats")
        assert isl._tabs_stack.currentIndex() == 3
        isl.set_active_tab("clipboard")
        assert isl._tabs_stack.currentIndex() == 4

        # Полка + таймер + микшер + буфер + телеметрия
        f1 = tmp_path / "sample.txt"
        f1.write_text("demo", encoding="utf-8")
        isl.model.add_shelf_files([str(f1)])
        isl.model.start_timer(minutes=5, label="Тест")
        isl.model.set_telemetry({"cpu_pct": 33.0, "ram_pct": 55.0, "cpu_history": [20.0, 33.0], "ram_history": [50.0, 55.0]})
        isl.model.set_audio_sessions([{"name": "VLC", "volume_pct": 80, "muted": False}])
        isl.model.set_clipboard_items([{"text": "hello clipboard"}])
        isl.model.set_keep_awake(True, "30:00")
        isl.refresh_display()

        assert isl._shelf_list.count() == 1
        assert isl._timers_list.count() == 1
        assert isl._mixer_list.count() == 1
        assert isl._clip_list.count() == 1

        # Pin и Minimal mode
        isl._toggle_pin()
        assert isl.model.pinned is True
        isl._toggle_pin()
        assert isl.model.pinned is False
        isl.model.set_minimal_mode(True)
        isl.refresh_display()
        assert isl.width() == isl._MINIMAL_W
    finally:
        isl.close()


def test_island_widget_studio_with_qt_stub(tmp_path):
    """Прогоняет create_island_widget() и все новые хендлеры под Qt-заглушкой (даже без libGL)."""
    import sys
    import types

    saved = {k: sys.modules.get(k) for k in ("PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets")}
    try:
        ps_mod = types.ModuleType("PySide6")
        qt_core = types.ModuleType("PySide6.QtCore")
        qt_gui = types.ModuleType("PySide6.QtGui")
        qt_widgets = types.ModuleType("PySide6.QtWidgets")

        class _Qt:
            FramelessWindowHint = 1
            WindowStaysOnTopHint = 2
            Tool = 4
            WindowDoesNotAcceptFocus = 8
            WA_TranslucentBackground = 10
            WA_ShowWithoutActivating = 11
            AlignCenter = 12
            PointingHandCursor = 13
            NoPen = 0
            NoBrush = 0
            SolidLine = 1
            RoundCap = 2
            DotLine = 3
            UserRole = 32
            NoItemFlags = 0
            CustomContextMenu = 14
            CopyAction = 1
            ControlModifier = 0x04000000
            ShiftModifier = 0x02000000
            LeftButton = 1

        class _Sig:
            def __init__(self, *_a):
                self._cbs = []
            def connect(self, fn):
                self._cbs.append(fn)
            def emit(self, *a):
                for fn in list(self._cbs):
                    fn(*a)

        class _Point:
            def __init__(self, x=0, y=0):
                self._x, self._y = x, y
            def x(self): return self._x
            def y(self): return self._y
            def __sub__(self, other): return _Point(self._x - other.x(), self._y - other.y())

        class _RectF:
            def __init__(self, *a):
                if len(a) == 1 and isinstance(a[0], _RectF):
                    self._x, self._y, self._w, self._h = a[0]._x, a[0]._y, a[0]._w, a[0]._h
                elif len(a) == 4:
                    self._x, self._y, self._w, self._h = a
                else:
                    self._x, self._y, self._w, self._h = 0.0, 0.0, 274.0, 38.0
            def adjusted(self, dx1, dy1, dx2, dy2):
                return _RectF(self._x + dx1, self._y + dy1, self._w + dx2 - dx1, self._h + dy2 - dy1)
            def left(self): return self._x
            def x(self): return self._x
            def y(self): return self._y
            def right(self): return self._x + self._w
            def top(self): return self._y
            def bottom(self): return self._y + self._h
            def width(self): return self._w
            def height(self): return self._h
            def topLeft(self): return _Point(self._x, self._y)
            def bottomLeft(self): return _Point(self._x, self._y + self._h)
            def center(self): return _Point(self._x + self._w / 2, self._y + self._h / 2)
            def contains(self, *_a): return True

        class _Timer:
            def __init__(self, *_a):
                self.timeout = _Sig()
                self._act = False
            def setSingleShot(self, *_a): pass
            def setInterval(self, *_a): pass
            def start(self, *_a): self._act = True
            def stop(self): self._act = False
            def isActive(self): return self._act

        class _Color:
            def __init__(self, *a):
                self._r, self._g, self._b, self._a = 56, 189, 248, 255
                self._name = str(a[0]) if a and isinstance(a[0], str) else "#38BDF8"
            def red(self): return self._r
            def green(self): return self._g
            def blue(self): return self._b
            def name(self): return self._name
            def setAlpha(self, v): self._a = v

        class _Widget:
            def __init__(self, *_a):
                self._w, self._h = 274, 38
                self._vis = True
                self.clicked = _Sig()
                self.customContextMenuRequested = _Sig()
                self.itemClicked = _Sig()
                self.itemDoubleClicked = _Sig()
            def setWindowTitle(self, *_a): pass
            def setWindowFlags(self, *_a): pass
            def setAttribute(self, *_a): pass
            def setMouseTracking(self, *_a): pass
            def setAcceptDrops(self, *_a): pass
            def setFixedSize(self, w, h): self._w, self._h = w, h
            def setFixedHeight(self, h): self._h = h
            def setFixedWidth(self, w): self._w = w
            def width(self): return self._w
            def height(self): return self._h
            def rect(self): return _RectF(0, 0, self._w, self._h)
            def geometry(self): return _RectF(0, 0, self._w, self._h)
            def frameGeometry(self): return _RectF(0, 0, self._w, self._h)
            def setStyleSheet(self, *_a): pass
            def setFont(self, *_a): pass
            def setAlignment(self, *_a): pass
            def setCursor(self, *_a): pass
            def setToolTip(self, *_a): pass
            def setToolTipDuration(self, *_a): pass
            def setText(self, txt): self._txt = txt
            def text(self): return getattr(self, "_txt", "")
            def setWordWrap(self, *_a): pass
            def setVisible(self, v): self._vis = bool(v)
            def isVisible(self): return self._vis
            def show(self): self._vis = True
            def hide(self): self._vis = False
            def move(self, *_a): pass
            def update(self): pass
            def close(self): pass
            def mapFromGlobal(self, p): return p
            def mapToGlobal(self, p): return p
            def findChildren(self, *_a): return []
            def enterEvent(self, *_a): pass
            def leaveEvent(self, *_a): pass
            def paintEvent(self, *_a): pass

        class _Layout:
            def __init__(self, *_a): pass
            def setContentsMargins(self, *_a): pass
            def setSpacing(self, *_a): pass
            def addWidget(self, *_a): pass
            def addLayout(self, *_a): pass
            def addStretch(self, *_a): pass

        class _Stack(_Widget):
            def __init__(self, *_a):
                super().__init__()
                self._pages = []
                self._idx = 0
            def addWidget(self, w): self._pages.append(w)
            def count(self): return len(self._pages)
            def setCurrentIndex(self, i): self._idx = i
            def currentIndex(self): return self._idx

        class _ListItem:
            def __init__(self, txt=""):
                self._txt = txt
                self._data = {}
            def setData(self, role, val): self._data[role] = val
            def data(self, role): return self._data.get(role)
            def setFlags(self, *_a): pass
            def setToolTip(self, *_a): pass

        class _List(_Widget):
            SingleSelection = 1
            def __init__(self, *_a):
                super().__init__()
                self._items = []
            def setDragEnabled(self, *_a): pass
            def setSelectionMode(self, *_a): pass
            def setContextMenuPolicy(self, *_a): pass
            def clear(self): self._items.clear()
            def addItem(self, it): self._items.append(it)
            def count(self): return len(self._items)
            def item(self, i): return self._items[i]
            def currentItem(self): return self._items[0] if self._items else None

        class _Spin(_Widget):
            def __init__(self, *_a):
                super().__init__()
                self._val = 10
            def setRange(self, *_a): pass
            def setValue(self, v): self._val = v
            def value(self): return self._val
            def setSuffix(self, *_a): pass

        class _LineEdit(_Widget):
            def setPlaceholderText(self, *_a): pass
            def clear(self): self._txt = ""

        class _Dummy:
            def __init__(self, *_a, **_kw): pass
            def __getattr__(self, _n): return lambda *_a, **_kw: None

        class _Screen:
            def availableGeometry(self): return _RectF(0, 0, 1920, 1080)
            def geometry(self): return _RectF(0, 0, 1920, 1080)

        class _App:
            _cb = type("_CB", (), {"setText": lambda _s, _t: None})()
            @staticmethod
            def primaryScreen(): return _Screen()
            @staticmethod
            def screenAt(_p): return _Screen()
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
        class _Painter(_Dummy):
            Antialiasing = 1

        class _Font(_Dummy):
            Bold = 75

        qt_gui.QPainter = _Painter
        qt_gui.QPainterPath = _Dummy
        qt_gui.QFont = _Font
        qt_gui.QLinearGradient = _Dummy
        qt_gui.QPen = _Dummy
        qt_gui.QRadialGradient = _Dummy

        qt_widgets.QApplication = _App
        qt_widgets.QFileDialog = type("_FD", (), {"getOpenFileNames": staticmethod(lambda *_a: ([], ""))})
        qt_widgets.QFrame = _Widget
        qt_widgets.QHBoxLayout = _Layout
        qt_widgets.QVBoxLayout = _Layout
        qt_widgets.QLabel = _Widget
        qt_widgets.QLineEdit = _LineEdit
        qt_widgets.QListWidget = _List
        qt_widgets.QListWidgetItem = _ListItem
        qt_widgets.QMenu = _Dummy
        qt_widgets.QPushButton = _Widget
        qt_widgets.QSpinBox = _Spin
        qt_widgets.QStackedWidget = _Stack
        qt_widgets.QWidget = _Widget

        ps_mod.QtCore = qt_core
        ps_mod.QtGui = qt_gui
        ps_mod.QtWidgets = qt_widgets

        sys.modules["PySide6"] = ps_mod
        sys.modules["PySide6.QtCore"] = qt_core
        sys.modules["PySide6.QtGui"] = qt_gui
        sys.modules["PySide6.QtWidgets"] = qt_widgets

        from noah.ui.island import create_island_widget

        isl = create_island_widget()
        assert isl._tabs_stack.count() == 5

        f1 = tmp_path / "demo.txt"
        f1.write_text("demo", encoding="utf-8")
        isl.model.add_shelf_files([str(f1)])
        isl.model.start_timer(minutes=10, label="Сборка")
        isl.model.set_telemetry({"cpu_pct": 25.0, "ram_pct": 48.0, "cpu_history": [20.0, 25.0], "ram_history": [45.0, 48.0]})
        isl.model.set_audio_sessions([{"name": "Firefox", "volume_pct": 70, "muted": False}])
        isl.model.set_clipboard_items([{"text": "copied text"}])

        for tab in ("shelf", "timers", "stats", "clipboard", "home"):
            isl.set_active_tab(tab)

        isl._toggle_pin()
        assert isl.model.pinned is True
        isl._start_quick_timer(5, "Чай")
        isl._toggle_stopwatch()
        assert isl.model.stopwatch_snapshot()["running"] is True
        isl._reset_stopwatch()
        isl._copy_clicked_clip(isl._clip_list.item(0))
        isl._step_mixer_app_down(isl._mixer_list.item(0))
        isl._toggle_mixer_app_mute(isl._mixer_list.item(0))
        isl._on_anim_step()
        isl._on_keep_awake_clicked()

        # Упражняем paintEvent, wheelEvent (обычный и Ctrl+wheel), hover и meeting join
        ev_wheel_vol = type(
            "_WE", (),
            {
                "modifiers": lambda _s: 0,
                "angleDelta": lambda _s: _Point(0, 120),
                "position": lambda _s: _Point(20, 10),
                "accept": lambda _s: None,
            },
        )()
        ev_wheel_down = type(
            "_WED", (),
            {
                "modifiers": lambda _s: 0,
                "angleDelta": lambda _s: _Point(0, -120),
                "position": lambda _s: _Point(20, 10),
                "accept": lambda _s: None,
            },
        )()
        ev_wheel_tab = type(
            "_WET", (),
            {
                "modifiers": lambda _s: _Qt.ControlModifier,
                "angleDelta": lambda _s: _Point(0, -120),
                "position": lambda _s: _Point(20, 10),
                "accept": lambda _s: None,
            },
        )()
        vol_events = []
        isl.volume_step_requested.connect(lambda d: vol_events.append(d))
        isl.wheelEvent(ev_wheel_vol)
        isl.wheelEvent(ev_wheel_down)
        assert vol_events == [5, -5]
        isl._expanded = True
        isl.wheelEvent(ev_wheel_tab)
        assert isl.model.active_tab != "home"
        isl.paintEvent(None)
        isl._sparkline.paintEvent(None)
        isl.enterEvent(None)
        isl.leaveEvent(None)
        isl.close()
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

