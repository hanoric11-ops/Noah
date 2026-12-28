"""Глубокий аудит, стресс-тестирование и сквозная проверка Островка Ноя.

Покрывает все выявленные баги и граничные случаи:
- IslandModel / island_tools / actions: защита от NaN/Inf/не-чисел, многопоточность,
  сохранение путей Полки, sync_timers без дублирования, tool_name, 7-язычный i18n.
- Qt-stub _NoahIslandWidget & _TeachSpotlightOverlay: 0% в микшере, Микро-Ной при
  waiting_confirm/confirm_pending, открепление через mouseReleaseEvent -> settings_changed,
  timer_action_requested, телеметрия в _poll_system_hud, мультимониторное смещение Teach Me.
- Контракты panel.py и core.py + сквозной прогон на живом ядре (shelf path vs PWA,
  синхронизация таймеров с id, единый get_teach_engine, chat.status acting+tool_name
  и авто-пуш home.widgets/teach.state из _do_chat).
"""
from __future__ import annotations

import ast
import json
import math
import socket
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_island_tools_stress_nan_bad_inputs_and_concurrency():
    from noah.actions.system import island_timer, keep_awake
    from noah.island_tools import (
        KeepAwakeController,
        TelemetrySampler,
        TimerManager,
        pick_screen_color,
    )

    mgr = TimerManager()
    # Граничные и некорректные значения не должны приводить к падениям
    t_nan = mgr.start_timer(minutes=float("nan"), label="   \n  ")
    assert t_nan["duration_sec"] == 60 and t_nan["label"] == "Таймер"

    t_inf = mgr.start_timer(minutes=float("inf"), label="Инф")
    assert 1 <= t_inf["duration_sec"] <= 24 * 3600

    t_bad = mgr.start_timer(minutes="invalid_str", seconds="bad_sec", label="Bad")  # type: ignore[arg-type]
    assert t_bad["duration_sec"] == 60

    t_custom = mgr.start_timer(minutes=5, label="Один", timer_id="tmr_fixed_1")
    t_custom_2 = mgr.start_timer(minutes=10, label="Два", timer_id="tmr_fixed_1")
    assert t_custom["id"] == "tmr_fixed_1" and t_custom_2["id"] == "tmr_fixed_1"
    active, _ = mgr.snapshot()
    assert sum(1 for x in active if x["id"] == "tmr_fixed_1") == 1

    # sync_from_snapshot не плодит дубликаты и корректно фильтрует мусор
    synced = mgr.sync_from_snapshot([
        {"id": "tmr_sync_a", "label": "Чай", "duration_sec": 300, "remaining_sec": 120, "paused": False},
        {"id": "tmr_sync_a", "label": "Дубль", "duration_sec": 300, "remaining_sec": 100, "paused": False},
        {"id": "tmr_sync_bad", "label": "Bad", "duration_sec": "bad", "remaining_sec": "nope"},
        {"id": "", "label": "NoId", "duration_sec": 60, "remaining_sec": 60},
    ])
    assert len(synced) == 1 and synced[0]["id"] == "tmr_sync_a"

    # Невалидные координаты в пипетке
    c_bad = pick_screen_color(x="not_int", y=None)  # type: ignore[arg-type]
    assert c_bad["ok"] is False

    # KeepAwake с невалидной длительностью
    ka = KeepAwakeController(spawn_inhibit_process=False)
    st = ka.enable(duration_min="bad")  # type: ignore[arg-type]
    assert st["ok"] is True and st["enabled"] is True and st["duration_min"] == 0
    st_nan = ka.enable(duration_min=float("nan"))  # type: ignore[arg-type]
    assert st_nan["duration_min"] == 0
    ka.disable()

    # TelemetrySampler с NaN/Inf не пропускает NaN в истории
    ts = TelemetrySampler(max_points=8)
    snap = ts.push_values(
        cpu_pct=float("nan"),
        ram_pct=float("inf"),
        gpu_util_pct=float("nan"),
        net_rx_kbps=float("nan"),
        net_tx_kbps=-5.0,
    )
    assert math.isfinite(snap["cpu_pct"]) and snap["cpu_pct"] == 0.0
    assert math.isfinite(snap["ram_pct"]) and snap["ram_pct"] == 0.0
    assert math.isfinite(snap["gpu_util_pct"])
    assert math.isfinite(snap["net_rx_kbps"]) and snap["net_tx_kbps"] == 0.0

    # Actions keep_awake и island_timer с некорректным числом не падают
    assert "Кофе" in keep_awake(action="on", duration_min="bad")  # type: ignore[arg-type]
    keep_awake(action="off")
    res_t = island_timer(action="start", minutes="bad", label="Стресс")  # type: ignore[arg-type]
    assert "Таймер" in res_t

    # Многопоточный стресс-тест TimerManager
    errs: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            for k in range(25):
                t = mgr.start_timer(minutes=1 + (k % 5), label=f"W{idx}-{k}")
                mgr.toggle_timer(t["id"])
                mgr.snapshot()
                mgr.remove_timer(t["id"])
        except Exception as exc:
            errs.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=10.0)
    assert not errs


