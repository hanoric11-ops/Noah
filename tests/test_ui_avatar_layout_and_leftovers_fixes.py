"""Регрессионные тесты трёх исправлений после визуальной приёмки:
1. Отсутствие дублирования 3D-аватара (WebEngine + blit/paintEvent и конкурентные загрузки).
2. Отсутствие обрезки тулбаров и комбобоксов (Workflow Builder и плотные строки panel.py).
3. Полный скан хвостов без потолка 40/20/30 + выборочная карантинная очистка чекбоксами.
"""
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_leftovers_scan_and_clean_have_no_artificial_cap(tmp_path, monkeypatch):
    from noah.actions import cleanup as cln

    monkeypatch.setattr(cln, "app_data_dir", lambda: str(tmp_path / "_data"))

    app_root = tmp_path / "appdata"
    app_root.mkdir()
    old_ts = time.time() - 35 * 86400
    created_paths: list[str] = []

    for i in range(48):
        d = app_root / f"OrphanVendorApp_{i:02d}"
        d.mkdir()
        fp = d / "cache.dat"
        fp.write_bytes(b"x" * 128)
        os.utime(fp, (old_ts, old_ts))
        os.utime(d, (old_ts, old_ts))
        created_paths.append(str(d))

    tails = cln.find_leftover_tails(
        roots=[str(app_root)],
        installed_names=[],
        min_age_days=14,
        include_registry=False,
    )
    assert len(tails) == 48

    report = cln.cleanup_leftovers_scan(
        min_age_days=14,
        roots=[str(app_root)],
        installed_names=[],
    )
    assert "48." in report
    assert "OrphanVendorApp_47" in report

    to_clean = created_paths[:35]
    res = cln.cleanup_leftovers_clean(
        paths=to_clean,
        quarantine=True,
        allowed_roots=[str(app_root)],
    )
    assert "Очищено хвостов: 35" in res
    for p in to_clean:
        assert not Path(p).exists()
    for p in created_paths[35:]:
        assert Path(p).exists()

    q_zips = list((tmp_path / "_data" / "quarantine").glob("leftover_*.zip"))
    assert len(q_zips) == 35


def test_core_leftovers_scan_and_selective_clean_payload(tmp_path, monkeypatch):
    from noah.core import _process_bus_message
    from noah.actions import cleanup as cln

    monkeypatch.setattr(cln, "app_data_dir", lambda: str(tmp_path / "_data"))
    app_root = tmp_path / "roaming"
    app_root.mkdir()
    monkeypatch.setattr(cln, "_leftover_app_roots", lambda roots=None: [app_root.resolve()])
    monkeypatch.setattr(cln, "_collect_installed_tokens", lambda extra_names=None: set())
    monkeypatch.setattr(cln, "_find_registry_leftovers", lambda installed, max_items=None: [])

    old_ts = time.time() - 40 * 86400
    dirs: list[Path] = []
    for i in range(45):
        d = app_root / f"LegacyApp_{i:02d}"
        d.mkdir()
        f = d / "state.bin"
        f.write_bytes(b"data" * 16)
        os.utime(f, (old_ts, old_ts))
        os.utime(d, (old_ts, old_ts))
        dirs.append(d)

    class _Bus:
        def __init__(self):
            self.sent = []

        def send(self, msg):
            self.sent.append(msg)

    class _Core:
        _config = {}
        _mind = None

    bus = _Bus()
    core = _Core()

    _process_bus_message(core, bus, {"type": "security.action", "action": "leftovers_scan"})
    scan_msg = bus.sent[-1]
    assert scan_msg["type"] == "security.result"
    assert len(scan_msg["leftover_paths"]) == 45
    assert len(scan_msg["leftover_items"]) == 45
    assert all("name" in it and "size" in it for it in scan_msg["leftover_items"])

    chosen = [str(dirs[0]), str(dirs[3])]
    _process_bus_message(core, bus, {
        "type": "security.action",
        "action": "leftovers_clean",
        "paths": chosen,
    })
    clean_msg = bus.sent[-1]
    assert clean_msg["action"] == "leftovers_clean"
    assert set(clean_msg["cleaned_paths"]) == set(chosen)
    assert not dirs[0].exists() and not dirs[3].exists()
    assert dirs[1].exists() and dirs[2].exists()


def test_scene_js_single_active_model_on_concurrent_and_repeated_set_style():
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
let mockMs = 0;
globalThis.window = globalThis;
globalThis.self = globalThis;
globalThis.location = { search: '?style=aria-3d' };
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
globalThis.performance = { now: () => mockMs };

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

let loadCount = 0;
GLTFLoader.prototype.loadAsync = async function(url) {
  loadCount += 1;
  let u = String(url);
  if (u.startsWith('/builtin-models/')) u = 'models/' + u.slice('/builtin-models/'.length);
  else u = u.replace(/^\.?\//, '');
  const fp = path.join(root, u);
  const buf = fs.readFileSync(fp);
  return await this.parseAsync(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength), path.dirname(fp) + '/');
};

const rawSrc = fs.readFileSync(path.join(root, 'scene.js'), 'utf8')
  .replace(/import \* as THREE from .*?;/, 'const THREE = globalThis.__THREE__;')
  .replace(/import \{ GLTFLoader \} from .*?;/, 'const { GLTFLoader } = globalThis.__ADDONS__;')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, 'const { VRMLoaderPlugin, VRMUtils } = globalThis.__THREE_VRM__;')
  + '\nglobalThis.__PROBE__ = () => ({ scene, activeRoot, groundShadow, autoRigStaticHumanoid });\n';

