"""Регрессионные тесты по 4 направлениям правок:
1. Адаптивный UI, SVG-стрелки QComboBox, галочки QCheckBox, избегание панели при прогулке аватара.
2. Библиотека Grab3D (устранение коллизии 'android') и авто-риг/анти-Т-поза/камера 3D-моделей в scene.js.
3. Красивая мимика и веки без чёрных квадратов (Ной и Ария в 3D и 2D).
4. Сквозная память пользователя, привычки и синхронизация PersonalStore <-> Mind <-> LLM контекст.
"""
from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@contextmanager
def _with_qt_or_stub(monkeypatch):
    """Даёт импортировать noah.ui.panel и noah.ui.avatar даже в headless Linux без libGL.so.1."""
    try:
        importlib.import_module("PySide6.QtGui")
        yield
        return
    except ImportError:
        pass

    class _Dummy:
        def __init__(self, *_a, **_kw): pass
        def __getattr__(self, _name): return _Dummy()
        def __call__(self, *_a, **_kw): return _Dummy()

    class _DummySignal:
        def __init__(self, *_a): pass
        def connect(self, *_a): pass
        def emit(self, *_a): pass

    class _AttrObj:
        def __getattr__(self, _name):
            return 0

    class _StubModule(types.ModuleType):
        def __getattr__(self, name: str):
            if name == "Qt":
                obj = _AttrObj()
            elif name == "Signal":
                obj = _DummySignal
            else:
                obj = type(name, (_Dummy,), {})
            setattr(self, name, obj)
            return obj

    fake_pkg = _StubModule("PySide6")
    fake_core = _StubModule("PySide6.QtCore")
    fake_gui = _StubModule("PySide6.QtGui")
    fake_widgets = _StubModule("PySide6.QtWidgets")

    fake_core.Qt = _AttrObj()
    fake_core.Signal = _DummySignal

    monkeypatch.setitem(sys.modules, "PySide6", fake_pkg)
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", fake_core)
    monkeypatch.setitem(sys.modules, "PySide6.QtGui", fake_gui)
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", fake_widgets)
    sys.modules.pop("noah.ui.panel", None)
    sys.modules.pop("noah.ui.avatar", None)
    sys.modules.pop("noah.ui.icons", None)
    try:
        yield
    finally:
        sys.modules.pop("noah.ui.panel", None)
        sys.modules.pop("noah.ui.avatar", None)
        sys.modules.pop("noah.ui.icons", None)


def test_qss_icons_and_adaptive_panel_contracts(monkeypatch, tmp_path):
    import tempfile
    with _with_qt_or_stub(monkeypatch):
        from noah.ui import icons
        panelmod = importlib.import_module("noah.ui.panel")

        monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
        chk_path, chv_path = icons.qss_icon_paths()
        assert chk_path.endswith("check.svg")
        assert chv_path.endswith("chevron-down.svg")
        assert Path(chk_path).is_file() and "<svg" in Path(chk_path).read_text(encoding="utf-8")
        assert Path(chv_path).is_file() and "<svg" in Path(chv_path).read_text(encoding="utf-8")

        qss = panelmod.make_qss(100)
        assert "@CHECK_IMG@" not in qss
        assert "@CHEVRON_ARROW@" not in qss
        assert chk_path in qss
        assert chv_path in qss
        assert "QComboBox::down-arrow" in qss
        assert "QCheckBox::indicator:checked" in qss

    raw_panel = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    lf_only = raw_panel.count(b"\n") - raw_panel.count(b"\r\n")
    assert lf_only == 0, f"panel.py должен оставаться в CRLF (найдено {lf_only} bare LF)"

    src = raw_panel.decode("utf-8")
    for sym in (
        "class _AdaptiveScrollArea",
        "def _relayout_avatar_page",
        "def _relayout_avatar_gallery",
        "def _reflow_home_outer",
        "def _reflow_memory_grids",
        "QFormLayout.WrapLongRows",
    ):
        assert sym in src, f"Отсутствует адаптивный символ в panel.py: {sym}"


def test_avatar_roam_target_avoids_visible_panel_center(monkeypatch):
    with _with_qt_or_stub(monkeypatch):
        avmod = importlib.import_module("noah.ui.avatar")

        class _Rect:
            def __init__(self, x: int, y: int, w: int, h: int) -> None:
                self._x, self._y, self._w, self._h = x, y, w, h
            def left(self) -> int: return self._x
            def top(self) -> int: return self._y
            def right(self) -> int: return self._x + self._w
            def bottom(self) -> int: return self._y + self._h
            def width(self) -> int: return self._w
            def height(self) -> int: return self._h

        class _FakePanel:
            def isVisible(self): return True
            def isMinimized(self): return False
            def geometry(self): return _Rect(400, 120, 1000, 720)

        class _FakePoint:
            def __init__(self, x: int, y: int) -> None:
                self._x, self._y = x, y
            def x(self): return self._x
            def y(self): return self._y

        dummy = types.SimpleNamespace(_visible_panel_rects=avmod.Avatar._visible_panel_rects)
        monkeypatch.setattr(avmod.QApplication, "topLevelWidgets", lambda: [_FakePanel(), dummy], raising=False)

        avail = _Rect(0, 0, 1920, 1040)
        cur = _FakePoint(1750, 860)
        for _ in range(15):
            tx, ty = avmod.Avatar._pick_roam_target(dummy, avail, 150, 150, cur)
            in_center = (580 <= tx <= 1200) and (250 <= ty <= 660)
            assert not in_center, f"Аватар выбрал центр панели: ({tx}, {ty})"