def test_island_model_7lang_i18n_parity_shelf_paths_and_edge_cases():
    from noah.ui.island import _ISLAND_I18N, IslandModel, _island_pack

    base_en = _ISLAND_I18N["en"]
    base_ru = _ISLAND_I18N["ru"]
    for lang in ("ru", "en", "de", "fr", "es", "uk", "kk"):
        pack = _island_pack(lang)
        assert set(pack["tabs"].keys()) == set(base_ru["tabs"].keys())
        assert set(pack["tips"].keys()) == set(base_ru["tips"].keys())
        assert set(pack["txt"].keys()) == set(base_ru["txt"].keys())
        assert set(pack["menu"].keys()) == set(base_ru["menu"].keys())
        assert set(pack["txt"].keys()) == set(base_en["txt"].keys())

    m = IslandModel()
    m.set_language("de")
    m.set_core_state("acting", "running tool", tool_name="keep_awake")
    d_act = m.compute_display(now=100.0)
    assert d_act["mode"] == "working" and "keep_awake" in d_act["title"]
    assert "Führe aus" in d_act["title"]

    m.set_language("en")
    m.set_core_state("waiting_confirm", "Approve?")
    d_conf = m.compute_display(now=100.0)
    assert d_conf["mode"] == "alert" and d_conf["title"] == "Approval needed"

    m.set_core_state("idle")
    # Сохранение path при повторном set_shelf_items без path
    m.set_shelf_items([{"name": "report.pdf", "size": 1024, "path": "/tmp/report.pdf"}])
    m.set_shelf_items([{"name": "report.pdf", "size": 1024, "path": ""}])
    assert m.shelf_items[0]["path"] == "/tmp/report.pdf"

    # Защита от битых значений в микшере (в т.ч. volume_pct=0 и NaN), напоминаниях и уровне звука
    m.set_audio_sessions([
        {"name": "MutedZero", "volume_pct": 0, "muted": False},
        {"name": "BadVol", "volume_pct": float("nan"), "muted": False},
    ])
    assert m.audio_sessions[0]["volume_pct"] == 0
    assert m.audio_sessions[1]["volume_pct"] == 100

    m.set_reminders([
        {"id": 1, "text": "Bad due", "due_ts": "bad"},
        {"id": 2, "text": "NaN due", "due_ts": float("nan")},
    ])
    assert m.upcoming_reminder is not None

    m.set_speaking(True, level=float("nan"))
    assert m.audio_level == 0.0
    m.set_speaking(False)

    m.set_telemetry({"cpu_pct": 12.0, "ram_pct": 40.0, "battery_pct": "bad", "battery_plugged": False})
    d_ok = m.compute_display(now=100.0)
    assert isinstance(d_ok["right_wing"], str)

    m.start_pomodoro(minutes=float("nan"), label="Pomo")  # type: ignore[arg-type]
    assert m.pomodoro_snapshot(now=100.0)["active"] is True

    # Локализованные ответы idle (без русского хардкода при wake_enabled=False) и finish alert
    for lg in ("en", "de", "fr", "es", "uk", "kk"):
        m.set_language(lg)
        m.wake_enabled = False
        m.reset_pomodoro()
        m.clear_alert()
        d_idle = m.compute_display(now=100.0)
        assert "Уши выключены" not in d_idle["subtitle"]

    m.set_language("en")
    m.start_pomodoro(minutes=1, label="Focus", now=100.0)
    assert m.pomodoro_snapshot(now=200.0)["finished"] is True
    assert "Focus complete" in m.alert_title

    # sync_timers не теряет алерт, если таймер пропал на границе окончания или пришёл в finished
    m.clear_alert()
    m._timer_mgr.start_timer(seconds=2, label="Tea", now=300.0, timer_id="t_race")
    m.sync_timers([], now=301.0)
    assert "Timer finished" in m.alert_title and "Tea" in m.alert_text

    m.clear_alert()
    m.notify_finished_timers([{"id": "t_race", "label": "Tea"}], now=302.0)
    assert m.alert_title == ""  # дедуплицировано по timer id

    m.notify_finished_timers([{"id": "t_core_1", "label": "CoreTimer"}], now=302.0)
    assert "Timer finished" in m.alert_title and "CoreTimer" in m.alert_text