vm.runInThisContext(rawSrc, { filename: 'scene.js' });
const api = globalThis.window.NoahAvatarAPI;
const probe = globalThis.__PROBE__;

const rSame = await api.setStyle('aria-3d');
const beforeRepeated = loadCount;
const rReused = await api.setStyle('aria-3d');
const afterRepeated = loadCount;

const [rFirst, rSecond] = await Promise.all([
  api.setStyle('android'),
  api.setStyle('seed-san'),
]);

const st = api.getStats();
const p = probe();
const nonLightNonCam = p.scene.children.filter((c) => !c.isLight && !c.isCamera);

// Проверка autoRigStaticHumanoid на идемпотентность (__autoRigged)
const staticGroup = new THREE.Group();
const geom = new THREE.BoxGeometry(0.4, 1.6, 0.25, 4, 8, 2);
const mesh = new THREE.Mesh(geom, new THREE.MeshStandardMaterial());
mesh.position.y = 0.8;
staticGroup.add(mesh);
const rig1 = p.autoRigStaticHumanoid(staticGroup);
const skinnedChildren = staticGroup.children.filter((c) => c.isSkinnedMesh);
const rig2 = p.autoRigStaticHumanoid(staticGroup);

// Проверка captureFrame со сдвигом времени (>28ms)
mockMs = 120;
const frameUrl = api.captureFrame();

console.log(JSON.stringify({
  rSameOk: Boolean(rSame && rSame.ok),
  reusedFlag: Boolean(rReused && rReused.reused),
  noDuplicateParse: beforeRepeated === afterRepeated,
  rFirstCancelled: Boolean(rFirst && rFirst.cancelled),
  rSecondOk: Boolean(rSecond && rSecond.ok),
  finalStyle: st.style,
  nonLightNonCamCount: nonLightNonCam.length,
  hasActiveRootInScene: nonLightNonCam.includes(p.activeRoot),
  rig1,
  rig2,
  skinnedCount: skinnedChildren.length,
  autoRiggedFlag: Boolean(skinnedChildren[0]?.userData?.__autoRigged),
  hasFrameUrl: frameUrl.startsWith('data:image/'),
}));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    data = json.loads(r.stdout.strip().splitlines()[-1])
    assert data["rSameOk"] is True
    assert data["reusedFlag"] is True
    assert data["noDuplicateParse"] is True
    assert data["rFirstCancelled"] is True
    assert data["rSecondOk"] is True
    assert data["finalStyle"] == "seed-san"
    # В scene может быть только activeRoot + groundShadow (+ опционально vrmLookTarget), но не старая модель
    assert 2 <= data["nonLightNonCamCount"] <= 3
    assert data["hasActiveRootInScene"] is True
    assert data["rig1"] is True and data["rig2"] is False
    assert data["skinnedCount"] == 1 and data["autoRiggedFlag"] is True
    assert data["hasFrameUrl"] is True


def test_avatar_py_compositing_and_initial_style_contract():
    avatar_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    tree = ast.parse(avatar_src)
    init_args: list[str] = []
    methods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Avatar":
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    methods.add(item.name)
                    if item.name == "__init__":
                        init_args = [a.arg for a in item.args.args]
    assert "style" in init_args
    assert "_apply_web_view_surface" in methods
    assert "QRegion(-10, -10, 1, 1)" in avatar_src
    assert "WA_DontShowOnScreen" in avatar_src
    assert "self._load_style(style)" in avatar_src
    assert "self._web_frame = None" in avatar_src


def test_panel_py_adaptive_layouts_and_leftover_checklist_markers():
    panel_src = (ROOT / "noah" / "ui" / "panel.py").read_text(encoding="utf-8")
    panel_src += "\n" + (ROOT / "noah" / "ui" / "panel_avatar_mixin.py").read_text(encoding="utf-8")
    panel_src += "\n" + (ROOT / "noah" / "ui" / "panel_knowledge_mixin.py").read_text(encoding="utf-8")
    for marker in (
        "wf_row = FlowLayout(margin=0, spacing=8)",
        "self.wf_tpl_cmb.setSizeAdjustPolicy(QComboBox.AdjustToContents)",
        "self.wf_tpl_cmb.setMinimumWidth(240)",
        "ghead = FlowLayout(margin=0, spacing=8)",
        "agrow = FlowLayout(margin=0, spacing=8)",
        "_vdiag_row = FlowLayout(margin=0, spacing=8)",
        "_rl_row = FlowLayout(margin=0, spacing=8)",
        "_jrow = FlowLayout(margin=0, spacing=8)",
        "srow = FlowLayout(margin=0, spacing=8)",
        "self.sec_leftovers_box = QWidget()",
        "self.sec_leftovers_list = QListWidget()",
        "self.btn_sec_leftovers_all = QPushButton(",
        "self.btn_sec_leftovers_none = QPushButton(",
        "self.lbl_sec_leftovers_summary = QLabel(",
        "def _sec_leftovers_populate(",
        "def _sec_leftovers_select_all(",
        "style=_cfg_style,",
    ):
        assert marker in panel_src, f"В panel.py не найден маркер исправления: {marker}"
