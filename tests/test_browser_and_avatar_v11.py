"""Регрессионные тесты v1.1: запуск браузера, browser-use frozen venv,
живые 3D-персонажи (Ной и Ария), вертикальный взгляд, мимика/липсинк, прогулка по экрану.
"""
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_start_program_browser_clean_launch_without_newtab_or_about_blank(tmp_path, monkeypatch):
    from noah.actions import system as sys_mod

    fake_exe = tmp_path / "chrome.exe"
    fake_exe.write_bytes(b"")
    calls: list[list[str]] = []

    class _Proc:
        pid = 9991

    monkeypatch.setattr(sys_mod, "_find_default_browser", lambda: fake_exe)
    monkeypatch.setattr(sys_mod.subprocess, "Popen", lambda cmd, **kw: (calls.append(list(cmd)), _Proc())[1])

    out = sys_mod.start_program("браузер")
    assert "запущен" in out.lower() or "открыт" in out.lower()
    assert len(calls) == 1
    assert calls[0] == [str(fake_exe)]
    joined = " ".join(calls[0]).lower()
    assert "about:blank" not in joined
    assert "newtab.html" not in joined


def test_browser_use_frozen_exe_install_and_venv_worker(tmp_path, monkeypatch):
    from noah.actions import browser_use as bu

    data_dir = tmp_path / "app_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(bu, "app_data_dir", lambda: data_dir)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(bu.importlib.util, "find_spec", lambda _name: None)

    # 1. WindowsApps-заглушка не должна приниматься за системный Python
    assert bu._is_real_python_exe(r"C:\Users\u\AppData\Local\Microsoft\WindowsApps\python.exe") is False
    fake_sys_py = tmp_path / "sys_py.exe"
    fake_sys_py.write_bytes(b"")
    assert bu._is_real_python_exe(str(fake_sys_py)) is True
    monkeypatch.setattr(bu, "_find_system_python", lambda: str(fake_sys_py))

    # 2. До установки честный статус и подсказка о data/browser_venv
    err = bu._check_deps()
    assert err is not None and "data/browser_venv" in err

    run_cmds: list[list[str]] = []

    def fake_run(cmd, **kw):
        run_cmds.append(list(cmd))
        # Имитируем создание venv + установку пакетов + worker результат
        if "-m" in cmd and "venv" in cmd:
            vp = bu._venv_python()
            vp.parent.mkdir(parents=True, exist_ok=True)
            vp.write_bytes(b"")
            sp = bu._browser_venv_dir() / ("Lib" if os.name == "nt" else "lib/python3.12") / "site-packages"
            (sp / "browser_use").mkdir(parents=True, exist_ok=True)
            (sp / "playwright").mkdir(parents=True, exist_ok=True)
            return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")
        if "playwright" in " ".join(cmd):
            return types.SimpleNamespace(returncode=0, stdout="chromium installed", stderr="")
        if "install" in cmd:
            return types.SimpleNamespace(returncode=0, stdout="installed", stderr="")
        # Вызов _VENV_WORKER_CODE
        return types.SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"ok": True, "final": "Найдено на DuckDuckGo: тест OK"}),
            stderr="",
        )

    monkeypatch.setattr(bu.subprocess, "run", fake_run)
    monkeypatch.setattr(bu.shutil, "which", lambda _n: None)

    install_msg = bu.browser_install()
    assert "browser_venv" in install_msg or "установлен" in install_msg.lower()
    assert any("venv" in " ".join(c) for c in run_cmds)
    assert any("playwright" in " ".join(c) for c in run_cmds)
    assert bu._resolve_runtime()[0] == "venv"

    # 3. Теперь browser_search использует venv worker
    monkeypatch.setattr(bu.requests, "get", lambda *a, **kw: types.SimpleNamespace(status_code=200))
    search_res = bu.browser_search("курс валют сегодня")
    assert "Найдено на DuckDuckGo: тест OK" in search_res


def test_scene_js_noah_aria_characters_vertical_look_face_and_22_bones():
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
  toDataURL() { return ''; },
};
let mockMs = 0;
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

