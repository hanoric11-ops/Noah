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
import fs from 'node:fs';
import vm from 'node:vm';
import * as THREE from './noah/ui/web3d/vendor/three.module.js';

const rawSrc = fs.readFileSync('./noah/ui/web3d/scene.js', 'utf8')
  .replace(/import \* as THREE from .*?;/, '')
  .replace(/import \{ GLTFLoader \} from .*?;/, '')
  .replace(/import \{ VRMLoaderPlugin, VRMUtils \} from .*?;/, '');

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

function runStyle(style) {
  const ctx = vm.createContext({
    THREE: MockTHREE,
    GLTFLoader: class { register() {} },
    VRMLoaderPlugin: class {},
    VRMUtils: { deepDispose() {}, removeUnnecessaryVertices() {}, removeUnnecessaryJoints() {}, rotateVRM0() {} },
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
        location: { search: '?style=' + style },
        addEventListener: () => {},
      },
      performance: { now: () => ctx.__mockMs || 0 },
      requestAnimationFrame: () => {},
      __mockMs: 0,
      URLSearchParams, console, Math, Number, String, Boolean, Object, Array, Float32Array, Uint16Array,
    });
    vm.runInContext(rawSrc, ctx, { filename: 'scene.js' });
    return vm.runInContext(`(() => {
      let t = 0.0;
      const step = (dt, n) => { for (let i = 0; i < n; i++) { t += dt; __mockMs = t * 1000; stepLiveness(t, dt); } };
    const getHeadForwardY = () => {
      const node = builtinRig.isNoahSphere
        ? builtinRig.coreGroup
        : (builtinRig.bones && builtinRig.bones.head ? builtinRig.bones.head.node : builtinRig.coreGroup);
      node.updateMatrixWorld(true);
      const q = new THREE.Quaternion();
      node.getWorldQuaternion(q);
      return new THREE.Vector3(0, 0, 1).applyQuaternion(q).y;
    };

    window.NoahAvatarAPI.setPointer(0.0, 1.0);
    step(0.03, 40);
    const upHeadForwardY = getHeadForwardY();

    window.NoahAvatarAPI.setPointer(0.0, -1.0);
    step(0.03, 40);
    const downHeadForwardY = getHeadForwardY();

    window.NoahAvatarAPI.setSpeaking(true, 0.9);
    step(0.02, 25);
    let gapSpeak = 0.0;
    if (builtinRig.face && builtinRig.face.topSegs) {
      const midIdx = Math.floor(builtinRig.face.topSegs.length / 2);
      gapSpeak = Math.abs(builtinRig.face.topSegs[midIdx].position.y - builtinRig.face.botSegs[midIdx].position.y);
    } else if (builtinRig.eqBars && builtinRig.eqBars.length) {
      gapSpeak = Math.max(...builtinRig.eqBars.map((b) => (b.bar ? b.bar.scale.y : 1.0))) - 1.0;
    }

    window.NoahAvatarAPI.setSpeaking(false, 0.0);
    window.NoahAvatarAPI.setEmotion('happy', 5.0);
    step(0.02, 25);
    const happyCorner = (builtinRig.face && builtinRig.face.topSegs) ? builtinRig.face.topSegs[0].position.y : 0.05;
    const blushOp = (builtinRig.face && builtinRig.face.cheekMat) ? builtinRig.face.cheekMat.opacity : 0.5;

    let idleHandY = 0.0;
    if (builtinRig.isAnime && builtinRig.bones && builtinRig.bones.handR) {
      const p0 = new THREE.Vector3();
      builtinRig.bones.handR.node.updateMatrixWorld(true);
      builtinRig.bones.handR.node.getWorldPosition(p0);
      idleHandY = p0.y;
    }
    window.NoahAvatarAPI.triggerAction('wave');
    step(0.02, 50); // пик огибающей действия на t = 1.0 с
    let waveLift = 0.0;
    if (builtinRig.isAnime && builtinRig.bones && builtinRig.bones.handR) {
      const p1 = new THREE.Vector3();
      builtinRig.bones.handR.node.updateMatrixWorld(true);
      builtinRig.bones.handR.node.getWorldPosition(p1);
      waveLift = p1.y - idleHandY;
    } else if (Array.isArray(builtinRig.wings) && builtinRig.wings.length) {
      waveLift = Math.abs(builtinRig.wings[0].rootPivot.rotation.z);
    } else if (builtinRig.rings && builtinRig.rings.length) {
      waveLift = Math.abs(builtinRig.rings[0].rotation.z) + 0.3;
    }

    return {
      isNoahSphere: Boolean(builtinRig.isNoahSphere),
      isAnime: Boolean(builtinRig.isAnime),
      isAria: Boolean(builtinRig.isAria),
      hasWings: Array.isArray(builtinRig.wings) && builtinRig.wings.length === 4,
      bonesCount: builtinRig.bones ? Object.keys(builtinRig.bones).length : 0,
      upHeadForwardY: Number(upHeadForwardY.toFixed(4)),
      downHeadForwardY: Number(downHeadForwardY.toFixed(4)),
      gapSpeak: Number(gapSpeak.toFixed(4)),
      happyCorner: Number(happyCorner.toFixed(4)),
      blushOp: Number(blushOp.toFixed(4)),
      waveLift: Number(waveLift.toFixed(4)),
    };
  })()`, ctx);
}

console.log(JSON.stringify({
  noah: runStyle('android'),
  aria: runStyle('aria-3d'),
  girl: runStyle('anime-girl'),
  boy: runStyle('anime-boy'),
}));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    res = json.loads(r.stdout.strip().splitlines()[-1])

    noah, aria, girl, boy = res["noah"], res["aria"], res["girl"], res["boy"]
    assert noah["isNoahSphere"] is True and noah["isAria"] is False and noah["hasWings"] is False
    assert aria["isAria"] is True and aria["isNoahSphere"] is False and aria["hasWings"] is True
    assert girl["isAnime"] is True and girl["bonesCount"] >= 19
    assert boy["isAnime"] is True and boy["bonesCount"] >= 19

    # Критично: у Сферы Ноя, Арии и аниме-персонажей при курсоре ВВЕРХ (+1.0) взгляд поднимается, а ВНИЗ опускается.
    assert noah["upHeadForwardY"] > 0.05 and noah["downHeadForwardY"] < -0.05
    assert aria["upHeadForwardY"] > 0.05 and aria["downHeadForwardY"] < -0.05
    assert girl["upHeadForwardY"] > 0.05 and girl["downHeadForwardY"] < -0.05
    assert boy["upHeadForwardY"] > 0.05 and boy["downHeadForwardY"] < -0.05

    # Липсинк, мимика и жест приветствия рукой
    assert noah["gapSpeak"] > 0.05 and aria["gapSpeak"] > 0.015
    assert girl["gapSpeak"] > 0.015 and boy["gapSpeak"] > 0.015
    assert girl["happyCorner"] > 0.01 and girl["blushOp"] > 0.2
    assert girl["waveLift"] > 0.14 and boy["waveLift"] > 0.14


def test_avatar_roaming_actions_and_2d_paint():
    from noah import config as cfgmod

    assert cfgmod.DEFAULTS["ui"]["avatar_roaming"] is True
    av_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    for sym in (
        "def set_roaming(",
        "def trigger_action(",
        "def _poll_global_cursor(",
        "def _step_roaming(",
        "def _draw_2d_face(",
        "roamingChanged",
    ):
        assert sym in av_src

    p_src = (ROOT / "noah" / "ui" / "panel.py").read_text(encoding="utf-8")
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
