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
import { registerHooks } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { pathToFileURL } from 'node:url';

const root = path.resolve('./noah/ui/web3d');
const vendor = path.join(root, 'vendor');
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'three') return { url: pathToFileURL(path.join(vendor, 'three.module.js')).href, shortCircuit: true };
    if (specifier.startsWith('three/addons/')) return { url: pathToFileURL(path.join(vendor, 'jsm', specifier.slice('three/addons/'.length))).href, shortCircuit: true };
    if (specifier === '@pixiv/three-vrm') return { url: pathToFileURL(path.join(vendor, 'three-vrm.module.min.js')).href, shortCircuit: true };
    return nextResolve(specifier, context);
  },
});

const THREE = await import('three');
const { GLTFLoader } = await import('three/addons/loaders/GLTFLoader.js');
const ThreeVRM = await import('@pixiv/three-vrm');

const fake2d = {
  createRadialGradient() { return { addColorStop() {} }; },
  createLinearGradient() { return { addColorStop() {} }; },
  fillRect() {}, clearRect() {}, beginPath() {}, arc() {}, fill() {}, stroke() {},
};
const fakeCanvas = {
  width: 320, height: 320, style: {}, clientWidth: 320, clientHeight: 320,
  addEventListener() {},
  getContext(k) { return k === '2d' ? fake2d : {}; },
  toDataURL() { return 'data:image/png;base64,AA=='; },
};
globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.location = { search: '?style=android' };
globalThis.document = {
  body: { classList: { add() {} }, appendChild() {}, style: {} },
  getElementById: () => fakeCanvas,
  createElement: (t) => t === 'canvas' ? { ...fakeCanvas, style: {} } : { style: {}, classList: { add() {} }, addEventListener() {}, appendChild() {} },
};
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {};
globalThis.innerWidth = 320; globalThis.innerHeight = 320; globalThis.devicePixelRatio = 1;
globalThis.addEventListener = () => {}; globalThis.removeEventListener = () => {};
globalThis.createImageBitmap = async () => ({ width: 16, height: 16, close() {} });

globalThis.__THREE__ = {
  ...THREE,
  WebGLRenderer: class {
    constructor(o) { this.domElement = o.canvas || fakeCanvas; this.shadowMap = {}; this.outputColorSpace = THREE.SRGBColorSpace; }
    setPixelRatio() {} setSize() {} setClearColor() {} render() {} dispose() {} getContext() { return {}; }
  },
  PMREMGenerator: class { fromScene() { return { texture: new THREE.Texture() }; } dispose() {} },
};
globalThis.__ADDONS__ = { GLTFLoader };
globalThis.__THREE_VRM__ = ThreeVRM;

GLTFLoader.prototype.loadAsync = async function(url) {
  let u = String(url);
  if (u.startsWith('/builtin-models/')) u = 'models/' + u.slice('/builtin-models/'.length);
  else u = u.replace(/^\.?\//, '');
  const fp = path.join(root, u);
  const buf = fs.readFileSync(fp);
  return await this.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), path.dirname(fp) + '/');
};

const src = fs.readFileSync(path.join(root, 'scene.js'), 'utf8')
  .replace(/import \* as THREE from .*?;/, 'const THREE = globalThis.__THREE__;')
  .replace(/import \{ GLTFLoader \} from .*?;/, 'const { GLTFLoader } = globalThis.__ADDONS__;')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, 'const { VRMLoaderPlugin, VRMUtils } = globalThis.__THREE_VRM__;')
  + '\nglobalThis.__SCENE_PROBE__ = () => ({ camera, stepLiveness });\n';

vm.runInThisContext(src, { filename: 'scene.js' });
const api = globalThis.window.NoahAvatarAPI;
const probe = globalThis.__SCENE_PROBE__();