def test_island_widget_and_teach_overlay_with_qt_stub(tmp_path: Path):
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
            WA_TranslucentBackground = 16
            WA_TransparentForMouseEvents = 32
            WA_ShowWithoutActivating = 64
            WindowTransparentForInput = 128
            PointingHandCursor = 1
            AlignCenter = 1
            AlignLeft = 1
            AlignVCenter = 2
            LeftButton = 1
            ControlModifier = 2
            ShiftModifier = 4
            CustomContextMenu = 1
            NoItemFlags = 0
            UserRole = 32
            CopyAction = 1
            DotLine = 2
            SolidLine = 1
            RoundCap = 1
            NoPen = 0
            NoBrush = 0
            OddEvenFill = 0

        class _Sig:
            def __init__(self, *_a):
                self._cbs = []

            def connect(self, fn):
                self._cbs.append(fn)

            def emit(self, *args):
                for fn in list(self._cbs):
                    fn(*args)

            def __get__(self, inst, _cls):
                if inst is None:
                    return self
                key = f"_sig_{id(self)}"
                if key not in inst.__dict__:
                    inst.__dict__[key] = _Sig()
                return inst.__dict__[key]

        class _Point:
            def __init__(self, x=0, y=0):
                self._x = x
                self._y = y

            def x(self): return self._x
            def y(self): return self._y
            def __sub__(self, o): return _Point(self._x - o._x, self._y - o._y)

        class _RectF:
            def __init__(self, x=0, y=0, w=200, h=40):
                if hasattr(x, "_x"):
                    self._x, self._y, self._w, self._h = x._x, x._y, x._w, x._h
                else:
                    self._x, self._y, self._w, self._h = float(x), float(y), float(w), float(h)

            def adjusted(self, dx1, dy1, dx2, dy2):
                return _RectF(self._x + dx1, self._y + dy1, self._w + dx2 - dx1, self._h + dy2 - dy1)

            def x(self): return int(self._x)
            def y(self): return int(self._y)
            def left(self): return self._x
            def top(self): return self._y
            def right(self): return self._x + self._w
            def bottom(self): return self._y + self._h
            def width(self): return self._w
            def height(self): return self._h
            def topLeft(self): return _Point(self._x, self._y)
            def bottomLeft(self): return _Point(self._x, self._y + self._h)
            def center(self): return _Point(self._x + self._w / 2, self._y + self._h / 2)
            def contains(self, *_a): return False

        class _Color:
            def __init__(self, *args):
                if len(args) == 1 and isinstance(args[0], str):
                    hx = args[0].lstrip("#")
                    self._r = int(hx[0:2], 16) if len(hx) >= 6 else 56
                    self._g = int(hx[2:4], 16) if len(hx) >= 6 else 189
                    self._b = int(hx[4:6], 16) if len(hx) >= 6 else 248
                elif len(args) >= 3:
                    self._r, self._g, self._b = int(args[0]), int(args[1]), int(args[2])
                else:
                    self._r, self._g, self._b = 0, 0, 0

            def setAlpha(self, *_a): pass
            def red(self): return self._r
            def green(self): return self._g
            def blue(self): return self._b
            def name(self): return f"#{self._r:02x}{self._g:02x}{self._b:02x}"

        class _Timer:
            def __init__(self, *_a):
                self.timeout = _Sig()
                self._act = False

            def setSingleShot(self, *_a): pass
            def setInterval(self, *_a): pass
            def start(self): self._act = True
            def stop(self): self._act = False
            def isActive(self): return self._act

        class _Widget:
            def __init__(self, *args):
                self._x, self._y, self._w, self._h = 0, 0, 274, 38
                self._vis = True
                self._txt = str(args[0]) if args and isinstance(args[0], str) else ""
                self._tip = ""
                self.clicked = _Sig()

            def __getattr__(self, _n):
                return lambda *_a, **_kw: None

            def setWindowFlags(self, *_a): pass
            def setAttribute(self, *_a): pass
            def setFixedSize(self, w, h): self._w, self._h = int(w), int(h)
            def setGeometry(self, r):
                if hasattr(r, "_x"):
                    self._x, self._y, self._w, self._h = int(r._x), int(r._y), int(r._w), int(r._h)
            def setFixedWidth(self, w): self._w = int(w)
            def setFixedHeight(self, h): self._h = int(h)
            def width(self): return self._w
            def height(self): return self._h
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
            def toolTip(self): return self._tip
            def mapFromGlobal(self, p): return p
            def update(self): pass

        class _Layout:
            def __init__(self, *_a): pass
            def __getattr__(self, _n): return lambda *_a, **_kw: None

        class _Stack(_Widget):
            def __init__(self, *_a):
                super().__init__()
                self._ws, self._idx = [], 0
            def addWidget(self, w): self._ws.append(w)
            def count(self): return len(self._ws)
            def setCurrentIndex(self, i): self._idx = int(i)
            def currentIndex(self): return self._idx

        class _ListItem:
            def __init__(self, t=""):
                self._t = str(t)
                self._d = {}
            def setData(self, r, v): self._d[r] = v
            def data(self, r): return self._d.get(r)
            def setFlags(self, *_a): pass
            def setToolTip(self, *_a): pass
            def text(self): return self._t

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
            def item(self, i): return self._items[i]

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
                self._ph = ""
                self.returnPressed = _Sig()
            def setPlaceholderText(self, s): self._ph = str(s)
            def clear(self): self._txt = ""

        class _Dummy:
            def __init__(self, *_a, **_kw): pass
            def __getattr__(self, _n): return lambda *_a, **_kw: None

        class _Screen:
            def __init__(self, x=0, y=0, w=1920, h=1080):
                self._geo = _RectF(x, y, w, h)
            def availableGeometry(self): return self._geo
            def geometry(self): return self._geo

        primary_scr = _Screen(0, 0, 1920, 1080)
        second_scr = _Screen(1920, 0, 1920, 1080)

        class _App:
            _cb = type("_CB", (), {"setText": lambda _s, _t: None})()
            @staticmethod
            def primaryScreen(): return primary_scr
            @staticmethod
            def screenAt(pt):
                return second_scr if pt.x() >= 1920 else primary_scr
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

        from noah.teach_overlay import create_spotlight_overlay
        from noah.ui.island import create_island_widget

        isl = create_island_widget()

        # 1. Громкость 0% в микшере не сбрасывается в 100% при toggle mute и step down
        mix_ev = []
        isl.app_volume_requested.connect(lambda app, lvl, mu: mix_ev.append((app, lvl, mu)))
        isl.model.set_audio_sessions([{"name": "SilentApp", "volume_pct": 0, "muted": False}])
        isl.refresh_display()
        row0 = isl._mixer_list.item(0)
        isl._toggle_mixer_app_mute(row0)
        assert mix_ev[-1] == ("SilentApp", 0, True)
        isl._step_mixer_app_down(row0)
        assert mix_ev[-1] == ("SilentApp", 100, None)

        # 2. Питомец Микро-Ной отображается (текст бейджа == "") при waiting_confirm и confirm_pending
        isl.model.set_pet_enabled(True)
        isl.model.set_core_state("waiting_confirm", "Запустить файл?")
        isl.model.set_confirm_pending({"id": "c_1", "action": "run", "title": "Разрешить?"})
        isl.refresh_display()
        assert isl._badge_lbl.text() == ""
        assert isl._pet_state == "waiting_confirm"
        isl.model.clear_confirm_pending("c_1")
        isl.model.set_core_state("idle")

        # 3. Открепление кликом через mouseReleaseEvent эмитит settings_changed({"island_pinned": False})
        s_patches = []
        isl.settings_changed.connect(lambda p: s_patches.append(p))
        isl.model.set_pinned(True)
        isl._set_expanded(True)
        ev_rel = type("_ME", (), {"button": lambda _s: _Qt.LeftButton, "accept": lambda _s: None})()
        isl._dragging = True
        isl._moved = False
        isl.mouseReleaseEvent(ev_rel)
        assert isl.model.pinned is False
        assert {"island_pinned": False} in s_patches

        # 4. Таймеры эмитят timer_action_requested со стабильным id
        t_events = []
        isl.timer_action_requested.connect(lambda act, data: t_events.append((act, data)))
        isl._start_quick_timer(5, "Перерыв")
        assert t_events[-1][0] == "start" and t_events[-1][1]["id"]
        tid = t_events[-1][1]["id"]
        t_item = isl._timers_list.item(0)
        isl._toggle_clicked_timer(t_item)
        assert t_events[-1] == ("toggle", {"timer_id": tid})
        isl._remove_clicked_timer(t_item)
        assert t_events[-1] == ("remove", {"timer_id": tid})

        # 5. Смена языка во всех 7 языках обновляет пресеты, суффиксы, спарклайн и подсказку скрытия
        for lang_code in ("en", "de", "fr", "es", "uk", "kk", "ru"):
            isl.model.set_telemetry({})
            isl.set_language(lang_code)
            isl.refresh_display()
            expected_suf = "m" if lang_code in ("en", "de", "fr", "es") else ("хв" if lang_code == "uk" else "м")
            assert isl._tmr_min_spin.suffix() == expected_suf
            assert isl._preset_btns[0][0].text() == f"5{expected_suf}"

        isl.set_language("en")
        isl.push_proactive({"kind": "break", "title": "Break", "text": "Take 5", "suggested_action": {"label": "Go"}})
        assert isl._btn_hide.toolTip() == "Dismiss suggestion"

        # 5b. Закрытие проактивной подсказки с пустым kind всё равно эмитит proactive_dismissed("")
        dis_ev = []
        isl.proactive_dismissed.connect(lambda k: dis_ev.append(k))
        isl.push_proactive({"title": "NoKindTip", "text": "Hello"})
        isl._on_hide_clicked()
        assert dis_ev == [""] and isl._user_hidden is False

        # 5c. Сворачивание гарантирует скрытие _extra_row даже без тиков анимации и локализует копирование буфера
        isl._set_expanded(True)
        isl._anim_t = 0.0
        isl._set_expanded(False)
        isl.refresh_display()
        assert isl._extra_row.isVisible() is False

        isl.set_language("en")
        clip_it = _ListItem("secret text")
        clip_it.setData(_Qt.UserRole, "secret text")
        isl._copy_clicked_clip(clip_it)
        assert isl.model.hud_title == "Copied to clipboard"

        # 6. _poll_system_hud на вкладке stats собирает телеметрию даже при свёрнутой панели,
        # а переключение вкладок shelf / timers запрашивает свежее обновление
        tab_refreshes: list[str] = []
        isl.shelf_refresh_requested.connect(lambda: tab_refreshes.append("shelf"))
        isl.timers_refresh_requested.connect(lambda: tab_refreshes.append("timers"))
        isl._set_expanded(True)
        isl.set_active_tab("shelf")
        isl.set_active_tab("timers")
        assert tab_refreshes == ["shelf", "timers"]

        # Enter в поле названия таймера запускает таймер
        started_timers: list[tuple[str, dict]] = []
        isl.timer_action_requested.connect(lambda act, d: started_timers.append((act, d)))
        isl._tmr_label_in.setText("Кофе-пауза")
        isl._tmr_min_spin.setValue(4)
        isl._tmr_label_in.returnPressed.emit()
        assert started_timers and started_timers[0][0] == "start" and started_timers[0][1]["label"] == "Кофе-пауза"

        isl.set_active_tab("stats")
        isl.model.set_telemetry({})
        isl._poll_system_hud()
        assert bool(isl.model.telemetry.get("cpu_history"))

        # 7. TeachSpotlightOverlay на втором мониторе (x=1920) использует screen-local координаты
        ov = create_spotlight_overlay()
        ov.apply_state({
            "active": True,
            "lang": "en",
            "guide_title": "Tour",
            "step_index": 0,
            "steps_total": 2,
            "current": {
                "step_id": "second_mon",
                "title": "Step 1",
                "instruction": "Look right",
                "rect": [2000, 120, 260, 80],
            },
        })
        assert ov.geometry().x() == 1920
        assert int(ov._target_rect.left()) == 80
        assert int(ov._target_rect.top()) == 120
        assert 0 <= ov._card.geometry().x() <= 1920
        isl.close()
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def test_panel_and_core_island_static_contracts():
    panel_path = ROOT / "noah" / "ui" / "panel.py"
    raw = panel_path.read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0, "panel.py должен сохранять строгий CRLF"
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    assert ast.parse(src, filename=str(panel_path)) is not None

    # Удалённые несуществующие вызовы не должны вернуться
    assert "clear_proactive()" not in src
    assert "isl.model.set_tab(" not in src
    assert "isl.model.expanded" not in src

    for marker in (
        "self.island.model.clear_proactive_event()",
        "self.island.model.sync_timers(",
        "def _set_status(self, state: str, detail: str = \"\", tool_name: str = \"\")",
        "self.island.model.set_core_state(state, detail, tool_name=tool_name)",
        "self.island.model.set_pet_enabled(bool(ui_d.get(\"island_pet\", True)))",
        "isl.set_active_tab(island_tab)",
        "getattr(isl, \"_expanded\", False)",
        "isl.timer_action_requested.connect(self._on_island_timer_action)",
        "isl.shelf_refresh_requested.connect(",
        "isl.timers_refresh_requested.connect(",
        "get_telemetry_sampler().sample(include_gpu=True, include_disk=True)",
        "def _on_island_timer_action(",
        "elif show and self.island is not None:",
    ):
        assert marker in src, f"В panel.py отсутствует обязательный маркер: {marker}"


