"""Тесты улучшений интерфейса (panel.py), живости аватаров (avatar.py + scene.js + avatar_effects.py) и Островка (island.py)."""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _node_bin() -> str | None:
    return shutil.which("node") or shutil.which("nodejs")


def test_island_model_speaking_shimmer_system_hint_and_reset_pomodoro():
    from noah.ui.island import IslandModel

    m = IslandModel(wake_enabled=True)
    m.set_system_hint("CPU 14% · 12:30")
    d_idle = m.compute_display(now=100.0)
    assert d_idle["mode"] == "idle"
    assert "CPU 14%" in d_idle["title"]
    assert d_idle["audio_bars"] is False
    assert d_idle["shimmer"] is False

    m.set_speaking(True, level=0.78)
    d_spk = m.compute_display(now=100.0)
    assert d_spk["mode"] == "working"
    assert d_spk["audio_bars"] is True
    assert d_spk["audio_level"] >= 0.7

    m.set_speaking(False)
    m.set_core_state("thinking", "Собираю сводку")
    d_thk = m.compute_display(now=100.0)
    assert d_thk["mode"] == "working"
    assert d_thk["shimmer"] is True

    m.set_core_state("idle")
    m.start_pomodoro(minutes=25, label="Спринт", now=200.0)
    assert m.pomodoro_snapshot(now=205.0)["active"] is True
    snap_reset = m.reset_pomodoro()
    assert snap_reset["active"] is False
    assert snap_reset["remaining_sec"] == 0