const report = {};
for (const style of ['android', 'aria-3d', 'seed-san', 'cat-cc0', 'dragon-cc0']) {
  await api.setStyle(style);
  api.setState('thinking');
  api.setEmotion('happy');
  api.setSpeaking(true, 0.75);
  api.setPointer(0.6, -0.2);
  api.triggerNod();
  api.setCameraMode('bust');
  api.setCameraMode('full');
  api.setCameraMode('portrait');
  probe.stepLiveness(0.8, 0.016);
  const s = api.getStats();
  report[style] = {
    mode: s.mode,
    tris: s.triangles,
    hasBones: s.hasBones,
    bonesCount: s.bonesCount,
    camZ: Number(probe.camera.position.z.toFixed(3)),
    hasCapture: typeof api.captureFrame === 'function',
  };
}
console.log(JSON.stringify(report));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    rep = json.loads(r.stdout.strip().splitlines()[-1])
    assert rep["android"]["mode"] == "glb" and rep["android"]["tris"] >= 3000 and rep["android"]["bonesCount"] >= 20
    assert rep["aria-3d"]["mode"] == "vrm" and rep["aria-3d"]["tris"] >= 20000 and rep["aria-3d"]["hasBones"] is True
    assert rep["seed-san"]["mode"] == "vrm" and rep["cat-cc0"]["mode"] == "glb" and rep["dragon-cc0"]["mode"] == "glb"
    assert all(st["hasCapture"] and st["camZ"] > 0.3 for st in rep.values())


def test_web3d_humanoid_autorig_and_skeletal_motion_with_node():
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

class MockWebGLRenderer {
  constructor() { this.outputColorSpace = ''; this.toneMapping = 0; this.toneMappingExposure = 1; this.shadowMap = {}; this.domElement = { toDataURL: () => '' }; }
  setPixelRatio() {} setSize() {} setClearColor() {} render() {} getContext() { return {}; }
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
  VRMUtils: { deepDispose() {}, removeUnnecessaryVertices() {}, removeUnnecessaryJoints() {}, combineSkeletons() {}, rotateVRM0() {} },
  document: {
    body: { classList: { add: () => {} } },
    getElementById: () => ({ width: 320, height: 320, style: {} }),
    createElement: () => ({ width: 256, height: 256, getContext: () => ({
      fillStyle: '', strokeStyle: '', lineWidth: 1,
      save: () => {}, restore: () => {}, translate: () => {}, scale: () => {},
      createLinearGradient: () => ({ addColorStop: () => {} }),
      createRadialGradient: () => ({ addColorStop: () => {} }),
      fillRect: () => {}, beginPath: () => {}, arc: () => {},
      fill: () => {}, moveTo: () => {}, lineTo: () => {}, stroke: () => {},
    }) }),
  },
  window: {
    devicePixelRatio: 1, innerWidth: 320, innerHeight: 320,
    location: { search: '?style=android' },
    addEventListener: () => {},
  },
  performance: { now: () => 0 },
  requestAnimationFrame: () => {},
  URLSearchParams, console, Math, Number, String, Boolean, Object, Array, Float32Array, Uint16Array,
});
vm.runInContext(src, ctx, { filename: 'scene.js' });