def test_core_live_island_shelf_timers_teach_and_chat_tools(tmp_path: Path):
    import noah.island_tools as itools
    import noah.teach_overlay as tov
    from noah import config as cfgmod
    from noah import hub as hubmod
    from noah import paths as pmod
    from noah.actions.game_coach import teach_me_guide
    from noah.bus import BusClient
    from noah.core import NoahCore
    from noah.remote import list_shared_files

    old_cfg_path = cfgmod.CONFIG_PATH
    cfgmod.CONFIG_PATH = tmp_path / "config.json"
    itools._KEEP_AWAKE_SINGLETON = None
    itools._TIMER_MGR_SINGLETON = None
    tov._TEACH_ENGINE_SINGLETON = None
    pmod.set_data_dir_override(tmp_path)

    class _MockToolLLM(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def _send_sse(self, chunks: list[dict]):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for ch in chunks:
                self.wfile.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def do_POST(self):
            ln = int(self.headers.get("Content-Length", "0") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            msgs = body.get("messages") or []
            has_tool_resp = any(m.get("role") == "tool" for m in msgs)
            last_u = ""
            for m in reversed(msgs):
                if m.get("role") == "user":
                    last_u = str(m.get("content") or "").lower()
                    break
            if not has_tool_resp and "15 минут" in last_u and "кофе" in last_u:
                tc = {
                    "index": 0,
                    "id": "call_ka_1",
                    "type": "function",
                    "function": {"name": "keep_awake", "arguments": json.dumps({"action": "on", "duration_min": 15})},
                }
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return
            if not has_tool_resp and "гид обучения" in last_u:
                tc = {
                    "index": 0,
                    "id": "call_teach_1",
                    "type": "function",
                    "function": {"name": "teach_me_guide", "arguments": json.dumps({"action": "start", "recipe": "first_run"})},
                }
                self._send_sse([
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc]}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                ])
                return
            reply = "Готово! Всё выполнено."
            self._send_sse([
                {"choices": [{"index": 0, "delta": {"role": "assistant", "content": reply}, "finish_reason": "stop"}]},
            ])

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockToolLLM)
    llm_port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        cfg = cfgmod.load()
        cfg["brains"] = {
            "route_mode": "local_only",
            "local": {
                "provider": "llamacpp",
                "base_url": f"http://127.0.0.1:{llm_port}/v1",
                "model": "mock-island-llm",
                "api_key": "",
            },
        }
        cfg.setdefault("voice", {})["wake_enabled"] = False
        cfg.setdefault("screensense", {})["enabled"] = False
        cfg.setdefault("files", {})["index_enabled"] = False
        cfg.setdefault("profiles", {})["wizard_on_start"] = False
        cfg.setdefault("profiles", {})["ask_on_start"] = False
        cfg.setdefault("ui", {})["show_avatar"] = False
        cfgmod.save(cfg)

        hubmod._TOKEN = hubmod._load_or_create_token()
        bus_port = _free_port()
        stop_hub = hubmod.start_in_thread(bus_port)
        time.sleep(0.25)

        core = NoahCore(port=bus_port)
        core.start()
        deadline = time.time() + 10.0
        while time.time() < deadline:
            b = getattr(core, "_bus", None)
            if b is not None and b.connected:
                break
            time.sleep(0.05)

        events: list[dict] = []
        ev_lock = threading.Lock()

        def _on_msg(m: dict) -> None:
            with ev_lock:
                events.append(m)

        client = BusClient(
            f"ws://127.0.0.1:{bus_port}",
            origin="ui",
            on_message=_on_msg,
        )
        client.start()
        t0 = time.time()
        while not client.connected and time.time() - t0 < 5.0:
            time.sleep(0.03)
        assert client.connected

        def wait_ev(msg: dict, expect_type: str, match=None, timeout: float = 12.0) -> tuple[dict, list[dict]]:
            with ev_lock:
                idx = len(events)
            client.send(msg)
            end = time.time() + timeout
            while time.time() < end:
                with ev_lock:
                    sl = list(events[idx:])
                for e in sl:
                    # Concurrent chat replies can arrive late on slower Windows
                    # runners; match assistant completion to this request's rid.
                    if (
                        e.get("type") == expect_type
                        and not (
                            expect_type == "chat.assistant"
                            and msg.get("rid") is not None
                            and str(e.get("rid") or "") != str(msg.get("rid"))
                        )
                        and (match is None or match(e))
                    ):
                        return e, sl
                time.sleep(0.03)
            raise TimeoutError(f"Timeout waiting {expect_type}")

        try:
            # 1. Host shelf содержит реальный path, а list_shared_files для PWA его не раскрывает
            f_src = tmp_path / "presentation.txt"
            f_src.write_text("hello island", encoding="utf-8")
            sh_add, _ = wait_ev({"type": "home.action", "action": "shelf_add", "path": str(f_src)}, "home.widgets", lambda e: e.get("action") == "shelf_add")
            assert sh_add["ok"] is True
            assert len(sh_add["shelf"]) == 1 and Path(sh_add["shelf"][0]["path"]).is_file()
            pwa_files = list_shared_files()
            assert len(pwa_files) == 1 and "path" not in pwa_files[0]
            sh_list, _ = wait_ev({"type": "home.action", "action": "shelf_list"}, "home.widgets", lambda e: e.get("action") == "shelf_list")
            assert Path(sh_list["shelf"][0]["path"]).is_file()
            sh_rm_empty, _ = wait_ev({"type": "home.action", "action": "shelf_remove", "name": ""}, "home.widgets", lambda e: e.get("action") == "shelf_remove")
            assert sh_rm_empty["ok"] is False
            sh_rm_ok, _ = wait_ev({"type": "home.action", "action": "shelf_remove", "name": "presentation.txt"}, "home.widgets", lambda e: e.get("action") == "shelf_remove")
            assert sh_rm_ok["ok"] is True and sh_rm_ok["shelf"] == []
            wait_ev({"type": "home.action", "action": "shelf_clear"}, "home.widgets", lambda e: e.get("action") == "shelf_clear")

            # 2. Таймеры сохраняют клиентский id без дублирования
            tm_st, _ = wait_ev(
                {"type": "home.action", "action": "timer_start", "id": "tmr_ui_42", "minutes": 7, "label": "Чай"},
                "home.widgets",
                lambda e: e.get("action") == "timer_start",
            )
            assert tm_st["ok"] and tm_st["timer"]["id"] == "tmr_ui_42"
            tm_tog, _ = wait_ev(
                {"type": "home.action", "action": "timer_toggle", "id": "tmr_ui_42"},
                "home.widgets",
                lambda e: e.get("action") == "timer_toggle",
            )
            assert tm_tog["ok"] and tm_tog["timer"]["paused"] is True
            tm_del, _ = wait_ev(
                {"type": "home.action", "action": "timer_delete", "id": "tmr_ui_42"},
                "home.widgets",
                lambda e: e.get("action") == "timer_delete",
            )
            assert tm_del["ok"] and tm_del["timers"] == []
            tm_bad, _ = wait_ev(
                {"type": "home.action", "action": "timer_start", "minutes": float("nan"), "label": "NaN"},
                "home.widgets",
                lambda e: e.get("action") == "timer_start",
            )
            assert tm_bad["ok"] is False

            # 3. Единый get_teach_engine: вызов action teach_me_guide виден через teach.action status
            teach_me_guide(action="start", recipe="first_run")
            t_stat, _ = wait_ev({"type": "teach.action", "action": "status"}, "teach.state", lambda e: e.get("action") == "status")
            assert t_stat["active"] is True
            wait_ev({"type": "teach.action", "action": "stop"}, "teach.state", lambda e: e.get("action") == "stop")

            # 4. Оффлайн команды кофе-режима и таймера синхронизируют home.widgets
            off_ka, _ = wait_ev({"type": "chat.user", "text": "включи кофе", "rid": "isl-off-ka"}, "home.widgets", lambda e: e.get("action") == "offline_keep_awake_on")
            assert off_ka["enabled"] is True
            wait_ev({"type": "chat.user", "text": "выключи кофе", "rid": "isl-off-ka-off"}, "home.widgets", lambda e: e.get("action") == "offline_keep_awake_off")

            off_tm, _ = wait_ev({"type": "chat.user", "text": "поставь таймер 3 мин", "rid": "isl-off-tm"}, "home.widgets", lambda e: e.get("action") == "offline_timer_start")
            assert len(off_tm.get("timers") or []) >= 1
            wait_ev({"type": "home.action", "action": "timer_delete", "id": off_tm["timers"][0]["id"]}, "home.widgets", lambda e: e.get("action") == "timer_delete")

            # 5. _do_chat tool calls: chat.status acting+tool_name и авто-пуш home.widgets / teach.state
            _, stream_ka = wait_ev({"type": "chat.user", "text": "Активируй кофе-режим на 15 минут через инструмент", "rid": "isl-ka"}, "chat.assistant")
            assert any(e.get("type") == "chat.status" and e.get("state") == "acting" and e.get("tool_name") == "keep_awake" for e in stream_ka)
            assert any(e.get("type") == "home.widgets" and e.get("action") == "keep_awake" and e.get("enabled") is True for e in stream_ka)
            wait_ev({"type": "home.action", "action": "keep_awake", "enabled": False}, "home.widgets", lambda e: e.get("action") == "keep_awake")

            _, stream_tg = wait_ev({"type": "chat.user", "text": "Запусти гид обучения по острову", "rid": "isl-tg"}, "chat.assistant")
            assert any(e.get("type") == "chat.status" and e.get("state") == "acting" and e.get("tool_name") == "teach_me_guide" for e in stream_tg)
            assert any(e.get("type") == "teach.state" and e.get("active") is True for e in stream_tg)
            wait_ev({"type": "teach.action", "action": "stop"}, "teach.state", lambda e: e.get("action") == "stop")
        finally:
            client.stop()
            core.stop()
            stop_hub()
            pmod.set_data_dir_override(None)
            cfgmod.CONFIG_PATH = old_cfg_path
            itools._KEEP_AWAKE_SINGLETON = None
            itools._TIMER_MGR_SINGLETON = None
            tov._TEACH_ENGINE_SINGLETON = None
    finally:
        srv.shutdown()