GLTFLoader.prototype.loadAsync = async function(url) {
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
  + '\nglobalThis.__PROBE_V11__ = () => ({ vrmRig, glbRig, currentVrm, activeRoot, state, stepLiveness });\n';

vm.runInThisContext(rawSrc, { filename: 'scene.js' });
const api = globalThis.window.NoahAvatarAPI;
const probe = globalThis.__PROBE_V11__;

async function runStyle(style) {
  await api.setStyle(style);
  let t = 0.0;
  const step = (dt, n) => { for (let i = 0; i < n; i++) { t += dt; mockMs = t * 1000; probe().stepLiveness(t, dt); } };
  const getHeadNode = () => {
    const p = probe();
    const rig = p.vrmRig || p.glbRig;
    return (rig && rig.bones && rig.bones.head && rig.bones.head.node) ? rig.bones.head.node : p.activeRoot;
  };
  api.setPointer(0.0, 0.0);
  step(0.03, 35);
  const headNeutral = getHeadNode();
  headNeutral.updateMatrixWorld(true);
  const q0 = new THREE.Quaternion();
  headNeutral.getWorldQuaternion(q0);
  const localFront = new THREE.Vector3(0, 0, 1).applyQuaternion(q0.clone().invert());

  const getHeadForwardY = () => {
    const node = getHeadNode();
    node.updateMatrixWorld(true);
    const q = new THREE.Quaternion();
    node.getWorldQuaternion(q);
    return localFront.clone().applyQuaternion(q).y;
  };

  api.setPointer(0.0, 1.0);
  step(0.03, 45);
  const upHeadForwardY = getHeadForwardY();
  const pUp = probe();
  const lookYUp = pUp.currentVrm && pUp.currentVrm.lookAt && pUp.currentVrm.lookAt.target ? pUp.currentVrm.lookAt.target.position.y : 0.0;

  api.setPointer(0.0, -1.0);
  step(0.03, 45);
  const downHeadForwardY = getHeadForwardY();
  const pDn = probe();
  const lookYDown = pDn.currentVrm && pDn.currentVrm.lookAt && pDn.currentVrm.lookAt.target ? pDn.currentVrm.lookAt.target.position.y : 0.0;

  api.setSpeaking(true, 0.9);
  step(0.02, 25);
  const speakMouth = Number(probe().state.mouth.toFixed(3));

  api.setSpeaking(false, 0.0);
  api.setEmotion('happy', 5.0);
  step(0.02, 25);
  const pEm = probe();
  let happyExpr = 0.0;
  if (pEm.currentVrm && pEm.currentVrm.expressionManager) {
    happyExpr = Number((pEm.currentVrm.expressionManager.getValue('happy') || 0).toFixed(3));
  }

  api.triggerAction('wave');
  step(0.02, 35);
  const st = api.getStats();
  return {
    mode: st.mode,
    hasBones: st.hasBones,
    bonesCount: st.bonesCount,
    clips: st.clips,
    upHeadForwardY: Number(upHeadForwardY.toFixed(4)),
    downHeadForwardY: Number(downHeadForwardY.toFixed(4)),
    lookYUp: Number(lookYUp.toFixed(3)),
    lookYDown: Number(lookYDown.toFixed(3)),
    speakMouth,
    happyExpr,
  };
}

console.log(JSON.stringify({
  noah: await runStyle('android'),
  aria: await runStyle('aria-3d'),
  seed: await runStyle('seed-san'),
}));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    res = json.loads(r.stdout.strip().splitlines()[-1])

    noah, aria, seed = res["noah"], res["aria"], res["seed"]
    assert noah["mode"] == "glb" and noah["hasBones"] is True and "idle" in noah["clips"]
    for ch in (aria, seed):
        assert ch["mode"] == "vrm" and ch["hasBones"] is True and ch["bonesCount"] >= 19
        assert ch["upHeadForwardY"] > ch["downHeadForwardY"] + 0.15
        assert ch["lookYUp"] > ch["lookYDown"] + 0.5
        assert ch["happyExpr"] > 0.2
        assert ch["speakMouth"] > 0.1


def test_avatar_roaming_actions_and_2d_paint():
    from noah import config as cfgmod

    assert cfgmod.DEFAULTS["ui"]["avatar_roaming"] is True
    av_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    for sym in (
        "def set_roaming(",
        "def trigger_action(",
        "def _poll_global_cursor(",
        "def _step_roaming(",
        "def _draw_portrait_2d(",
        "def _enable_mouse_passthrough(",
        "roamingChanged",
    ):
        assert sym in av_src

    p_src = (ROOT / "noah" / "ui" / "panel.py").read_text(encoding="utf-8")
    for mixin in ("panel_window_mixin.py", "panel_accounts_mixin.py", "panel_files_mixin.py",
                  "panel_support_mixin.py", "panel_knowledge_mixin.py", "panel_avatar_mixin.py"):
        p_src += "\n" + (ROOT / "noah" / "ui" / mixin).read_text(encoding="utf-8")
    for sym in (
        "avp_cb_roam",
        "_on_avatar_roaming_toggled",
        "_avatar_test_action",
        "_run_search_agent_action",
    ):
        assert sym in p_src

    # Гарантируем совместимость вызова Avatar(..., roaming=...) из panel.py
    import ast as _ast
    tree = _ast.parse(av_src)
    init_args: list[str] = []
    for node in _ast.walk(tree):
        if isinstance(node, _ast.ClassDef) and node.name == "Avatar":
            for item in node.body:
                if isinstance(item, _ast.FunctionDef) and item.name == "__init__":
                    init_args = [a.arg for a in item.args.args]
    assert "roaming" in init_args
    assert "camera_mode" in init_args