const out = vm.runInContext(`(() => {
  // А. Статический A-pose GLB без костей -> авто-риггинг
  const human = new THREE.Group();
  const addPart = (w, h, d, x, y, z, rz=0) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d, 4, 8, 4), new THREE.MeshStandardMaterial());
    m.position.set(x, y, z);
    m.rotation.z = rz;
    human.add(m);
  };
  addPart(0.22, 0.24, 0.16, 0, 1.52, 0);
  addPart(0.32, 0.56, 0.20, 0, 1.08, 0);
  addPart(0.12, 0.78, 0.12, 0.12, 0.40, 0);
  addPart(0.12, 0.78, 0.12, -0.12, 0.40, 0);
  addPart(0.10, 0.58, 0.10, 0.34, 1.12, 0, 0.68);
  addPart(0.10, 0.58, 0.10, -0.34, 1.12, 0, -0.68);

  clearModel();
  activeRoot = human;
  state.mode = 'glb';
  normalizeExternalRoot(activeRoot);
  const autoOk = autoRigStaticHumanoid(activeRoot);
  glbRig = bindGlbSkeleton(activeRoot, true);
  scene.add(activeRoot);

  let skinnedCount = 0;
  let badWeightVerts = 0;
  activeRoot.traverse((o) => {
    if (o.isSkinnedMesh) {
      skinnedCount += 1;
      const wAttr = o.geometry.attributes.skinWeight;
      for (let i = 0; i < wAttr.count; i += 1) {
        const s = wAttr.getX(i) + wAttr.getY(i) + wAttr.getZ(i) + wAttr.getW(i);
        if (Math.abs(s - 1.0) > 1e-3) badWeightVerts += 1;
      }
    }
  });

  const vecDir = (a, b) => {
    activeRoot.updateMatrixWorld(true);
    const pA = new THREE.Vector3(), pB = new THREE.Vector3();
    a.node.getWorldPosition(pA);
    b.node.getWorldPosition(pB);
    return pB.sub(pA).normalize();
  };
  const relaxedL = vecDir(glbRig.bones.armL, glbRig.bones.handL);

  state.speaking = true; state.speakLevel = 0.9;
  stepLiveness(1.2, 0.016);
  const speakHand = new THREE.Vector3();
  activeRoot.updateMatrixWorld(true);
  glbRig.bones.handL.node.getWorldPosition(speakHand);

  const beforeY = Number(activeRoot.position.y.toFixed(4));
  state.speaking = false; state.aiState = 'thinking';
  stepLiveness(2.0, 0.016);
  const thinkHandR = new THREE.Vector3();
  activeRoot.updateMatrixWorld(true);
  glbRig.bones.handR.node.getWorldPosition(thinkHandR);
  const afterY = Number(activeRoot.position.y.toFixed(4));
  const groundBox = new THREE.Box3().setFromObject(activeRoot);

  // Б. Проверка buildClipController: статичные/Death клипы отсеиваются
  const staticClip = new THREE.AnimationClip('Idle_Broken', 1.0, [
    new THREE.QuaternionKeyframeTrack('.quaternion', [0, 1], [0,0,0,1, 0,0,0,1]),
  ]);
  const realWalk = new THREE.AnimationClip('Walk', 1.2, [
    new THREE.QuaternionKeyframeTrack('.quaternion', [0, 1.2], [0,0,0,1, 0,0.4,0,0.916]),
  ]);
  const realIdle = new THREE.AnimationClip('Idle_Standing', 2.0, [
    new THREE.QuaternionKeyframeTrack('.quaternion', [0, 2.0], [0,0,0,1, 0,0.2,0,0.979]),
  ]);
  const mx = new THREE.AnimationMixer(activeRoot);
  const ctrl = buildClipController([staticClip, realWalk, realIdle], mx);

  return {
    autoOk,
    skinnedCount,
    badWeightVerts,
    bonesCount: Object.keys(glbRig.bones).length,
    relaxedLY: Number(relaxedL.y.toFixed(3)),
    speakHandZ: Number(speakHand.z.toFixed(3)),
    speakHandY: Number(speakHand.y.toFixed(3)),
    thinkHandRY: Number(thinkHandR.y.toFixed(3)),
    thinkHandRZ: Number(thinkHandR.z.toFixed(3)),
    rootStationaryY: Math.abs(afterY - beforeY) < 1e-6,
    worldMinY: Number(groundBox.min.y.toFixed(3)),
    ctrlIdleName: ctrl && ctrl.actions.idle ? ctrl.actions.idle.getClip().name : '',
    ctrlWalkName: ctrl && ctrl.actions.walk ? ctrl.actions.walk.getClip().name : '',
  };
})()`, ctx);
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node humanoid probe failed: {r.stderr}"
    res = json.loads(r.stdout.strip().splitlines()[-1])
    assert res["autoOk"] is True
    assert res["skinnedCount"] == 6
    assert res["badWeightVerts"] == 0
    assert res["bonesCount"] == 22
    assert res["relaxedLY"] < -0.75
    assert res["speakHandZ"] > 0.15 and res["speakHandY"] > 0.90
    assert res["thinkHandRY"] > 1.15 and res["thinkHandRZ"] > 0.15
    assert res["rootStationaryY"] is True
    assert abs(res["worldMinY"]) < 0.05
    assert res["ctrlIdleName"] == "Idle_Standing"
    assert res["ctrlWalkName"] == "Walk"