def test_island_audit_round3_regressions(tmp_path: Path, monkeypatch):
    """Регрессионные проверки 3-го раунда аудита Островка и Teach Me."""
    import atexit
    import shutil
    import subprocess
    from noah import config as cfgmod
    from noah.actions.game_coach import teach_me_guide
    from noah.island_tools import KeepAwakeController, TimerManager
    from noah.teach_overlay import TeachGuideEngine, localized_recipe_title
    from noah.ui.island import IslandModel

    # 1. TimerManager.sync_from_snapshot не оставляет просроченный paused-таймер (rem=0)
    mgr = TimerManager()
    synced = mgr.sync_from_snapshot([
        {"id": "t_expired_paused", "label": "Zero", "duration_sec": 60, "remaining_sec": 0, "paused": True},
        {"id": "t_alive_paused", "label": "Alive", "duration_sec": 60, "remaining_sec": 30, "paused": True},
    ])
    assert [x["id"] for x in synced] == ["t_alive_paused"]

    # 2. KeepAwakeController на Linux регистрирует cleanup в atexit
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/bin/systemd-inhibit" if cmd == "systemd-inhibit" else None)
    reg_cbs = []
    monkeypatch.setattr(atexit, "register", lambda fn: reg_cbs.append(fn) or fn)

    class _FakeProc:
        stdin = None

        def __init__(self):
            self.terminated = False
        def poll(self):
            return 0 if self.terminated else None
        def terminate(self):
            self.terminated = True
        def wait(self, timeout=None):
            return 0
        def kill(self):
            self.terminated = True

    fake_proc = _FakeProc()
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: fake_proc)
    ka = KeepAwakeController(spawn_inhibit_process=True)
    res_ka = ka.enable(duration_min=10)
    assert res_ka["backend"] == "linux:systemd-inhibit"
    assert len(reg_cbs) == 1
    reg_cbs[0]()
    assert fake_proc.terminated is True and ka.status()["enabled"] is False

    # 3. TeachGuideEngine + teach_me_guide уважают язык пользователя (включая de/fr/es)
    eng = TeachGuideEngine()
    for lg in ("de", "fr", "es", "en", "uk", "kk", "ru"):
        st = eng.start_guide("first_run", lang=lg)
        assert st["guide_title"] == localized_recipe_title("first_run", lg)

    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "cfg_teach.json")
    cfg = cfgmod.load()
    cfg.setdefault("ui", {})["language"] = "de"
    cfgmod.save(cfg)
    listed = json.loads(teach_me_guide(action="list"))
    assert any(r["id"] == "first_run" and r["title"] == localized_recipe_title("first_run", "de") for r in listed)
    started = json.loads(teach_me_guide(action="start", recipe="first_run"))
    assert started["lang"] == "de" and started["guide_title"] == localized_recipe_title("first_run", "de")

    # 4. IslandModel.start_pomodoro локализует стандартную метку при нерусском языке
    im = IslandModel()
    im.set_language("en")
    pomo = im.start_pomodoro(minutes=25)
    assert pomo["label"] == "Focus"

    # 5. Qt-stub: mouseMoveEvent (<4px не ломает клик, верхний монитор y<0 разрешён), _user_hidden пропускает _poll_system_hud, Esc в оверлее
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
            WA_TranslucentBackground = 16
            WA_ShowWithoutActivating = 64
            PointingHandCursor = 1
            AlignCenter = 1
            AlignLeft = 1
            AlignVCenter = 2
            LeftButton = 1
            StrongFocus = 11
            Key_Escape = 0x01000000
            CustomContextMenu = 1
            NoItemFlags = 0
            UserRole = 32
            CopyAction = 1

        class _Sig:
            def __init__(self, *_a):
                self._cbs = []
            def connect(self, fn): self._cbs.append(fn)
            def emit(self, *args):
                for fn in list(self._cbs):
                    fn(*args)
            def __get__(self, inst, _cls):
                if inst is None:
                    return self
                key = f"_sig_{id(self)}"
                if key not in inst.__dict__:
                    inst.__dict__[key] = _Sig()
                return inst.__dict__[key]

        class _Point:
            def __init__(self, x=0, y=0):
                self._x, self._y = int(x), int(y)
            def x(self): return self._x
            def y(self): return self._y
            def __sub__(self, o): return _Point(self._x - o._x, self._y - o._y)

        class _RectF:
            def __init__(self, x=0, y=0, w=200, h=40):
                if hasattr(x, "_x"):
                    self._x, self._y, self._w, self._h = x._x, x._y, x._w, x._h
                else:
                    self._x, self._y, self._w, self._h = float(x), float(y), float(w), float(h)
            def adjusted(self, dx1, dy1, dx2, dy2):
                return _RectF(self._x + dx1, self._y + dy1, self._w + dx2 - dx1, self._h + dy2 - dy1)
            def x(self): return int(self._x)
            def y(self): return int(self._y)
            def left(self): return self._x
            def top(self): return self._y
            def right(self): return self._x + self._w
            def bottom(self): return self._y + self._h
            def width(self): return self._w
            def height(self): return self._h
            def topLeft(self): return _Point(self._x, self._y)
            def bottomLeft(self): return _Point(self._x, self._y + self._h)
            def center(self): return _Point(self._x + self._w / 2, self._y + self._h / 2)
            def contains(self, *_a): return False

        class _Color:
            def __init__(self, *args):
                self._r, self._g, self._b = 56, 189, 248
            def setAlpha(self, *_a): pass
            def red(self): return self._r
            def green(self): return self._g
            def blue(self): return self._b

        class _Timer:
            def __init__(self, *_a):
                self.timeout = _Sig()
                self._act = False
            def setSingleShot(self, *_a): pass
            def setInterval(self, *_a): pass
            def start(self): self._act = True
            def stop(self): self._act = False
            def isActive(self): return self._act

        class _Widget:
            def __init__(self, *args):
                self._x, self._y, self._w, self._h = 0, 0, 274, 38
                self._vis = True
                self._txt = str(args[0]) if args and isinstance(args[0], str) else ""
                self._tip = ""
                self._focused = False
                self.clicked = _Sig()
            def __getattr__(self, _n):
                return lambda *_a, **_kw: None
            def setWindowFlags(self, *_a): pass
            def setAttribute(self, *_a): pass
            def setFocusPolicy(self, *_a): pass
            def setFocus(self): self._focused = True
            def activateWindow(self): pass
            def setFixedSize(self, w, h): self._w, self._h = int(w), int(h)
            def setGeometry(self, r):
                if hasattr(r, "_x"):
                    self._x, self._y, self._w, self._h = int(r._x), int(r._y), int(r._w), int(r._h)
            def width(self): return self._w
            def height(self): return self._h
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
            def toolTip(self): return self._tip
            def mapFromGlobal(self, p): return p
            def update(self): pass

        class _Layout:
            def __init__(self, *_a): pass
            def __getattr__(self, _n): return lambda *_a, **_kw: None

        class _Stack(_Widget):
            def __init__(self, *_a):
                super().__init__()
                self._ws, self._idx = [], 0
            def addWidget(self, w): self._ws.append(w)
            def count(self): return len(self._ws)
            def setCurrentIndex(self, i): self._idx = int(i)
            def currentIndex(self): return self._idx

        class _ListItem:
            def __init__(self, t=""):
                self._t, self._d = str(t), {}
            def setData(self, r, v): self._d[r] = v
            def data(self, r): return self._d.get(r)
            def setFlags(self, *_a): pass
            def setToolTip(self, *_a): pass
            def text(self): return self._t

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
            def item(self, i): return self._items[i]

        class _Spin(_Widget):
            def __init__(self, *_a):
                super().__init__()
                self._val, self._suf = 10, ""
            def setRange(self, *_a): pass
            def setValue(self, v): self._val = v
            def value(self): return self._val
            def setSuffix(self, s): self._suf = str(s)
            def suffix(self): return self._suf

        class _LineEdit(_Widget):
            def __init__(self, *_a):
                super().__init__()
                self.returnPressed = _Sig()
            def setPlaceholderText(self, s): pass
            def clear(self): self._txt = ""

        class _Dummy:
            def __init__(self, *_a, **_kw): pass
            def __getattr__(self, _n): return lambda *_a, **_kw: None

        top_scr = type("_Scr", (), {
            "availableGeometry": lambda _s: _RectF(0, -1080, 1920, 1080),
            "geometry": lambda _s: _RectF(0, -1080, 1920, 1080),
        })()

        class _App:
            @staticmethod
            def primaryScreen(): return top_scr
            @staticmethod
            def screenAt(_pt): return top_scr
            @staticmethod
            def clipboard(): return None

        qt_core.Qt = _Qt
        qt_core.Signal = _Sig
        qt_core.QTimer = _Timer
        qt_core.QPoint = _Point
        qt_core.QRectF = _RectF
        qt_core.QMimeData = _Dummy
        qt_core.QUrl = type("_QUrl", (), {"fromLocalFile": staticmethod(lambda p: p)})
        qt_gui.QColor = _Color
        qt_gui.QCursor = type("_Cursor", (), {"pos": staticmethod(lambda: _Point(100, -500))})
        qt_gui.QDesktopServices = type("_DS", (), {"openUrl": staticmethod(lambda *_a: True)})
        qt_gui.QDrag = _Dummy
        qt_gui.QPainter = type("_Painter", (_Dummy,), {"Antialiasing": 1})
        qt_gui.QPainterPath = _Dummy
        qt_gui.QFont = type("_Font", (_Dummy,), {"Bold": 75})
        qt_gui.QLinearGradient = _Dummy
        qt_gui.QPen = _Dummy
        qt_gui.QRadialGradient = _Dummy
        qt_widgets.QApplication = _App
        qt_widgets.QFileDialog = _Dummy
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

        ps_mod.QtCore, ps_mod.QtGui, ps_mod.QtWidgets = qt_core, qt_gui, qt_widgets
        sys.modules["PySide6"] = ps_mod
        sys.modules["PySide6.QtCore"] = qt_core
        sys.modules["PySide6.QtGui"] = qt_gui
        sys.modules["PySide6.QtWidgets"] = qt_widgets

        from noah.teach_overlay import create_spotlight_overlay
        from noah.ui.island import create_island_widget

        isl = create_island_widget()
        isl._user_hidden = True
        import noah.ui.window_perch as wp
        called_enum = []
        monkeypatch.setattr(wp, "enumerate_desktop_windows", lambda **_kw: called_enum.append(1) or [])
        isl._poll_system_hud()
        assert called_enum == []

        # Микродвижение 2px при клике не блокирует раскрытие капсулы
        isl._user_hidden = False
        isl.move(500, -1072)
        ev_p = type("_ME", (), {"button": lambda _s: _Qt.LeftButton, "buttons": lambda _s: _Qt.LeftButton, "globalPosition": lambda _s: type("_GP", (), {"toPoint": lambda _g: _Point(520, -1060)})(), "accept": lambda _s: None})()
        ev_m_tiny = type("_ME", (), {"buttons": lambda _s: _Qt.LeftButton, "globalPosition": lambda _s: type("_GP", (), {"toPoint": lambda _g: _Point(521, -1059)})(), "accept": lambda _s: None})()
        ev_r = type("_ME", (), {"button": lambda _s: _Qt.LeftButton, "accept": lambda _s: None})()
        isl.mousePressEvent(ev_p)
        isl.mouseMoveEvent(ev_m_tiny)
        assert isl._moved is False
        isl.mouseReleaseEvent(ev_r)
        assert isl._expanded is True

        # Перетаскивание на верхний монитор (geo.y = -1080) допускает отрицательный y
        ev_m_drag = type("_ME", (), {"buttons": lambda _s: _Qt.LeftButton, "globalPosition": lambda _s: type("_GP", (), {"toPoint": lambda _g: _Point(600, -900)})(), "accept": lambda _s: None})()
        isl.mousePressEvent(ev_p)
        isl.mouseMoveEvent(ev_m_drag)
        isl.mouseReleaseEvent(ev_r)
        assert isl._moved is True and isl.geometry().y() < 0
        isl.close()

        # TeachSpotlightOverlay получает фокус и закрывается по Esc
        ov = create_spotlight_overlay()
        closed_cnt = []
        ov.close_requested.connect(lambda: closed_cnt.append(1))
        ov.apply_state({
            "active": True,
            "lang": "en",
            "guide_title": "Tour",
            "step_index": 0,
            "steps_total": 1,
            "current": {"step_id": "s1", "title": "T", "instruction": "I", "target_hint": "center"},
        })
        assert ov._focused is True
        ev_esc = type("_KE", (), {"key": lambda _s: _Qt.Key_Escape, "accept": lambda _s: None})()
        ov.keyPressEvent(ev_esc)
        assert closed_cnt == [1]
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    # 6. Контракты panel.py: настройки Островка подключены к автосохранению и немедленно скрываются
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    for marker in (
        "self.cb_island_minimal",
        "self.cb_island_pet",
        "self.cb_island_fs_hide",
        "self.cmb_island_screen",
        'self._on_island_settings_changed({"island_enabled": False})',
    ):
        assert marker in panel_src