def test_grab3d_android_alias_does_not_collide_with_builtin(monkeypatch, tmp_path):
    from noah.ui import avatar_lib as alib

    assert alib.MODELS["android"]["builtin"] is True
    assert "grab3d-android" in alib.MODELS
    grab_entry = alib.MODELS["grab3d-android"]
    assert grab_entry["builtin"] is False
    assert grab_entry["grab_slug"] == "android"
    assert grab_entry["name"] == "Фарфоровый андроид"
    assert grab_entry["ui_group"] == "scifi"
    assert alib.is_grab3d_style("grab3d-android") is True
    assert grab_entry["urls"]["rigged"] == "https://grab3d.com/dl/android-rigged/android-rigged.glb"

    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path)
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "manifest.json")
    seen_calls: list[tuple[str, Path]] = []
    import noah.dlman as dlman

    def _fake_download(key, url, dst, **_kw):
        seen_calls.append((url, Path(dst)))
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).write_bytes(b"x" * 12_000)
        return Path(dst)

    monkeypatch.setattr(dlman, "download", _fake_download)
    p_port = alib.download_portrait("grab3d-android")
    p_mod = alib.download_model("grab3d-android", "rigged", only_variant=True)
    assert p_port == tmp_path / "grab3d-android" / "portrait.webp"
    assert p_mod == tmp_path / "grab3d-android.glb"
    assert alib.model_ready("grab3d-android") is True
    assert seen_calls[0][0] == "https://grab3d.com/m/android/thumb-400.webp"
    assert seen_calls[1][0] == "https://grab3d.com/dl/android-rigged/android-rigged.glb"


def test_web3d_face_lids_mouth_and_wide_tpose_autorig_node():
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

let fakeNowMs = 0;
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
    location: { search: '?style=aria-3d' },
    addEventListener: () => {},
  },
  performance: { now: () => fakeNowMs },
  requestAnimationFrame: () => {},
  URLSearchParams, console, Math, Number, String, Boolean, Object, Array, Float32Array, Uint16Array,
});
vm.runInContext(src, ctx, { filename: 'scene.js' });