def test_avatar_lib_glb_skeleton_detection_and_rigged_upgrade(monkeypatch, tmp_path):
    import struct
    from noah.ui import avatar_lib as alib
    import noah.dlman as dlman

    def _make_glb(path: Path, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        pad = (4 - len(raw) % 4) % 4
        raw += b" " * pad
        hdr = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(raw))
        chdr = struct.pack("<II", len(raw), 0x4E4F534A)
        path.write_bytes(hdr + chdr + raw)

    static_glb = tmp_path / "cyborg_static.glb"
    rigged_glb = tmp_path / "cyborg_rigged.glb"
    _make_glb(static_glb, {"asset": {"version": "2.0"}, "nodes": [{"name": "Mesh"}]})
    _make_glb(rigged_glb, {"asset": {"version": "2.0"}, "skins": [{"joints": [0]}]})

    assert alib.glb_has_skeleton(static_glb) is False
    assert alib.glb_has_skeleton(rigged_glb) is True

    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path)
    calls: list[tuple[str, str, bool]] = []

    def fake_download(key, url, dst, **kw):
        calls.append((key, url, bool(kw.get("force"))))
        raise RuntimeError("404 Not Found")

    monkeypatch.setattr(dlman, "download", fake_download)
    with pytest.raises(RuntimeError):
        alib.download_model("cyborg", variant="rigged", force=True, only_variant=True)
    assert len(calls) == 1
    assert calls[0][1].endswith("/cyborg-rigged.glb")
    assert calls[0][2] is True

    panel_src = (ROOT / "noah" / "ui" / "panel.py").read_text(encoding="utf-8")
    for mixin in ("panel_window_mixin.py", "panel_accounts_mixin.py", "panel_files_mixin.py",
                  "panel_support_mixin.py", "panel_knowledge_mixin.py", "panel_avatar_mixin.py"):
        panel_src += "\n" + (ROOT / "noah" / "ui" / mixin).read_text(encoding="utf-8")
    assert '("rigged", "light", "glb")' in panel_src
    assert "glb_has_skeleton" in panel_src or "model_has_skeleton" in panel_src
    assert "Кибер-Андроид" in panel_src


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
            NoDropShadowWindowHint = 8192
            WA_TranslucentBackground = 8
            WA_NoSystemBackground = 16
            WA_OpaquePaintEvent = 32
            WA_TransparentForMouseEvents = 16384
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
        assert hasattr(av, "_draw_portrait_2d")
        assert hasattr(av, "_draw_minimal_badge")
        assert hasattr(av_mod, "_enable_mouse_passthrough")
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


def test_web3d_orbit_and_avatar_actions_and_docs(tmp_path, monkeypatch):
    scene_src = (ROOT / "noah" / "ui" / "web3d" / "scene.js").read_text(encoding="utf-8")
    assert "setOrbit(" in scene_src
    assert "resetOrbit(" in scene_src

    avatar_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    assert "def reset_orbit(" in avatar_src
    assert "_push_web3d_orbit" in avatar_src

    from noah.actions import avatar as av_act
    from noah.ui import avatar_lib as alib

    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "avatars" / "manifest.json")

    sam = tmp_path / "avatars" / "samurai.glb"
    sam.parent.mkdir(parents=True, exist_ok=True)
    sam.write_bytes(b"glTF" + b"\x00" * 16_000)
    txt = av_act.avatar_list()
    assert "android) — ✓ готов" in txt
    assert "aria-3d) — ✓ готов" in txt
    assert "samurai) — ✓ готов (3D" in txt

    vrm = tmp_path / "hero.vrm"
    vrm.write_bytes(b"glTF" + b"\x00" * 16_000)
    add_msg = av_act.avatar_add_file(str(vrm))
    assert "Web3D" in add_msg and "avatar_select" in add_msg

    for doc in ("README.md", "README.en.md", "docs/AVATARS.md"):
        dtxt = (ROOT / doc).read_text(encoding="utf-8")
        assert "aria-3d" in dtxt or "Astral" in dtxt
        assert "Connor RK900" not in dtxt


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
    for mixin in ("panel_window_mixin.py", "panel_accounts_mixin.py", "panel_files_mixin.py",
                  "panel_support_mixin.py", "panel_knowledge_mixin.py", "panel_avatar_mixin.py"):
        text += "\n" + (ROOT / "noah" / "ui" / mixin).read_text(encoding="utf-8")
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