def test_island_audit_round4_regressions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Регрессионные тесты 4-го раунда аудита Game Coach, Window Perch, Screen Translator и Dictation."""
    from noah import dictation as dct
    from noah import game_coach as gc
    from noah import screen_translator as st
    from noah.ui import window_perch as wp

    # 1. GameCoachEngine.coach_from_screen вызывает capture_screen_region(out_dir=...) и распаковывает (Path, str)
    cap_calls: list[dict] = []
    fake_shot = tmp_path / "shot.png"
    fake_shot.write_bytes(b"PNG")
    monkeypatch.setattr(
        st,
        "capture_screen_region",
        lambda **kw: (cap_calls.append(kw), (fake_shot, ""))[1],
    )
    monkeypatch.setattr(st, "extract_ocr_text", lambda p, **_kw: "HP 15/100 Low Ammo")
    eng = gc.GameCoachEngine(tmp_path)
    coach_res = eng.coach_from_screen(question="Что делать?", game_hint="cs2")
    assert cap_calls and "out_dir" in cap_calls[0] and "data_dir" not in cap_calls[0]
    assert coach_res["image_path"] == str(fake_shot)
    assert "HP" in coach_res["ocr_excerpt"]

    # 2. _enumerate_windows_linux правильно отрезает hostname в wmctrl -lpG (9 полей), а is_fullscreen_app_active работает без xdotool
    monkeypatch.setattr(wp.shutil, "which", lambda cmd: "/usr/bin/wmctrl" if cmd == "wmctrl" else None)

    def _fake_check_output(cmd, **_kw):
        if "wmctrl" in cmd[0] and any("-l" in a for a in cmd):
            return (
                "0x02000001  0 1001 0 0 1920 1080 NoahHost Chromium Browser\n"
                "0x02000002  0 1002 100 100 800 600 mypc Terminal\n"
            )
        raise RuntimeError("unexpected cmd")

    monkeypatch.setattr(wp.subprocess, "check_output", _fake_check_output)
    wins = wp._enumerate_windows_linux(set(), ("terminal",), 100, 100)
    assert len(wins) == 1 and wins[0].title == "Chromium Browser"
    wins_all = wp._enumerate_windows_linux(set(), (), 100, 100)
    assert len(wins_all) == 2 and all(not w.is_foreground for w in wins_all)
    assert wp.is_fullscreen_app_active(wins_all, screen=wp.ScreenBounds(0, 0, 1920, 1080)) is True

    # 3. capture_screen_region устойчив к некорректному region
    bad_p, _err = st.capture_screen_region(region=["bad", 0, 10, 10], out_dir=tmp_path)
    assert bad_p is None or Path(bad_p).is_file()

    # 4. set_clipboard_text проверяет clipboard() is not None и не падает в фоновом потоке
    fake_app_cls = type("_FakeQApp", (), {
        "instance": staticmethod(lambda: type("_Inst", (), {"clipboard": staticmethod(lambda: None)})()),
    })
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", type("_QW", (), {"QApplication": fake_app_cls})())
    monkeypatch.setattr(dct.sys, "platform", "linux")
    monkeypatch.setattr(dct.shutil, "which", lambda _c: None)
    assert dct.set_clipboard_text("hello") is False