const out = vm.runInContext(`(() => {
  // 1) Проверка лица Арии: нет BoxGeometry-квадратов на глазах, рот скрывает cavity в покое
  const lidIsTorus = builtinRig.face.eyeL.topLid.geometry.type === 'TorusGeometry';
  stepLiveness(0.5, 0.016);
  const restCavityVisible = builtinRig.face.cavity.visible;
  const openPupilVis = builtinRig.face.eyeL.pupilGroup.visible;

  // Моргание и речь
  state.blink = 0.92;
  state.speaking = true; state.speakLevel = 0.9; state.mouth = 0.85;
  updateExpressiveFace(builtinRig.face, 1.0, 0, 0, 0.92, 0.85, 0.5, state.emoWeights);
  const blinkPupilVis = builtinRig.face.eyeL.pupilGroup.visible;
  const blinkScleraY = builtinRig.face.eyeL.sclera.scale.y;
  const speakCavityVisible = builtinRig.face.cavity.visible;

  // 2) Широкая Т-позная модель (size.x > size.y из-за разведённых рук + катана) -> авто-риг не должен отказываться
  const wideHuman = new THREE.Group();
  const addBox = (w, h, d, x, y, z) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d, 3, 6, 3), new THREE.MeshStandardMaterial());
    m.position.set(x, y, z);
    wideHuman.add(m);
  };
  addBox(0.22, 0.24, 0.16, 0, 1.52, 0);     // голова
  addBox(0.32, 0.54, 0.18, 0, 1.08, 0);     // торс
  addBox(0.11, 0.78, 0.11, 0.10, 0.40, 0);  // нога L
  addBox(0.11, 0.78, 0.11, -0.10, 0.40, 0); // нога R
  addBox(0.95, 0.10, 0.10, 0.65, 1.28, 0);  // широкая рука L в Т-позе
  addBox(0.95, 0.10, 0.10, -0.65, 1.28, 0); // широкая рука R в Т-позе

  clearModel();
  activeRoot = wideHuman;
  state.mode = 'glb';
  normalizeExternalRoot(activeRoot);
  const wideAutoOk = autoRigStaticHumanoid(activeRoot);
  glbRig = bindGlbSkeleton(activeRoot, true);
  activeRoot.updateMatrixWorld(true);
  const pA = new THREE.Vector3(), pH = new THREE.Vector3();
  glbRig.bones.armL.node.getWorldPosition(pA);
  glbRig.bones.handL.node.getWorldPosition(pH);
  const wideRelaxedDirY = pH.sub(pA).normalize().y;

  // 3) Статический клип без реального движения распознаётся корректно
  const staticTrack = new THREE.QuaternionKeyframeTrack('.quaternion', [0, 1], [0,0,0,1, 0,0,0,1]);
  const animTrack = new THREE.QuaternionKeyframeTrack('.quaternion', [0, 1], [0,0,0,1, 0,0.5,0,0.866]);
  const staticClipHasMotion = clipHasRealMotion({ tracks: [staticTrack] });
  const realClipHasMotion = clipHasRealMotion({ tracks: [animTrack] });

  // 4) Камера учитывает узкий aspect (портрет 0.55 не обрезается ближе чем квадрат)
  camera.aspect = 1.0; fitCameraToObject(activeRoot); const distSq = camera.position.z;
  camera.aspect = 0.55; fitCameraToObject(activeRoot); const distNarrow = camera.position.z;

  return {
    lidIsTorus,
    restCavityVisible,
    openPupilVis,
    blinkPupilVis,
    blinkScleraY: Number(blinkScleraY.toFixed(3)),
    speakCavityVisible,
    wideAutoOk,
    wideBonesCount: Object.keys(glbRig.bones).length,
    wideRelaxedDirY: Number(wideRelaxedDirY.toFixed(3)),
    staticClipHasMotion,
    realClipHasMotion,
    distSq: Number(distSq.toFixed(3)),
    distNarrow: Number(distNarrow.toFixed(3)),
  };
})()`, ctx);
console.log(JSON.stringify(out));
"""
    r = subprocess.run([node, "--input-type=module", "-e", script],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, f"Node probe failed: {r.stderr}"
    res = json.loads(r.stdout.strip().splitlines()[-1])
    assert res["lidIsTorus"] is True
    assert res["restCavityVisible"] is False
    assert res["openPupilVis"] is True
    assert res["blinkPupilVis"] is False
    assert res["blinkScleraY"] < 0.25
    assert res["speakCavityVisible"] is True
    assert res["wideAutoOk"] is True
    assert res["wideBonesCount"] == 22
    assert res["wideRelaxedDirY"] < -0.75
    assert res["staticClipHasMotion"] is False
    assert res["realClipHasMotion"] is True
    assert res["distNarrow"] >= res["distSq"]


def test_habits_extraction_mind_sync_and_llm_context_injection(tmp_path, monkeypatch):
    from noah.personal import extract_prefs_from_text
    from noah.mind import Mind
    from noah.core import _process_bus_message
    from tests.test_ui_and_core_fixes import _make_core

    # 1) Привычки извлекаются даже когда в сообщении рядом есть вопросительное предложение
    ex = extract_prefs_from_text(
        "Обычно я ложусь спать в 23:00 и по утрам пью зелёный чай. Что посоветуешь для бодрости?"
    )
    assert any(cat == "привычки" and "23:00" in val for cat, val in ex), ex
    assert any(cat == "привычки" and "чай" in val for cat, val in ex), ex

    # 2) Mind.preprocess('запомни ...') сохраняет регистр, индексирует в semantic, а конкретные вопросы пускает к LLM
    mind = Mind(data_dir=tmp_path / "mind_unit", profile="default", cfg={"mind": {}}, version="test")
    try:
        rep_rem = mind.preprocess("Запомни, что мой пёс Бобик живёт в Сочи")
        assert rep_rem and "Бобик" in rep_rem and "Сочи" in rep_rem
        ret = mind.semantic.retrieve("Бобик Сочи", top_k=3)
        assert ret["notes"] and any("Бобик" in n["content"] for n in ret["notes"])
        assert mind.preprocess("Что ты помнишь о моих привычках и собаке?") is None
        assert "Бобик" in (mind.preprocess("Что ты помнишь?") or "")
    finally:
        mind.close()

    # 3) Полный цикл в ядре: фраза пользователя -> PersonalStore + Mind -> попадает в промпт LLM
    core, bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    seen_msgs: list[list[dict]] = []

    def _spy_chat(chat_msgs, **_kw):
        seen_msgs.append(list(chat_msgs))
        return {"role": "assistant", "content": "Запомнил и учёл."}

    core._do_chat = _spy_chat
    core._config["memory"]["context_messages"] = 2

    _process_bus_message(core, bus, {
        "type": "chat",
        "content": "У меня привычка бегать по утрам в 6:30 и я люблю матчу. Запомни, а какая сегодня погода?",
        "origin": "panel",
    })
    assert any(it["category"] == "привычки" and "6:30" in it["value"]
               for it in core._personal.prefs_list(profile=core._profile))

    for i in range(4):
        core._memory.add("user", f"посторонний вопрос {i}")
        core._memory.add("assistant", f"посторонний ответ {i}")

    seen_msgs.clear()
    _process_bus_message(core, bus, {
        "type": "chat",
        "content": "Что ты помнишь о моих привычках?",
        "origin": "panel",
    })
    assert len(seen_msgs) == 1, "Конкретный вопрос о привычках должен доходить до LLM с полным контекстом"
    sys_texts = "\n".join(m.get("content", "") for m in seen_msgs[0] if m.get("role") == "system")
    assert "6:30" in sys_texts
    assert "матч" in sys_texts.lower()
