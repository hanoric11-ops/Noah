"""Регрессионные тесты улучшенных 3D/2D аватаров и Студии персонажа (PAGE_AVATAR)."""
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


def test_web3d_scene_geometry_and_api_with_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js не установлен в среде теста")

    script = r"""
import fs from 'node:fs';
import vm from 'node:vm';
import * as THREE from './noah/ui/web3d/vendor/three.module.js';

const src = fs.readFileSync('./noah/ui/web3d/scene.js', 'utf8')
  .replace(/import \* as THREE from .*?;/, '')
  .replace(/import \{ GLTFLoader \} from .*?;/, '')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, '');

const makeFakeCtx = () => ({
  fillStyle: '', strokeStyle: '', lineWidth: 1,
  save: () => {}, restore: () => {}, translate: () => {}, scale: () => {},
  createLinearGradient: () => ({ addColorStop: () => {} }),
  createRadialGradient: () => ({ addColorStop: () => {} }),
  fillRect: () => {}, beginPath: () => {}, arc: () => {},
  fill: () => {}, moveTo: () => {}, lineTo: () => {}, stroke: () => {},
});

class MockWebGLRenderer {
  constructor() { this.outputColorSpace = ''; this.toneMapping = 0; this.toneMappingExposure = 1; }
  setPixelRatio() {} setSize() {} setClearColor() {} render() {}
}
const MockTHREE = Object.create(THREE);
MockTHREE.WebGLRenderer = MockWebGLRenderer;
MockTHREE.PMREMGenerator = class {
  compileEquirectangularShader() {}
  fromScene() { return { texture: new THREE.Texture() }; }
  dispose() {}
};

const ctx = vm.createContext({
  THREE: MockTHREE,
  GLTFLoader: class { register() {} },
  VRMLoaderPlugin: class {},
  VRMUtils: { deepDispose() {}, removeUnnecessaryVertices() {}, removeUnnecessaryJoints() {}, rotateVRM0() {} },
  document: {
    getElementById: () => ({ width: 320, height: 320, style: {} }),
    createElement: () => ({ width: 256, height: 256, getContext: makeFakeCtx }),
  },
  window: {
    devicePixelRatio: 1, innerWidth: 320, innerHeight: 320,
    location: { search: '?style=android' },
    addEventListener: () => {},
  },
  performance: { now: () => 0 },
  requestAnimationFrame: () => {},
  URLSearchParams, console, Math, Number, String, Boolean, Object, Array,
});
vm.runInContext(src, ctx, { filename: 'scene.js' });

const report = {};
for (const style of ['android', 'aria-3d']) {
  vm.runInContext(`
    window.NoahAvatarAPI.setStyle('${style}');
    window.NoahAvatarAPI.setState('thinking');
    window.NoahAvatarAPI.setEmotion('happy');
    window.NoahAvatarAPI.setSpeaking(true, 0.75);
    window.NoahAvatarAPI.setPointer(0.6, -0.2);
    window.NoahAvatarAPI.triggerNod();
    window.NoahAvatarAPI.setCameraMode('bust');
    window.NoahAvatarAPI.setCameraMode('full');
    window.NoahAvatarAPI.setCameraMode('portrait');
    stepLiveness(0.8, 0.016);
  `, ctx);
  const stats = vm.runInContext(`(() => {
    let meshes = 0, tris = 0;
    activeRoot.traverse((o) => {
      if (o.isMesh && o.geometry) {
        meshes += 1;
        tris += o.geometry.index ? o.geometry.index.count / 3 : o.geometry.attributes.position.count / 3;
      }
    });
    activeRoot.updateMatrixWorld(true);
    const eyeWorld = new THREE.Vector3();
    builtinRig.eyeL.eyeball.getWorldPosition(eyeWorld);
    return {
      meshes, tris,
      femalePreset: Boolean(builtinRig.femalePreset),
      hasEyelids: Boolean(builtinRig.eyeL && builtinRig.eyeR && builtinRig.eyeL.topLid && builtinRig.eyeR.topLid),
      eyeWorldZ: Number(eyeWorld.z.toFixed(4)),
      camZ: Number(camera.position.z.toFixed(3)),
    };
  })()`, ctx);
  report[style] = stats;
}
console.log(JSON.stringify(report));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    rep = json.loads(r.stdout.strip().splitlines()[-1])
    for style in ("android", "aria-3d"):
        st = rep[style]
        assert st["meshes"] >= 20
        assert st["tris"] >= 10_000
        assert st["hasEyelids"] is True
        assert st["eyeWorldZ"] > 0.10
        assert st["camZ"] > 1.3
    assert rep["android"]["femalePreset"] is False
    assert rep["aria-3d"]["femalePreset"] is True


def test_avatar_widget_transparency_size_camera_and_aria_2d():
    saved = {k: sys.modules.get(k) for k in list(sys.modules) if k.startswith("PySide6")}
    try:
        ps_mod = types.ModuleType("PySide6")
        qt_core = types.ModuleType("PySide6.QtCore")
        qt_gui = types.ModuleType("PySide6.QtGui")
        qt_widgets = types.ModuleType("PySide6.QtWidgets")

        class _Qt:
            FramelessWindowHint = 1
            WindowStaysOnTopHint = 2
            Tool = 4
            WA_TranslucentBackground = 8
            WA_NoSystemBackground = 16
            WA_OpaquePaintEvent = 32
            NoPen = 64
            Antialiasing = 128
            SmoothPixmapTransform = 256
            SolidLine = 512
            RoundCap = 1024
            NoBrush = 2048
            transparent = 4096

        class _Sig:
            def emit(self, *_a):
                pass

            def connect(self, *_a):
                pass

        class _Timer:
            def __init__(self, *_a, **_k):
                self.timeout = types.SimpleNamespace(connect=lambda _fn: None)

            def start(self, *_a):
                pass

            def stop(self):
                pass

        class _Region:
            Ellipse = 1

            def __init__(self, *_a):
                pass

            def __or__(self, _other):
                return self

        class _Widget:
            def __init__(self, *_a, **_k):
                self._w, self._h = 150, 150
                self._attrs = {}
                self._autofill = True

            def setWindowFlags(self, *_a):
                pass

            def setAttribute(self, k, v=True):
                self._attrs[k] = v

            def setAutoFillBackground(self, v):
                self._autofill = bool(v)

            def setMouseTracking(self, *_a):
                pass

            def setFixedSize(self, w, h):
                self._w, self._h = w, h

            def width(self):
                return self._w

            def height(self):
                return self._h

            def clearMask(self):
                pass

            def setMask(self, *_a):
                pass

            def update(self):
                pass

            def hide(self):
                pass

            def show(self):
                pass

        qt_core.Qt = _Qt
        qt_core.QPoint = lambda x=0, y=0: (x, y)
        qt_core.QPointF = lambda x=0, y=0: (x, y)
        qt_core.QRectF = lambda *a: a
        qt_core.QTimer = _Timer
        qt_core.Signal = _Sig
        qt_gui.QColor = lambda *a: a
        qt_gui.QPainter = object
        qt_gui.QPen = lambda *a: a
        qt_gui.QBrush = lambda *a: a
        qt_gui.QLinearGradient = object
        qt_gui.QPainterPath = object
        qt_gui.QRegion = _Region
        qt_gui.QPixmap = object
        qt_gui.QRadialGradient = object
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

        av = av_mod.Avatar(size=180, fps=20, renderer="qpainter", embedded=True, camera_mode="bust")
        assert av.width() == 180 and av.height() == 180
        assert av._attrs.get(_Qt.WA_NoSystemBackground) is True
        assert av._attrs.get(_Qt.WA_OpaquePaintEvent) is False
        assert av._autofill is False
        av.set_size(240)
        assert av.width() == 240 and av.height() == 240
        av.set_camera_mode("full")
        assert av.animation_snapshot()["camera_mode"] == "full"
        assert av.set_style("aria-3d") is True
        av.trigger_nod()
        assert hasattr(av, "_paint_aria_2d")
    finally:
        sys.modules.pop("noah.ui.avatar", None)
        for k in list(sys.modules):
            if k.startswith("PySide6"):
                sys.modules.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v


def test_avatar_lib_download_glb_key_fallback_and_gallery_metadata(monkeypatch, tmp_path):
    from noah.ui import avatar_lib as alib
    import noah.dlman as dlman

    calls: list[tuple[str, str]] = []

    def fake_download(key, url, dst, **_kw):
        calls.append((key, url))
        if url.endswith("/samurai.glb"):
            raise RuntimeError("404 Not Found")
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_bytes(b"GLB" * 5000)
        return Path(dst)

    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path)
    monkeypatch.setattr(dlman, "download", fake_download)

    out = alib.download_model("samurai", variant="glb")
    assert out.exists() and out.stat().st_size > 10_000
    assert any(u.endswith("/samurai.glb") for _, u in calls)
    assert any(u.endswith("/samurai-light.glb") for _, u in calls)

    rows = alib.list_models()
    assert len(rows) >= 40
    valid_groups = {gid for gid, _ in alib.GALLERY_CATEGORIES}
    for r in rows:
        assert r.get("ui_group") in valid_groups
        assert r.get("ui_badge")


def test_render_sprites_concatenates_meshes_and_uses_y_rotation():
    src = (ROOT / "noah" / "ui" / "render_sprites.py").read_text(encoding="utf-8")
    assert "scene.dump(concatenate=True)" in src
    assert "trimesh.util.concatenate" in src
    assert "rotation_matrix(math.radians(cam_angle), [0, 1, 0])" in src
    assert "apply_rotation([0, 0" not in src


def test_panel_avatar_studio_page_and_config_crlf():
    from noah import config as cfgmod
    from noah import i18n as i18nmod

    assert cfgmod.DEFAULTS["ui"]["avatar_camera"] == "portrait"
    for lang in i18nmod.SUPPORTED_LANGUAGES:
        val = i18nmod.tr("nav.avatar", lang)
        assert val and val != "nav.avatar"

    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n")
    text = raw.decode("utf-8")
    ast.parse(text)
    for marker in (
        "PAGE_AVATAR",
        '20: "nav.avatar"',
        "def _avatar_page(",
        "def _rebuild_avatar_gallery(",
        "def _on_avatar_size_changed(",
        "def _on_avatar_camera_changed(",
        "def _sync_avatar_preview(",
        "openGalleryRequested",
        "sizeChanged",
        "cameraModeChanged",
    ):
        assert marker in text