def test_island_widget_polish_ast_and_qt(monkeypatch):
    src = (ROOT / "noah/ui/island.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    methods = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for req in ("_on_anim_step", "_sync_anim_timer", "contextMenuEvent", "mouseDoubleClickEvent"):
        assert req in methods, f"В island.py не найден метод {req}"
    assert "chat_focus_requested" in src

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
        assert hasattr(isl, "chat_focus_requested")
        assert hasattr(isl, "_btn_chat")
        isl.model.set_speaking(True, 0.8)
        isl.refresh_display()
        assert isl._audio_bars_on is True
        isl.model.set_speaking(False)
        isl.refresh_display()
        assert isl._audio_bars_on is False
    finally:
        isl.close()


def test_avatar_effects_micro_habits_and_tap_reaction():
    from noah.avatar_effects import compute_tap_reaction, idle_micro_habit

    assert idle_micro_habit(5.0, "thinking") == "focus"
    assert idle_micro_habit(5.0, "listening") == "attentive"

    habits = {idle_micro_habit(i * 10.0, "idle") for i in range(6)}
    assert len(habits) >= 4

    e1, a1, d1 = compute_tap_reaction("idle", "neutral", tap_count=1)
    assert e1 == "happy" and a1 == "nod" and d1 >= 1.5
    e3, a3, _ = compute_tap_reaction("idle", "neutral", tap_count=3)
    assert e3 == "happy" and a3 == "wave"
    e4, a4, _ = compute_tap_reaction("idle", "neutral", tap_count=4)
    assert e4 == "happy" and a4 == "celebrate"
    et, at, _ = compute_tap_reaction("thinking", "curious", tap_count=2)
    assert et == "curious" and at == "nod"


def test_avatar_tap_sparkles_and_snapshot_with_qt_stub():
    saved = {
        k: sys.modules.get(k)
        for k in ("PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "noah.ui.avatar")
    }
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
            WA_NoSystemBackground = 11
            WA_OpaquePaintEvent = 12
            WA_TransparentForMouseEvents = 13
            NoPen = 0
            NoBrush = 0
            transparent = 0

        class _Sig:
            def __init__(self, *_a):
                pass
            def emit(self, *_a):
                pass
            def connect(self, *_a):
                pass

        class _Timer:
            def __init__(self, *_a):
                self.timeout = _Sig()
            def start(self, *_a):
                pass
            def stop(self):
                pass
            def isActive(self):
                return False

        class _Widget:
            def __init__(self, *_a):
                self._w, self._h = 160, 160
            def setWindowFlags(self, *_a): pass
            def setAttribute(self, *_a): pass
            def setAutoFillBackground(self, *_a): pass
            def setFixedSize(self, w, h): self._w, self._h = w, h
            def width(self): return self._w
            def height(self): return self._h
            def rect(self): return (0, 0, self._w, self._h)
            def update(self): pass
            def enterEvent(self, *_a): pass
            def leaveEvent(self, *_a): pass
            def setMask(self, *_a): pass
            def clearMask(self): pass

        drawn = []

        class _Color:
            def __init__(self, *a):
                self.args = a
            def setAlphaF(self, v):
                self.alpha = v

        class _Font:
            def setPixelSize(self, _s): pass
            def setBold(self, _b): pass

        class _Painter:
            CompositionMode_Source = 1
            CompositionMode_SourceOver = 2
            SmoothPixmapTransform = 3
            Antialiasing = 4
            def __init__(self, *_a): pass
            def setCompositionMode(self, *_a): pass
            def fillRect(self, *_a): pass
            def setRenderHint(self, *_a): pass
            def save(self): pass
            def restore(self): pass
            def translate(self, *_a): pass
            def rotate(self, *_a): pass
            def scale(self, *_a): pass
            def setClipPath(self, *_a): pass
            def setClipping(self, *_a): pass
            def drawPixmap(self, *_a): drawn.append("pixmap")
            def setPen(self, *_a): pass
            def setBrush(self, *_a): pass
            def drawRoundedRect(self, *_a): drawn.append("rect")
            def drawEllipse(self, *_a): drawn.append("ellipse")
            def drawPath(self, *_a): drawn.append("path")
            def font(self): return _Font()
            def setFont(self, *_a): pass
            def drawText(self, _pt, txt): drawn.append(f"text:{txt}")
            def isActive(self): return True
            def end(self): pass

        class _Path:
            def addRoundedRect(self, *_a): pass

        class _Region:
            Ellipse = 1
            def __init__(self, *_a): pass

        class _PM:
            def __init__(self, *_a): pass
            def isNull(self): return False
            def rect(self): return (0, 0, 80, 80)

        class _Grad:
            def __init__(self, *_a): pass
            def setColorAt(self, *_a): pass

        qt_core.Qt = _Qt
        qt_core.QPoint = lambda x=0, y=0: (x, y)
        qt_core.QPointF = lambda x=0, y=0: (x, y)
        qt_core.QRectF = lambda *a: a
        qt_core.QTimer = _Timer
        qt_core.Signal = _Sig
        qt_gui.QColor = _Color
        qt_gui.QPainter = _Painter
        qt_gui.QPen = lambda *a: a
        qt_gui.QBrush = lambda *a: a
        qt_gui.QLinearGradient = _Grad
        qt_gui.QPainterPath = _Path
        qt_gui.QRegion = _Region
        qt_gui.QPixmap = _PM
        qt_gui.QRadialGradient = _Grad
        qt_widgets.QWidget = _Widget
        qt_widgets.QMenu = object
        qt_widgets.QApplication = object

        ps_mod.QtCore = qt_core
        ps_mod.QtGui = qt_gui
        ps_mod.QtWidgets = qt_widgets
        sys.modules["PySide6"] = ps_mod
        sys.modules["PySide6.QtCore"] = qt_core
        sys.modules["PySide6.QtGui"] = qt_gui
        sys.modules["PySide6.QtWidgets"] = qt_widgets
        sys.modules.pop("noah.ui.avatar", None)

        import noah.ui.avatar as av_mod

        av = av_mod.Avatar(style="aria-3d", size=160, renderer="qpainter", roaming=False, perching=False)
        js_calls = []
        av._run_js = lambda code, _cb=None: js_calls.append(code)
        av._portrait = _PM()
        av.set_sleep(True)
        emo, act, _ = av.trigger_tap()
        assert emo == "happy" and act == "nod"
        assert av._sleeping is False
        assert any("triggerTap" in c for c in js_calls)

        snap = av.animation_snapshot()
        assert snap["tap_active"] is True
        assert "hovered" in snap and "idle_habit" in snap

        av._draw_portrait_2d(_PM(), 10.0, 0.0, 0.4)
        assert drawn.count("rect") >= 3  # полоска + искорки + speech bars
        drawn.clear()
        av._draw_minimal_badge(10.0, 0.2)
        assert "ellipse" in drawn and "rect" in drawn
    finally:
        sys.modules.pop("noah.ui.avatar", None)
        for k in list(sys.modules):
            if k.startswith("PySide6"):
                sys.modules.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v


def test_web3d_ambient_aura_tap_and_idle_habits_with_node():
    node = _node_bin()
    if not node:
        pytest.skip("Node.js не установлен в среде теста")

    script = r"""
import { registerHooks } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import vm from 'node:vm';

const root = __ROOT__;
const vendorDir = path.join(root, 'noah/ui/web3d/vendor');
const mapAlias = new Map([
  ['three', path.join(vendorDir, 'three.module.js')],
  ['three/addons/', path.join(vendorDir, 'jsm/')],
  ['@pixiv/three-vrm', path.join(vendorDir, 'three-vrm.module.min.js')],
]);
registerHooks({
  resolve(s, c, n) {
    for (const [k, t] of mapAlias) {
      if (s === k) return n(pathToFileURL(t).href, c);
      if (k.endsWith('/') && s.startsWith(k)) return n(pathToFileURL(path.join(t, s.slice(k.length))).href, c);
    }
    return n(s, c);
  }
});

const THREE = await import('three');
const src = fs.readFileSync(path.join(root, 'noah/ui/web3d/scene.js'), 'utf8')
  .replace(/^import .*$/gm, '');
const fake2d = {
  createRadialGradient() { return { addColorStop() {} }; },
  fillRect() {},
};
const ctx = {
  THREE,
  GLTFLoader: function(){ this.register = () => {}; },
  VRMLoaderPlugin: function(){},
  VRMUtils: {},
  console, Math, Number, String, Boolean, Array, Object, Map, Set, Float32Array, Uint16Array, Uint8Array,
  URL, URLSearchParams, performance,
  window: { innerWidth: 260, innerHeight: 260, devicePixelRatio: 1, location: { search: '' }, addEventListener: () => {} },
  document: {
    getElementById: () => ({ width: 260, height: 260, style: {}, getContext: () => ({}) }),
    createElement: (t) => t === 'canvas'
      ? { width: 64, height: 64, style: {}, getContext: (k) => (k === '2d' ? fake2d : {}) }
      : { style: {}, getContext: () => null },
  },
  navigator: {}, requestAnimationFrame: () => 0, cancelAnimationFrame: () => {}, setTimeout, clearTimeout,
};
ctx.window.window = ctx.window; ctx.window.THREE = THREE; ctx.self = ctx.window;
vm.createContext(ctx);
vm.runInContext(src + `
;(() => {
  const aura = createAmbientAura();
  if (!aura || !aura.geometry) throw new Error('ambientAura not created');
  ambientAura = aura;
  window.NoahAvatarAPI.triggerTap();
  if (state.tapImpulse <= 0.9) throw new Error('tapImpulse not set by triggerTap');
  state.nextIdleVariantAt = 0.0;
  state.idlePoseVariant = 'neutral';
  const prevVariant = state.idlePoseVariant;
  stepLiveness(10.0, 0.016);
  stepAmbientAura(0.016, 10.0);
  if (state.idlePoseVariant === prevVariant) throw new Error('idlePoseVariant did not advance');
  globalThis.__RES = { ok: true, variant: state.idlePoseVariant, tap: state.tapImpulse };
})();
`, ctx);
console.log(JSON.stringify(ctx.__RES));
""".replace("__ROOT__", json.dumps(str(ROOT)))

    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert '"ok":true' in proc.stdout or '"ok": true' in proc.stdout


def test_panel_ui_polish_markers_and_strict_crlf():
    raw = (ROOT / "noah/ui/panel.py").read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0, "noah/ui/panel.py должен сохранять строгий CRLF"
    from tests.panel_source import panel_implementation_source
    txt = panel_implementation_source()
    for marker in (
        "headerStatusPill",
        "heroChipBtn",
        "chatTypingBar",
        "self.status_pill",
        "self.hero_model_chip",
        "self.copy_last_btn",
        "self.chat_typing_bar",
        "def _quick_ask_prompt(",
        "def _copy_last_reply(",
        "def _focus_chat_from_island(",
        "chat_focus_requested",
    ):
        assert marker in txt, f"В panel.py отсутствует UI-маркер {marker}"
